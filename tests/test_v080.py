"""0.8.0: site plan, markdown cleanup, scrape pacing, structured format, tool errors."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from dungscraper.api.app import create_app
from dungscraper.config import Settings
from dungscraper.core.cache import MemoryCache
from dungscraper.core.content import cleanup_markdown, extract_links
from dungscraper.core.crawl import crawl_site
from dungscraper.core.limiter import DomainRateLimiter
from dungscraper.core.plan import plan_site
from dungscraper.core.scrape import _apply_formats, scrape_url
from dungscraper.core.sitemap import discover_sitemap_entries, order_sitemap_records, parse_sitemap, parse_sitemap_records
from dungscraper.core.sitemap import SitemapRecord
from dungscraper.core.urls import without_tracking_params
from dungscraper.errors import DungScraperAPIError, DungScraperError, is_retryable, tool_error_text
from dungscraper.models import FORMATS, CrawlRequest, PlanRequest, ScrapeData, ScrapeOptions, ScrapeRequest


def _settings(**overrides) -> Settings:
    base = dict(
        api_keys="",
        redis_url="",
        cache_enabled=False,
        log_json=False,
        log_level="ERROR",
        allow_private_networks=True,
        respect_robots_default=True,
        robots_fail_open=True,
        crawl_mode="inline",
        http_retries=0,
        request_timeout_seconds=10,
    )
    base.update(overrides)
    return Settings(**base)


PAGE = (
    "<!DOCTYPE html><html><head><title>{title}</title></head><body><article>"
    "<p>{body}</p></article></body></html>"
)


def test_cleanup_markdown_strips_noise_and_keeps_code():
    raw = (
        "Hello\u200b world\n"
        "<!-- ad -->\n"
        "See [docs](https://example.com/a?utm_source=x&utm_reader=1&id=2#s).\n"
        "See [docs](https://example.com/a?utm_source=x&utm_reader=1&id=2#s).\n"
        "Yes\n"
        "Yes\n"
        "```\n"
        "keep\u200bme\n"
        "<!-- keep -->\n"
        "x\n"
        "x\n"
        "```\n"
        "Before <!--\n"
        "```\n"
        "hidden\n"
        "```\n"
        "--> after\n"
        "[wiki](https://example.org/wiki/Foo_(bar)?utm_source=feed)\n"
    )
    cleaned = cleanup_markdown(raw)
    assert "Hello world" in cleaned
    assert "\u200b" not in cleaned.split("```", 1)[0]
    assert "keep\u200bme" in cleaned
    assert "👨\u200d👩" in cleanup_markdown("Family 👨\u200d👩 stays.\n")
    assert "later fence" in cleanup_markdown("Note <!-- draft\n```\nlater fence\n```\n")
    fenced = cleanup_markdown("```\n[docs](https://example.com/a?utm_source=x)\n```\n")
    assert "utm_source" in fenced
    long_unbalanced = "[x](" + ("a" * 3000) + "[docs](https://example.com/a?utm_source=z)"
    assert "utm_source" not in cleanup_markdown(long_unbalanced)
    assert "https://example.com/a" in cleanup_markdown(long_unbalanced)
    assert "<!-- ad -->" not in cleaned
    assert "<!-- keep -->" in cleaned
    assert "hidden" not in cleaned
    assert "Before" in cleaned and "after" in cleaned
    assert "utm_" not in cleaned
    assert "Foo_(bar)" in cleaned
    assert "id=2" in cleaned
    assert "#s" in cleaned
    assert cleaned.count("See [docs]") == 2
    assert cleaned.count("Yes") == 2


def test_tracking_params_keep_fragment_and_other_query():
    assert without_tracking_params("https://example.com/a?id=2&fbclid=abc#top") == "https://example.com/a?id=2#top"
    assert without_tracking_params("https://example.com/a?flag&utm_source=x") == "https://example.com/a?flag"
    assert without_tracking_params("https://example.com/a?b=1&&utm_source=x") == "https://example.com/a?b=1"
    assert without_tracking_params("https://example.com/a?id=2") == "https://example.com/a?id=2"
    links = extract_links('<a href="a?utm_medium=email&id=3">A</a>', "https://example.com/dir/page")
    assert links[0].url == "https://example.com/dir/a?id=3"


def test_sitemap_lastmod_and_order():
    pages, children = parse_sitemap(
        """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://example.com/old</loc><lastmod>2020-01-01</lastmod></url>
            <url><loc>https://example.com/new</loc><lastmod>2026-06-01</lastmod></url>
           </urlset>"""
    )
    assert pages == ["https://example.com/old", "https://example.com/new"]
    assert children == []
    records, _children = parse_sitemap_records(
        """<urlset>
            <url><loc>https://example.com/old</loc><lastmod>2020-01-01</lastmod></url>
            <url><loc>https://example.com/plain</loc></url>
            <url><loc>https://example.com/new</loc><lastmod>2026-06-01</lastmod></url>
           </urlset>"""
    )
    ordered = order_sitemap_records(records)
    assert [item.url for item in ordered] == [
        "https://example.com/new",
        "https://example.com/old",
        "https://example.com/plain",
    ]
    assert ordered[0] == SitemapRecord("https://example.com/new", "2026-06-01")
    zoned = order_sitemap_records(
        [
            SitemapRecord("https://example.com/offset", "2024-01-05T00:30:00+02:00"),
            SitemapRecord("https://example.com/utc", "2024-01-05T00:00:00Z"),
        ]
    )
    assert [item.url for item in zoned] == ["https://example.com/utc", "https://example.com/offset"]
    partial = order_sitemap_records(
        [
            SitemapRecord("https://example.com/year", "2024"),
            SitemapRecord("https://example.com/month", "2024-05"),
            SitemapRecord("https://example.com/day", "2024-06-01"),
        ]
    )
    assert [item.url for item in partial] == [
        "https://example.com/day",
        "https://example.com/month",
        "https://example.com/year",
    ]


def test_structured_format_drops_markdown_and_keeps_json_ld():
    assert "structured" in FORMATS
    request = ScrapeRequest.model_validate({"url": "https://example.com", "formats": ["structured"]})
    assert request.formats == ["structured"]
    data = ScrapeData(
        url="https://example.com",
        markdown="# Hi",
        structured={"types": ["Article"]},
        render_mode="http",
        metadata=None,
    )
    narrowed = _apply_formats(data.model_copy(deep=True), ["structured"])
    assert narrowed.markdown is None
    assert narrowed.structured == {"types": ["Article"]}
    kept = _apply_formats(data.model_copy(deep=True), ["markdown"])
    assert kept.markdown == "# Hi"
    assert kept.structured == {"types": ["Article"]}


def test_tool_error_text_is_parseable():
    blocked = DungScraperError("robots_disallowed", "no", status=403)
    text = tool_error_text(blocked)
    assert text.startswith("robots_disallowed: no ")
    meta = json.loads(text[text.rfind("{") :])
    assert meta["status"] == 403
    assert meta["retryable"] is False
    assert "site_plan" in meta["hint"]
    empty_forbidden = DungScraperError(
        "http_error", "empty", status=502, details={"status_code": 403}
    )
    assert is_retryable(empty_forbidden) is False
    busy = DungScraperError("http_error", "later", status=429)
    assert is_retryable(busy) is True
    assert is_retryable(DungScraperError("http_error", "timeout", status=502, details={"status_code": 408})) is True
    assert is_retryable(DungScraperError("http_error", "early", status=502, details={"status_code": 425})) is True
    limited = DungScraperError("reddit_rate_limited", "slow", status=502, details={"status_code": 403})
    assert is_retryable(limited) is True
    sdk_blocked = DungScraperAPIError(
        "http_error",
        "empty",
        status=502,
        payload={"success": False, "error": {"code": "http_error", "retryable": False, "details": {"status_code": 403}}},
    )
    assert is_retryable(sdk_blocked) is False
    assert json.loads(tool_error_text(busy)[tool_error_text(busy).rfind("{") :])["retryable"] is True


def test_api_error_includes_retryable_and_hint():
    app = create_app(_settings(allow_private_networks=False))
    with TestClient(app) as client:
        denied = client.post("/v1/scrape", json={"url": "http://127.0.0.1/secret"})
    assert denied.status_code == 403
    error = denied.json()["error"]
    assert error["code"] == "blocked_url"
    assert error["retryable"] is False
    assert "hint" in error


def _handler(pages: dict[str, str], robots: str, sitemap: str):
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if path == "/sitemap.xml":
            return httpx.Response(200, text=sitemap, headers={"content-type": "application/xml"})
        body = pages.get(path)
        if body is None:
            return httpx.Response(404, text="missing")
        return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})

    return handle


SITEMAP = """<?xml version="1.0"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/old</loc><lastmod>2020-01-01</lastmod></url>
  <url><loc>https://example.com/new</loc><lastmod>2026-06-01</lastmod></url>
  <url><loc>https://example.com/private</loc><lastmod>2026-07-01</lastmod></url>
  <url><loc>https://other.example/skip</loc><lastmod>2026-08-01</lastmod></url>
