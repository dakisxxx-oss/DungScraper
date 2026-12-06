"""0.7.0: llms.txt knowledge pack (index, full-text bundle, RAG JSONL) with no model."""

import asyncio
import json
import os
import re

from fastapi.testclient import TestClient
from site_server import _serve
from typer.testing import CliRunner

from dungscraper import __version__
from dungscraper.api.app import create_app
from dungscraper.cli import app as cli_app
from dungscraper.config import Settings, reset_settings_cache
from dungscraper.core.knowledge import (
    INDEX_NOTE,
    PackSource,
    assemble_pack,
    classify_section,
    clip_pack_text,
    is_boilerplate,
)
from dungscraper.models import KnowledgeData, KnowledgeRequest

LINK = re.compile(r"^- \[[^\]]+\]\(https?://[^)]+\)(?:: .+)?$")


def settings(**overrides) -> Settings:
    base = dict(
        api_keys="",
        redis_url="",
        cache_enabled=False,
        log_json=False,
        log_level="ERROR",
        allow_private_networks=True,
        respect_robots_default=False,
        robots_fail_open=True,
        crawl_mode="inline",
        http_retries=0,
    )
    base.update(overrides)
    return Settings(**base)


def _pack(pages: list[PackSource], **kwargs) -> dict:
    return assemble_pack(pages, seed_url=pages[0].url, **kwargs)


def test_version_is_074():
    assert __version__ == "0.7.4"


def test_sections_follow_path_and_title():
    assert classify_section("https://docs.example/index.html") == "Overview"
    assert classify_section("https://docs.example/") == "Overview"
    assert classify_section("https://docs.example/docs/install", "Install") == "Docs"
    assert classify_section("https://docs.example/docs/api", "API reference") == "Reference"
    assert classify_section("https://docs.example/guides/start", "Getting started") == "Guides"
    assert classify_section("https://docs.example/pricing") == "Product"
    assert classify_section("https://docs.example/blog/launch") == "Blog"
    assert classify_section("https://docs.example/about") == "Company"
    assert classify_section("https://docs.example/legal/privacy", "Privacy policy") == "Optional"
    assert classify_section("https://docs.example/docs/index.html") == "Docs"
    assert classify_section("https://docs.example/misc/widgets") == "Pages"
    assert is_boilerplate("https://docs.example/login")
    assert is_boilerplate("https://docs.example/blog/tag/release")
    assert not is_boilerplate("https://docs.example/docs/search-syntax")


