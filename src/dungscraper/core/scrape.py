"""One URL in, LLM-ready content out."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from urllib.parse import urlsplit

import httpx

from dungscraper.adapters import adapter_for, fetch_via_adapter
from dungscraper.config import Settings, get_settings
from dungscraper.core.cache import Cache, NullCache
from dungscraper.core.chunk import chunk_markdown
from dungscraper.core.content import Extracted, challenge_vendor, html_to_content, is_challenge, should_escalate
from dungscraper.core.sites import site_extract
from dungscraper.core.structured import page_structured_data
from dungscraper.core.escalate import escalate_challenge
from dungscraper.core.documents import docx_to_markdown, pdf_to_markdown
from dungscraper.core.feeds import items_to_markdown, looks_like_feed, parse_feed
from dungscraper.core.fetch import BrowserManager, RawFetch, http_fetch, make_client, sniff_kind
from dungscraper.core.limiter import DomainRateLimiter, polite_interval
from dungscraper.core.proxies import BLOCK_STATUSES, ProxyPool, pool_for, redact
from dungscraper.core.robots import RobotsGate
from dungscraper.core.urls import clean_request_url, safe_url
from dungscraper.errors import DungScraperError
from dungscraper.log import get_logger
from dungscraper.models import FORMATS, ChunkOptions, LinkItem, PageMetadata, ScrapeData, ScrapeRequest
from dungscraper.security import assert_public_url

log = get_logger("dungscraper.scrape")

# Separate from the crawl limiter so a crawl does not wait twice for the same host.
_SCRAPE_PACE = DomainRateLimiter()

_browser: BrowserManager | None = None
_browser_settings_id: int | None = None


def get_browser(settings: Settings) -> BrowserManager:
    global _browser, _browser_settings_id
    if _browser is None or _browser_settings_id != id(settings):
        _browser = BrowserManager(settings)
        _browser_settings_id = id(settings)
    return _browser


async def shutdown_browser() -> None:
    global _browser
    if _browser is not None:
        await _browser.shutdown()
        _browser = None


def cache_key(request: ScrapeRequest) -> str:
    payload = request.model_dump(mode="json")
    # Pacing is not part of the fetched page. Two calls that differ only by it share a cache entry.
    payload.pop("delay_ms", None)
    payload.pop("honor_crawl_delay", None)
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _apply_formats(data: ScrapeData, formats: list[str]) -> ScrapeData:
    keep = set(formats)
    if "markdown" not in keep:
        data.markdown = None
    if "html" not in keep:
        data.html = None
    if "raw_html" not in keep:
        data.raw_html = None
    if "links" not in keep:
        data.links = None
    # Firecrawl always returns metadata next to the content, and clients rely on it.
    if "metadata" not in keep and not keep & {"markdown", "html", "raw_html"}:
        data.metadata = None
    if "screenshot" not in keep:
        data.screenshot = None
    if "chunks" not in keep:
        data.chunks = None
    return data


def _from_documents(kind: str, fetched: RawFetch, request: ScrapeRequest) -> ScrapeData:
    if kind == "pdf":
        markdown, meta = pdf_to_markdown(fetched.content)
        title = meta.get("title")
    elif kind == "docx":
        markdown, _meta = docx_to_markdown(fetched.content)
        title = None
    else:
        markdown = fetched.text or fetched.content.decode("utf-8", "replace")
        title = None
    metadata = PageMetadata(title=title) if "metadata" in request.formats or title else PageMetadata(title=title)
    chunks = None
    if "chunks" in request.formats:
        options = request.chunk or ChunkOptions()
        chunks = chunk_markdown(
            markdown,
            max_tokens=options.max_tokens,
            overlap_tokens=options.overlap_tokens,
            metadata={"url": fetched.url, "title": title or ""},
        )
    return ScrapeData(
        url=fetched.url,
        markdown=markdown,
        raw_html=None,
        html=None,
        links=[],
        metadata=metadata,
        chunks=chunks,
        status_code=fetched.status_code,
        content_type=fetched.content_type,
        render_mode=fetched.render_mode,
        warnings=list(fetched.warnings) + ([f"parsed_{kind}"] if kind in {"pdf", "docx"} else []),
    )


MAX_PROXY_ATTEMPTS = 4


async def _maybe_browser(
    request: ScrapeRequest, settings: Settings, browser: BrowserManager, proxy: str | None = None
) -> RawFetch:
    return await browser.fetch(
        clean_request_url(request.url),
        headers=request.headers,
        cookies=request.cookies,
        proxy=proxy or request.proxy or settings.proxy_url or None,
        timeout_ms=request.timeout_ms,
        wait_until=request.wait_until,
        wait_for=request.wait_for,
        wait_ms=request.wait_ms,
        actions=request.actions,
        screenshot="screenshot" in request.formats,
        screenshot_full_page=request.screenshot_full_page,
    )


async def _rotate(pool: ProxyPool, host: str, first: str | None, attempt, *, label: str) -> tuple[RawFetch, str | None, list[str]]:
    """Run `attempt(proxy)` and, on a transport error or 403/429, try the next healthy proxy.

    Returns the fetch, the proxy that produced it, and warnings describing the rotation.
    """
    tried: list[str] = []
    warnings: list[str] = []
    proxy = first
    limit = min(len(pool.proxies), MAX_PROXY_ATTEMPTS)
    last_error: DungScraperError | None = None
    for turn in range(limit):
        try:
            fetched = await attempt(proxy)
        except DungScraperError as exc:
            if exc.code not in {"fetch_failed", "browser_failed"} or turn == limit - 1:
                if proxy:
                    pool.report_failure(proxy, host)
                raise
            last_error = exc
            pool.report_failure(proxy, host)
            warnings.append(f"proxy_error:{redact(proxy)}")
        else:
            blocked = fetched.status_code in BLOCK_STATUSES
            if blocked and turn < limit - 1:
                pool.report_failure(proxy, host)
                warnings.append(f"proxy_blocked_{fetched.status_code}:{redact(proxy)}")
            else:
                if blocked:
                    pool.report_failure(proxy, host)
                else:
                    pool.report_success(proxy, host)
                if tried:
                    warnings.append(f"proxy_rotated:{label}:{len(tried) + 1}_attempts")
                return fetched, proxy, warnings
        tried.append(proxy or "")
        proxy = pool.pick(host, exclude=tried)
        if proxy is None:
            break
    raise last_error or DungScraperError("fetch_failed", "Every proxy in the pool failed.", status=502)


def _adapter_will_fetch(request: ScrapeRequest) -> bool:
    """True when the site adapter will perform the fetch, so robots.txt is not consulted."""
    adapter = adapter_for(request.url)
    if adapter is None:
        return False
    interactive = bool(
        request.actions
        or request.wait_for
        or "screenshot" in request.formats
        or "raw_html" in request.formats
        or request.render == "browser"
    )
    if interactive and getattr(adapter, "name", "") != "reddit":
        return False
    return True


def _robots_blocked(url: str, user_agent: str) -> DungScraperError:
    return DungScraperError(
        "robots_disallowed",
        f"{safe_url(url)} is disallowed by robots.txt for {user_agent}. "
        "Pass respect_robots=false only for a site you are allowed to access.",
        status=403,
    )


def _needs_browser(request: ScrapeRequest) -> bool:
    path = request.url.lower().split("?", 1)[0]
    if path.endswith((".pdf", ".docx")):
        return False
    if request.render == "browser":
        return True
    if request.render == "http":
        return False
    if request.actions or request.wait_for or request.wait_ms or "screenshot" in request.formats:
        return True
    return False


async def _pace(host: str, seconds: float, limiter: DomainRateLimiter | None) -> None:
    """Space the start of scrapes for one host. The first call does not sleep."""
    if seconds <= 0 or limiter is None or not host:
        return
    await limiter.wait(host, seconds)


async def scrape_url(
    request: ScrapeRequest,
    *,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    cache: Cache | None = None,
    browser: BrowserManager | None = None,
    robots: RobotsGate | None = None,
    polite_delay_s: float | None = None,
    honor_crawl_delay: bool | None = None,
    polite_limiter: DomainRateLimiter | None = None,
) -> ScrapeData:
    settings = settings or get_settings()
    started = time.perf_counter()
    assert_public_url(request.url, allow_private=settings.allow_private_networks)
    target = clean_request_url(request.url)
    request = request.model_copy(update={"url": target})
    path = urlsplit(target).path.lower()
    if path.endswith((".pdf", ".docx")) and not any(key.lower() == "user-agent" for key in request.headers):
        # File hosts often challenge a browser user agent and serve the bytes to a plain one.
        request = request.model_copy(
            update={
                "headers": {
                    **request.headers,
                    "User-Agent": settings.robots_user_agent,
                    "Accept": "*/*",
                }
            }
        )

    cache = cache if cache is not None else NullCache()
    key = cache_key(request)
    if request.cache and settings.cache_enabled:
        cached = await cache.get(key)
        if cached:
            data = ScrapeData.model_validate(cached)
            data.warnings = [*data.warnings, "cache_hit"]
            data.timings_ms = {"total_ms": int((time.perf_counter() - started) * 1000)}
            return data

    host = urlsplit(target).hostname or ""
    pool = pool_for(settings.proxy_list) if not request.proxy else ProxyPool([])
    proxy = request.proxy or pool.pick(host)
    # With a pool the shared client cannot be used, because each request may need a different proxy.
    own_client = client is None or bool(request.proxy) or bool(pool)
    if own_client:
        client = make_client(settings, proxy=proxy)
    respect = settings.respect_robots_default if request.respect_robots is None else request.respect_robots
    gate = robots or RobotsGate(
        client,
        settings.robots_user_agent,
        respect=respect,
        fail_open=settings.robots_fail_open,
    )
    try:
        gap = max(polite_delay_s, 0.0) if polite_delay_s is not None else request.delay_ms / 1000
        honor = request.honor_crawl_delay if honor_crawl_delay is None else honor_crawl_delay
        limiter = polite_limiter if polite_limiter is not None else _SCRAPE_PACE
        via_adapter = _adapter_will_fetch(request)
        if via_adapter:
            await _pace(host, gap, limiter)
        else:
            if respect and not await gate.allowed(target):
                raise _robots_blocked(target, settings.robots_user_agent)
            crawl_delay = await gate.crawl_delay(target) if honor else None
            await _pace(host, polite_interval(gap, crawl_delay), limiter)
        adapted = await _from_adapter(request, settings=settings, client=client)
        if adapted is not None:
            adapted.timings_ms = {"total_ms": int((time.perf_counter() - started) * 1000)}
            adapted = _apply_formats(adapted, request.formats or ["markdown"])
            _note_block(adapted)
            if request.cache and settings.cache_enabled:
                await cache.set(key, adapted.model_dump(mode="json"), settings.cache_ttl_seconds)
            return adapted
        if via_adapter and respect and not await gate.allowed(target):
            raise _robots_blocked(target, settings.robots_user_agent)
        fetch_started = time.perf_counter()
        browser_mgr = browser or get_browser(settings)
        rotation: list[str] = []
        if _needs_browser(request):
            if pool and len(pool.proxies) > 1:
                fetched, proxy, rotation = await _rotate(
                    pool, host, proxy, lambda chosen: _maybe_browser(request, settings, browser_mgr, chosen), label="browser"
                )
                fetched.warnings = [*rotation, *fetched.warnings]
            else:
                fetched = await _maybe_browser(request, settings, browser_mgr, proxy)
        else:
            timeout = (request.timeout_ms / 1000) if request.timeout_ms else None

            async def http_attempt(chosen: str | None) -> RawFetch:
                # The first attempt reuses the client built above. Later ones need a client for the next proxy.
                use = client if chosen == proxy else make_client(settings, proxy=chosen)
                try:
                    return await http_fetch(
                        use,
                        target,
                        settings=settings.model_copy(update={"http_retries": 0}) if len(pool.proxies) > 1 else settings,
                        headers=request.headers,
                        cookies=request.cookies,
                        timeout=timeout,
                    )
                finally:
                    if use is not client:
                        await use.aclose()

            if pool and len(pool.proxies) > 1:
                fetched, proxy, rotation = await _rotate(pool, host, proxy, http_attempt, label="http")
                fetched.warnings = [*rotation, *fetched.warnings]
            else:
                fetched = await http_fetch(
                    client,
                    target,
                    settings=settings,
                    headers=request.headers,
                    cookies=request.cookies,
                    timeout=timeout,
                )
                if pool:
                    if fetched.status_code in BLOCK_STATUSES:
                        pool.report_failure(proxy, host)
                    else:
                        pool.report_success(proxy, host)
            kind = sniff_kind(fetched.content, fetched.content_type, fetched.url)
            feed_body = fetched.text or ""
            reason = None
            if kind == "html" and not looks_like_feed(feed_body, fetched.content_type or "", fetched.url):
                reason = should_escalate(feed_body, fetched.status_code)
            if reason == "js_shell" and request.render == "auto":
                fetched.warnings.append("upgraded_to_browser:js_shell")
                browser_fetch = await _maybe_browser(request, settings, browser_mgr, proxy)
                browser_fetch.warnings = [*fetched.warnings, *browser_fetch.warnings]
                browser_fetch.tier = "playwright"
                fetched = browser_fetch
            elif reason == "challenge" and request.render == "auto":
                fetched.warnings.append("challenge_detected")
                fetched = await escalate_challenge(
                    fetched,
                    request=request,
                    settings=settings,
                    client=client,
                    browser=browser_mgr,
                    proxy=proxy,
                )
        fetch_ms = int((time.perf_counter() - fetch_started) * 1000)
        kind = sniff_kind(fetched.content, fetched.content_type, fetched.url)
        if fetched.status_code >= 400 and not (fetched.text or fetched.content):
            raise DungScraperError(
                "http_error",
                f"{safe_url(fetched.url)} returned HTTP {fetched.status_code} with an empty body.",
                status=502,
                details={"status_code": fetched.status_code},
            )
        extract_started = time.perf_counter()
        data = _from_feed(fetched, request)
        if data is not None:
            pass
        elif kind in {"pdf", "docx", "text"} and kind != "html":
            if kind == "binary":
                raise DungScraperError(
                    "unsupported_content",
                    f"Unsupported content type {fetched.content_type or 'unknown'} at {safe_url(fetched.url)}.",
                    status=415,
                )
            data = _from_documents(kind, fetched, request)
        elif kind == "binary":
            raise DungScraperError(
                "unsupported_content",
                f"Unsupported content type {fetched.content_type or 'unknown'} at {safe_url(fetched.url)}.",
                status=415,
            )
        else:
            extracted = html_to_content(
                fetched.text or fetched.content.decode("utf-8", "replace"),
                fetched.url,
                only_main_content=request.only_main_content,
                exclude_selectors=request.exclude_selectors,
                include_selectors=request.include_selectors,
            )
            site = site_extract(fetched.url, fetched.text or "")
            structured = None
            if site is not None:
                extracted = Extracted(
                    markdown=site.markdown,
                    html=extracted.html,
                    links=site.links or extracted.links,
                    metadata=extracted.metadata.model_copy(update={"title": site.title}),
                )
                structured = site.structured
            else:
                structured = page_structured_data(fetched.text or "")
            chunks = None
            if "chunks" in request.formats:
                options = request.chunk or ChunkOptions()
                chunks = chunk_markdown(
                    extracted.markdown,
                    max_tokens=options.max_tokens,
                    overlap_tokens=options.overlap_tokens,
                    metadata={"url": fetched.url, "title": extracted.metadata.title or ""},
                )
            screenshot = None
            if fetched.screenshot:
                screenshot = base64.b64encode(fetched.screenshot).decode("ascii")
            warnings = list(fetched.warnings)
            if site is not None:
                warnings.append(f"site_extractor:{site.kind}")
            if request.render == "http" and "screenshot" in request.formats:
                warnings.append("screenshot_requires_browser")
            extracted.metadata.sourceURL = fetched.url
            extracted.metadata.statusCode = fetched.status_code
            data = ScrapeData(
                url=fetched.url,
                markdown=extracted.markdown,
                html=extracted.html,
                raw_html=fetched.text if "raw_html" in request.formats else None,
                links=extracted.links,
                metadata=extracted.metadata,
                screenshot=screenshot,
                chunks=chunks,
                status_code=fetched.status_code,
                content_type=fetched.content_type,
                render_mode=fetched.render_mode,
                warnings=warnings,
                structured=structured,
            )
        extract_ms = int((time.perf_counter() - extract_started) * 1000)
        data.timings_ms = {
            "total_ms": int((time.perf_counter() - started) * 1000),
            "fetch_ms": fetch_ms,
            "extract_ms": extract_ms,
        }
        data = _apply_formats(data, request.formats or ["markdown"])
        if not data.fetch_tier:
            data.fetch_tier = getattr(fetched, "tier", None) or data.fetch_tier
        _note_block(data)
        if request.cache and settings.cache_enabled and "screenshot" not in request.formats:
            encoded = data.model_dump(mode="json")
            blob = json.dumps(encoded)
            if len(blob) < 1_500_000:
                await cache.set(key, encoded, settings.cache_ttl_seconds)
        log.info(
            "scrape",
            extra={
                "data": {
                    "url": safe_url(data.url),
                    "status": data.status_code,
                    "render_mode": data.render_mode,
                    "ms": data.timings_ms.get("total_ms"),
                }
            },
        )
        return data
    finally:
        if own_client:
            await client.aclose()


def _from_feed(fetched: RawFetch, request: ScrapeRequest) -> ScrapeData | None:
    text = fetched.text or ""
    if not text and fetched.content:
        text = fetched.content.decode("utf-8", "replace")
    if not looks_like_feed(text, fetched.content_type or "", fetched.url):
        return None
    title, items = parse_feed(text)
    if not items:
        return None
    markdown = items_to_markdown(title or "Feed", items)
    chunks = None
    if "chunks" in request.formats:
        options = request.chunk or ChunkOptions()
        chunks = chunk_markdown(
            markdown,
            max_tokens=options.max_tokens,
            overlap_tokens=options.overlap_tokens,
            metadata={"url": fetched.url, "title": title or ""},
        )
    return ScrapeData(
        url=fetched.url,
        markdown=markdown,
        html=None,
        raw_html=text if "raw_html" in request.formats else None,
        links=[LinkItem(url=item.link, text=item.title) for item in items if item.link],
        metadata=PageMetadata(title=title or "Feed", description="RSS or Atom feed"),
        chunks=chunks,
        status_code=fetched.status_code,
        content_type=fetched.content_type,
        render_mode="rss",
        warnings=[*fetched.warnings, "feed"],
        fetch_tier="feed",
    )


def known_formats() -> set[str]:
    return set(FORMATS)


def _note_block(data: ScrapeData) -> None:
    if data.block_reason:
        return
    vendor = challenge_vendor(data.markdown or "", data.status_code or 200)
    if vendor or "challenge_unresolved" in data.warnings:
        data.block_reason = vendor or "challenge"


async def _from_adapter(request: ScrapeRequest, *, settings: Settings, client: httpx.AsyncClient) -> ScrapeData | None:
    adapter = adapter_for(request.url)
    if adapter is None:
        return None
    # Adapters return Markdown from an API, so they cannot serve raw HTML for selector extraction.
    interactive = bool(
        request.actions
        or request.wait_for
        or "screenshot" in request.formats
        or "raw_html" in request.formats
        or request.render == "browser"
    )
    if interactive and getattr(adapter, "name", "") != "reddit":
        return None
    try:
        adapted = await fetch_via_adapter(request, settings=settings, client=client)
        if adapted is not None:
            adapted.fetch_tier = adapted.fetch_tier or "api"
        return adapted
    except DungScraperError as exc:
        if str(getattr(adapter, "name", "")) == "reddit" or exc.code.startswith("reddit_"):
            raise
        log.info("adapter failed", extra={"data": {"adapter": getattr(adapter, "name", ""), "error": exc.message}})
        return None