</urlset>
"""

ROBOTS = "User-agent: *\nDisallow: /private\nCrawl-delay: 2\nSitemap: https://example.com/sitemap.xml\n"


@pytest.mark.asyncio
async def test_plan_site_reports_robots_and_newest_sitemap_urls():
    transport = httpx.MockTransport(_handler({}, ROBOTS, SITEMAP))
    async with httpx.AsyncClient(transport=transport) as client:
        data = await plan_site(
            PlanRequest(url="https://example.com/", limit=10, check_paths=["/private", "/docs"]),
            settings=_settings(),
            client=client,
        )
    assert data.robots.known is True
    assert data.robots.allowed is True
    assert data.robots.crawl_delay_seconds == 2.0
    assert data.robots.sitemaps == ["https://example.com/sitemap.xml"]
    assert [page.url for page in data.pages] == [
        "https://example.com/private",
        "https://example.com/new",
        "https://example.com/old",
    ]
    assert data.pages[0].allowed is False
    assert data.pages[0].lastmod == "2026-07-01"
    assert data.pages[1].allowed is True
    assert data.truncated is False
    assert data.sitemaps_read == 1
    checks = {item.url: item.allowed for item in data.checks}
    assert checks["https://example.com/private"] is False
    assert checks["https://example.com/docs"] is True
    assert all("other.example" not in page.url for page in data.pages)


@pytest.mark.asyncio
async def test_crawl_reads_newer_sitemap_urls_first():
    pages = {
        "/": PAGE.format(title="Home", body="Home page stands alone with enough ordinary words for the extractor."),
        "/new": PAGE.format(title="New", body="Newer sitemap page discusses boats rivers and harbours in detail."),
        "/old": PAGE.format(title="Old", body="Older sitemap page discusses mountains snow and granite cliffs."),
        "/private": PAGE.format(title="Private", body="Private page should not be fetched because robots disallows it."),
    }
    crawl_robots = "User-agent: *\nDisallow: /private\nSitemap: https://example.com/sitemap.xml\n"
    transport = httpx.MockTransport(_handler(pages, crawl_robots, SITEMAP))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await crawl_site(
            CrawlRequest(
                url="https://example.com/",
                limit=3,
                max_depth=1,
                delay_ms=0,
                concurrency=1,
                strategy="bfs",
                scrape_options=ScrapeOptions(render="http", formats=["markdown", "links"]),
            ),
            settings=_settings(),
            client=client,
        )
    fetched = [page.url.rstrip("/") or page.url for page in result["pages"]]
    # Root, then the newest allowed sitemap URL, then the older one. /private is disallowed.
    assert fetched[0].rstrip("/").endswith("example.com")
    assert fetched[1].endswith("/new")
    assert fetched[2].endswith("/old")
    assert result["skipped_robots"] >= 1


@pytest.mark.asyncio
async def test_scrape_cache_false_and_crawl_delay_spacing():
    html = PAGE.format(title="Hello", body="A normal page with enough words to stay on the HTTP path without a browser.")
    robots = "User-agent: *\nCrawl-delay: 0.2\nAllow: /\n"
    transport = httpx.MockTransport(_handler({"/page": html}, robots, ""))
    cache = MemoryCache()
    settings = _settings(cache_enabled=True)
    limiter = DomainRateLimiter()
    async with httpx.AsyncClient(transport=transport) as client:
        first = await scrape_url(
            ScrapeRequest(url="https://example.com/page", render="http", cache=True),
            settings=settings,
            client=client,
            cache=cache,
            polite_limiter=limiter,
            honor_crawl_delay=True,
        )
        assert "cache_hit" not in first.warnings
        bypass = await scrape_url(
            ScrapeRequest(url="https://example.com/page", render="http", cache=False),
            settings=settings,
            client=client,
            cache=cache,
        )
        assert "cache_hit" not in bypass.warnings
        hit = await scrape_url(
            ScrapeRequest(url="https://example.com/page", render="http", cache=True),
            settings=settings,
            client=client,
            cache=cache,
        )
        assert "cache_hit" in hit.warnings
        await scrape_url(
            ScrapeRequest(url="https://example.com/page", render="http", cache=False),
            settings=settings,
            client=client,
            cache=cache,
            polite_limiter=limiter,
            honor_crawl_delay=True,
        )
        started = time.perf_counter()
        await scrape_url(
            ScrapeRequest(url="https://example.com/page", render="http", cache=False),
            settings=settings,
            client=client,
            cache=cache,
            polite_limiter=limiter,
            honor_crawl_delay=True,
        )
        elapsed = time.perf_counter() - started
    assert elapsed >= 0.15


@pytest.mark.asyncio
async def test_plan_check_path_does_not_fetch_a_private_host():
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host or "")
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(404, text="missing")

    transport = httpx.MockTransport(handle)
    async with httpx.AsyncClient(transport=transport) as client:
        data = await plan_site(
            PlanRequest(
                url="https://example.com/",
                check_paths=["http://127.0.0.1/admin", "/docs"],
            ),
            settings=_settings(allow_private_networks=False),
            client=client,
        )
    assert "127.0.0.1" not in seen
    checks = {item.url: item.allowed for item in data.checks}
    assert checks["http://127.0.0.1/admin"] is False
    assert checks["https://example.com/docs"] is True
    assert any("not fetched" in note for note in data.notes)
    assert data.robots.known is True


@pytest.mark.asyncio
async def test_plan_keeps_the_newest_same_host_url_past_other_hosts():
    sitemap = """<?xml version="1.0"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://other.example/first</loc><lastmod>2026-08-01</lastmod></url>
  <url><loc>https://example.com/old</loc><lastmod>2020-01-01</lastmod></url>
  <url><loc>https://example.com/new</loc><lastmod>2026-06-01</lastmod></url>