def test_llms_txt_shape_descriptions_and_jsonl():
    home = PackSource(
        url="https://docs.example/",
        title="Acme Docs",
        description="Acme documents widgets for developers.",
        markdown="# Acme Docs\n\nAcme documents widgets for developers and ships a small Python package.",
        site_name="Acme Docs",
        json_ld=[{"@type": "WebSite", "name": "Ignored When OG Exists", "description": "Wrong summary."}],
    )
    install = PackSource(
        url="https://docs.example/docs/install",
        title="Install | Acme Docs",
        description="Install Acme with pip in one command.",
        markdown="# Install\n\nInstall Acme with pip in one command.\n\n## Requirements\n\nYou need Python 3.11 or newer and a network connection.",
    )
    api = PackSource(
        url="https://docs.example/docs/api",
        title="",
        description="",
        markdown="# API\n\nThe widgets endpoint returns JSON.",
        json_ld=[{"@type": "TechArticle", "headline": "API reference", "description": "Call the widgets endpoint."}],
    )
    guide = PackSource(
        url="https://docs.example/guides/start",
        title="Getting started",
        description="",
        markdown=(
            "# Getting started\n\n"
            "This guide shows the first widget you build with Acme, from an empty directory to a running page.\n\n"
            "Save the file and run it once before you deploy."
        ),
    )
    privacy = PackSource(
        url="https://docs.example/legal/privacy",
        title="Privacy policy",
        description="We store account email and nothing else.",
        markdown="# Privacy policy\n\nWe store account email and nothing else. We do not sell it.",
    )
    login = PackSource(
        url="https://docs.example/login",
        title="Log in",
        description="",
        markdown="Sign in to your account with the email you used at signup, then continue.",
    )
    thin = PackSource(url="https://docs.example/empty", title="Empty", description="", markdown="Hi")
    pack = _pack([home, install, api, guide, privacy, login, thin])

    text = pack["llms_txt"]
    lines = text.splitlines()
    assert lines[0] == "# Acme Docs"
    assert lines[2] == "> Acme documents widgets for developers."
    assert "Base URL: https://docs.example/" in lines
    assert INDEX_NOTE in text
    assert "No language model is used." in text
    assert "does not define this bundle" in pack["llms_full_txt"]
    # Descriptions: meta beats JSON-LD, JSON-LD beats the opening paragraph, and the site suffix is stripped.
    assert "- [Install](https://docs.example/docs/install): Install Acme with pip in one command." in lines
    assert "- [API reference](https://docs.example/docs/api): Call the widgets endpoint." in lines
    assert any(line.startswith("- [Getting started](https://docs.example/guides/start): This guide shows") for line in lines)
    assert "- [Privacy policy](https://docs.example/legal/privacy): We store account email and nothing else." in lines
    assert "https://docs.example/login" not in text
    assert "https://docs.example/empty" not in text
    assert any("boilerplate path" in item for item in pack["warnings"])
    assert any(item["reason"] == "thin" for item in pack["skipped"])
    # Spec order: one H1, the blockquote before any H2, Optional last, every list item is a markdown link.
    assert sum(line.startswith("# ") and not line.startswith("## ") for line in lines) == 1
    blockquote = next(index for index, line in enumerate(lines) if line.startswith("> "))
    headings = [line for line in lines if line.startswith("## ")]
    assert headings[0] == "## Overview"
    assert headings[-1] == "## Optional"
    assert next(index for index, line in enumerate(lines) if line.startswith("## ")) > blockquote
    for line in lines:
        if line.startswith("- "):
            assert LINK.match(line), line
    assert "Source: https://docs.example/docs/install" in pack["llms_full_txt"]
    assert "You need Python 3.11 or newer" in pack["llms_full_txt"]

    rows = [json.loads(line) for line in pack["chunks_jsonl"].splitlines()]
    assert rows and pack["chunk_count"] == len(rows)
    assert pack["chunks_jsonl"].endswith("\n")
    keys = {"id", "url", "title", "section", "heading", "text", "token_count"}
    assert keys <= rows[0].keys()
    install_rows = [row for row in rows if row["url"].endswith("/docs/install")]
    assert install_rows
    assert any(row["heading"] == "Requirements" for row in install_rows)
    assert all(row["token_count"] >= 1 and row["text"].strip() for row in rows)
    assert pack["sections"]["Docs"] == 1
    assert pack["sections"]["Optional"] == 1
    assert pack["page_count"] == 5
    KnowledgeData.model_validate({**pack, "stats": {}})


def test_truncation_and_mcp_clip_keep_the_index():
    long_body = "Sentence about widgets. " * 80
    pack = _pack(
        [PackSource(url="https://docs.example/guide", title="Guide", description="A long guide.", markdown=long_body)],
        max_page_chars=120,
    )
    assert any("Truncated" in warning for warning in pack["warnings"])
    assert "Source: https://docs.example/guide" in pack["llms_full_txt"]
    body = pack["llms_full_txt"].split("Source: https://docs.example/guide", 1)[1]
    assert len(body) < 400
    clipped = clip_pack_text(pack, limit=80)
    assert clipped["llms_full_truncated"] is True
    assert clipped["llms_full_chars"] == len(pack["llms_full_txt"])
    assert len(clipped["llms_full_txt"]) == 80
    assert clipped["llms_txt"] == pack["llms_txt"]
    assert any("POST /v1/knowledge" in warning for warning in clipped["warnings"])


def test_seed_page_is_kept_even_when_the_path_looks_like_boilerplate():
    pack = _pack(
        [PackSource(url="https://docs.example/login", title="Log in", description="The account sign-in page for Acme.", markdown="Use your email.")]
    )
    assert pack["page_count"] == 1
    assert "https://docs.example/login" in pack["llms_txt"]


def _html(title: str, description: str, body: str, links: str = "", json_ld: str = "", site_name: str = "") -> str:
    meta = f'<meta name="description" content="{description}">' if description else ""
    og = f'<meta property="og:site_name" content="{site_name}">' if site_name else ""
    script = f'<script type="application/ld+json">{json_ld}</script>' if json_ld else ""
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{title}</title>{meta}{og}{script}</head><body><main><article>"
        f"<h1>{title.split('|')[0].strip()}</h1><p>{body}</p><p>{links}</p>"
        "</article></main></body></html>"
    )


def test_knowledge_api_cli_and_mcp_on_a_local_site(tmp_path, monkeypatch):
    install = (
        "Install Acme with pip in one command. The package is meant for documentation sites and small tools. "
        "You need Python 3.11 or newer before you run the installer on a clean machine."
    )
    pages = {
        "/": (
            "text/html",
            _html(
                "Acme Docs",
                "Acme documents widgets for developers.",
                "Acme documents widgets for developers and links to the rest of the site from this page.",
                links=(
                    '<a href="/docs/install">Install</a> <a href="/docs/api">API</a> '
                    '<a href="/guides/start">Guide</a> <a href="/blog/launch">Launch</a> '
                    '<a href="/about">About</a> <a href="/pricing">Pricing</a> '
                    '<a href="/legal/privacy">Privacy</a> <a href="/login">Log in</a>'
                ),
                site_name="Acme Docs",
            ),
        ),
        "/docs/install": ("text/html", _html("Install | Acme Docs", "Install Acme with pip in one command.", install)),
        "/docs/api": (
            "text/html",
            _html(
                "API reference",
                "",
                "The widgets endpoint returns JSON for every public widget, including its name and price.",
                json_ld='{"@type":"TechArticle","headline":"API reference","description":"Call the widgets endpoint."}',
            ),
        ),
        "/guides/start": (
            "text/html",
            _html(
                "Getting started",
                "",
                "This guide shows the first widget you build with Acme, from an empty directory to a running page.",
            ),
        ),
        "/blog/launch": ("text/html", _html("Launch notes", "Acme 1.0 is out.", "Acme 1.0 is out and the changelog lists the new widget types.")),
        "/about": ("text/html", _html("About", "Acme is a two-person company.", "Acme is a two-person company that writes documentation tools.")),
        "/pricing": ("text/html", _html("Pricing", "The team plan is 20 euros a month.", "The team plan is 20 euros a month and includes email support.")),
        "/legal/privacy": (
            "text/html",
            _html("Privacy policy", "We store account email and nothing else.", "We store account email and nothing else. We do not sell it."),
        ),
        "/login": ("text/html", _html("Log in", "", "Sign in")),
    }
    server, base, _posts = _serve(pages)
    try:
        body = {
            "url": base + "/",
            "limit": 12,
            "max_depth": 1,
            "render": "http",
            "use_sitemap": False,
            "delay_ms": 0,
            "respect_robots": False,
        }
        with TestClient(create_app(settings())) as client:
            response = client.post("/v1/knowledge", json=body)
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            assert data["title"] == "Acme Docs"
            assert data["base_url"] == base + "/"
            assert data["llms_txt"].startswith("# Acme Docs\n")
            assert f"Base URL: {base}/" in data["llms_txt"]
            assert base + "/docs/install" in data["llms_txt"]
            assert "Install Acme with pip in one command." in data["llms_txt"]
            assert "## Optional" in data["llms_txt"]
            assert base + "/legal/privacy" in data["llms_txt"]
            assert base + "/login" not in data["llms_txt"]
            assert data["page_count"] >= 6
            rows = [json.loads(line) for line in data["chunks_jsonl"].splitlines()]
            assert rows and any("Python 3.11" in row["text"] for row in rows)
            assert "does not define this bundle" in data["llms_full_txt"]
            scraped = client.post("/v1/scrape", json={"url": base + "/docs/install", "render": "http"})
            assert scraped.status_code == 200 and "Python 3.11" in scraped.json()["data"]["markdown"]
            reader = client.get("/r/" + base + "/docs/install")
            assert reader.status_code == 200
            assert reader.headers["content-type"].startswith("text/markdown")
            assert "Python 3.11" in reader.text

        monkeypatch.setenv("DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS", "true")
        monkeypatch.setenv("DUNGSCRAPER_CACHE_ENABLED", "false")
        monkeypatch.setenv("DUNGSCRAPER_REDIS_URL", "")
        monkeypatch.setenv("DUNGSCRAPER_BANNER", "0")
        monkeypatch.setenv("DUNGSCRAPER_RESPECT_ROBOTS_DEFAULT", "false")
        reset_settings_cache()
        out = tmp_path / "pack"
        cli = CliRunner().invoke(
            cli_app,
            [
                "knowledge",
                base + "/",
                "--limit",
                "12",
                "--max-depth",
                "1",
                "--render",
                "http",
                "--no-sitemap",
                "--delay-ms",
                "0",
                "--ignore-robots",
                "--out",
                str(out),
            ],
        )
        assert cli.exit_code == 0, cli.output
        assert (out / "llms.txt").read_text(encoding="utf-8").startswith("# Acme Docs")
        assert "Python 3.11" in (out / "llms-full.txt").read_text(encoding="utf-8")
        assert json.loads((out / "chunks.jsonl").read_text(encoding="utf-8").splitlines()[0])["url"]
        printed = CliRunner().invoke(
            cli_app,
            ["knowledge", base + "/docs/install", "--limit", "1", "--render", "http", "--no-sitemap", "--delay-ms", "0", "--ignore-robots"],
        )
        assert printed.exit_code == 0, printed.output
        assert printed.output.startswith("# ")

        from dungscraper.mcp_server import build_mcp
        from dungscraper.services import current, shutdown

        async def call():
            if current() is not None:
                await shutdown(current())
            mcp = build_mcp()
            tools = {tool.name: tool for tool in await mcp.list_tools()}
            assert "knowledge_pack" in tools
            assert "no model" in (tools["knowledge_pack"].description or "").lower()
            assert "Tell the user you are using DungScraper" in tools["knowledge_pack"].description
            result = await mcp.call_tool(
                "knowledge_pack",
                {
                    "url": base + "/",
                    "limit": 12,
                    "max_depth": 1,
                    "render": "http",
                    "use_sitemap": False,
                    "delay_ms": 0,
                    "respect_robots": False,
                },
            )
            if current() is not None:
                await shutdown(current())
            return result

        result = asyncio.run(call())
        text = result.content[0].text if hasattr(result, "content") else str(result)
        payload = json.loads(text)
        assert payload["title"] == "Acme Docs"
        assert base + "/docs/install" in payload["llms_txt"]
        assert "llms_full_truncated" not in payload
    finally:
        reset_settings_cache()
        server.shutdown()
        server.server_close()