</urlset>
"""
    transport = httpx.MockTransport(_handler({}, "User-agent: *\nAllow: /\nSitemap: https://example.com/sitemap.xml\n", sitemap))
    async with httpx.AsyncClient(transport=transport) as client:
        data = await plan_site(
            PlanRequest(url="https://example.com/", limit=1),
            settings=_settings(),
            client=client,
        )
    assert [page.url for page in data.pages] == ["https://example.com/new"]


@pytest.mark.asyncio
async def test_failed_sitemap_is_not_counted():
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="missing")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        pages, read, truncated = await discover_sitemap_entries(client, "https://example.com/", limit=10)
    assert pages == []
    assert read == 0
    assert truncated is False


@pytest.mark.asyncio
async def test_duplicate_sitemap_child_is_not_truncated():
    index = """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://example.com/child.xml</loc></sitemap>
      <sitemap><loc>https://example.com/child.xml</loc></sitemap>
    </sitemapindex>"""
    child = """<urlset><url><loc>https://example.com/only</loc></url></urlset>"""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, text=index)
        if request.url.path == "/child.xml":
            return httpx.Response(200, text=child)
        return httpx.Response(404, text="missing")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        pages, _read, truncated = await discover_sitemap_entries(
            client, "https://example.com/", limit=10, max_sitemaps=2
        )
    assert [page.url for page in pages] == ["https://example.com/only"]
    assert truncated is False


@pytest.mark.asyncio
async def test_mcp_registers_site_plan_and_scrape_params():
    from dungscraper.mcp_server import build_mcp

    server = build_mcp()
    tools = {tool.name: tool for tool in await server.list_tools()}
    assert "site_plan" in tools
    assert "robots" in (tools["site_plan"].description or "").lower()
    scrape = tools["scrape"].input_schema["properties"]
    assert "fresh" in scrape and "delay_ms" in scrape
    assert "structured" in (tools["scrape"].description or "")


def test_plan_and_fresh_are_on_the_cli():
    from typer.testing import CliRunner

    from dungscraper.cli import app

    plan_help = CliRunner().invoke(app, ["plan", "--help"])
    assert plan_help.exit_code == 0, plan_help.output
    assert "robots" in plan_help.output.lower()
    scrape_help = CliRunner().invoke(app, ["scrape", "--help"])
    assert scrape_help.exit_code == 0, scrape_help.output
    assert "--fresh" in scrape_help.output