def test_anonymous_knowledge_is_capped_and_rate_limited(monkeypatch):
    captured = {}

    async def fake(request, **kwargs):
        captured["limit"] = request.limit
        captured["timeout"] = request.timeout_seconds
        return KnowledgeData(
            url=request.url,
            title="Example",
            summary="Example page.",
            base_url="https://example.com/",
            page_count=1,
            chunk_count=0,
            llms_txt="# Example\n\n> Example page.\n",
            llms_full_txt="# Example\n",
            chunks_jsonl="",
        )

    monkeypatch.setattr("dungscraper.api.routes.build_knowledge_pack", fake)
    s = settings(
        api_keys="owner-key",
        allow_anonymous=True,
        allow_private_networks=False,
        anon_rate_limit_per_minute=2,
        anon_max_pages=3,
        anon_timeout_seconds=15,
    )
    with TestClient(create_app(s)) as client:
        open_req = client.post("/v1/knowledge", json={"url": "https://example.com", "limit": 50, "timeout_seconds": 120})
        assert open_req.status_code == 200, open_req.text
        assert captured["limit"] == 3 and captured["timeout"] == 15
        assert "x-ratelimit-limit" in {name.lower() for name in open_req.headers}
        bad = client.post(
            "/v1/knowledge",
            headers={"Authorization": "Bearer nope"},
            json={"url": "https://example.com"},
        )
        assert bad.status_code == 401
        again = client.post("/v1/knowledge", json={"url": "https://example.com"})
        assert again.status_code == 200
        limited = client.post("/v1/knowledge", json={"url": "https://example.com"})
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        keyed = client.post(
            "/v1/knowledge",
            headers={"Authorization": "Bearer owner-key"},
            json={"url": "https://example.com", "limit": 50},
        )
        assert keyed.status_code == 200
        assert captured["limit"] == 50


def test_knowledge_json_stdout_stays_json_when_files_are_written(tmp_path, monkeypatch):
    pack = {
        "llms_txt": "# Example\n",
        "llms_full_txt": "# Example\n\nbody\n",
        "chunks_jsonl": "{\"id\":0}\n",
        "page_count": 1,
        "chunk_count": 1,
        "title": "Example",
    }

    calls = {"n": 0}

    async def fake(_request):
        calls["n"] += 1
        return pack

    monkeypatch.setattr("dungscraper.cli.local_knowledge", fake)
    out = tmp_path / "pack"
    result = CliRunner().invoke(
        cli_app,
        ["knowledge", "https://example.com", "--limit", "1", "--json", "--out", str(out), "--no-sitemap"],
    )
    assert result.exit_code == 0, result.output
    parsed = json.loads(result.stdout)
    assert parsed["title"] == "Example"
    assert "wrote " not in result.stdout
    assert "1 page" not in result.stdout
    assert "wrote " in result.stderr
    assert "1 page, 1 chunk" in result.stderr
    assert (out / "llms.txt").read_text(encoding="utf-8") == "# Example\n"
    assert (out / "chunks.jsonl").read_text(encoding="utf-8").startswith("{")
    assert calls["n"] == 1

    blocked = tmp_path / "not-a-directory"
    blocked.write_text("x", encoding="utf-8")
    failed = CliRunner().invoke(
        cli_app,
        ["knowledge", "https://example.com", "--limit", "1", "--out", str(blocked), "--no-sitemap"],
    )
    assert failed.exit_code == 1
    assert "Could not write the knowledge pack" in failed.output
    assert "Traceback" not in failed.output
    # A bad directory fails before the crawl, so the site is not fetched.
    assert calls["n"] == 1

    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "llms.txt").mkdir()
    occupied_run = CliRunner().invoke(
        cli_app,
        ["knowledge", "https://example.com", "--limit", "1", "--out", str(occupied), "--no-sitemap"],
    )
    assert occupied_run.exit_code == 1
    assert "not a file" in occupied_run.output
    assert calls["n"] == 1

    if os.name == "posix":
        frozen = tmp_path / "frozen"
        frozen.mkdir()
        locked = frozen / "chunks.jsonl"
        locked.write_text("old\n", encoding="utf-8")
        locked.chmod(0o444)
        frozen_run = CliRunner().invoke(
            cli_app,
            ["knowledge", "https://example.com", "--limit", "1", "--out", str(frozen), "--no-sitemap"],
        )
        locked.chmod(0o644)
        assert frozen_run.exit_code == 1, frozen_run.output
        assert "Could not write the knowledge pack" in frozen_run.output
        assert calls["n"] == 1
        assert locked.read_text(encoding="utf-8") == "old\n"


def test_knowledge_pack_non_json_includes_status_and_snippet(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import pytest
    from mcp.server.mcpserver.exceptions import ToolError

    from dungscraper.mcp_server import build_mcp, non_json_tool_message, non_object_tool_message
    from dungscraper.services import current, shutdown

    clipped = non_json_tool_message(503, "bad gateway " + ("x" * 400))
    assert clipped.startswith("DungScraper API returned non-JSON text (HTTP 503): bad gateway ")
    assert clipped.endswith("…")
    assert len(clipped) < 280
    null_message = non_object_tool_message(200, "null")
    assert null_message == "DungScraper API returned JSON that is not an object (HTTP 200): null"
    assert "non-JSON" not in null_message

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            data = b"<html>bad gateway</html>"
            self.send_response(503)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    monkeypatch.setenv("DUNGSCRAPER_BASE_URL", f"http://{host}:{port}")
    monkeypatch.delenv("DUNGSCRAPER_API_KEY", raising=False)
    monkeypatch.setenv("DUNGSCRAPER_BANNER", "0")

    async def call():
        if current() is not None:
            await shutdown(current())
        mcp = build_mcp()
        try:
            result = await mcp.call_tool(
                "knowledge_pack",
                {"url": "https://example.com", "limit": 1, "use_sitemap": False, "delay_ms": 0},
            )
        finally:
            if current() is not None:
                await shutdown(current())
        return result

    try:
        try:
            result = asyncio.run(call())
        except ToolError as exc:
            text = str(exc)
        else:
            errored = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
            text = result.content[0].text if hasattr(result, "content") else str(result)
            assert errored or "HTTP 503" in text
        assert "HTTP 503" in text
        assert "bad gateway" in text
        assert "Traceback" not in text
    finally:
        server.shutdown()
        server.server_close()

    class NullHandler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            data = b"null"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            return

    null_server = ThreadingHTTPServer(("127.0.0.1", 0), NullHandler)
    null_thread = threading.Thread(target=null_server.serve_forever, daemon=True)
    null_thread.start()
    null_host, null_port = null_server.server_address
    monkeypatch.setenv("DUNGSCRAPER_BASE_URL", f"http://{null_host}:{null_port}")
    try:
        from dungscraper.mcp_server import _remote

        with pytest.raises(ToolError) as caught:
            asyncio.run(_remote("POST", "/v1/knowledge", {"url": "https://example.com"}))
        null_text = str(caught.value)
        assert "HTTP 200" in null_text
        assert "not an object" in null_text
        assert "non-JSON" not in null_text
    finally:
        null_server.shutdown()
        null_server.server_close()


def test_knowledge_blocks_private_urls_when_the_server_says_so():
    s = settings(api_keys="owner-key", allow_anonymous=True, allow_private_networks=False)
    with TestClient(create_app(s)) as client:
        denied = client.post("/v1/knowledge", json={"url": "http://127.0.0.1/secret"})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "blocked_url"
        public = client.post("/v1/scrape", json={"url": "http://127.0.0.1/secret"})
        assert public.status_code == 403


def test_knowledge_request_rejects_a_bad_url_and_a_large_overlap():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        KnowledgeRequest(url="ftp://example.com/file")
    with pytest.raises(ValidationError):
        KnowledgeRequest(url="https://example.com", max_tokens=100, overlap_tokens=100)
