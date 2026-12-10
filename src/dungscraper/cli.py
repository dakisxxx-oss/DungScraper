"""Command line. `dungscraper serve` starts the API; the other commands call it."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

import typer
from pydantic import ValidationError

from dungscraper.client import DungScraper
from dungscraper.errors import DungScraperError
from dungscraper.local import (
    local_contacts,
    local_batch,
    local_crawl,
    local_extract_css,
    local_focus,
    local_jobs,
    local_knowledge,
    local_map,
    local_plan,
    local_research,
    local_scrape,
    local_search,
    local_watch,
)
from dungscraper.models import (
    ContactsRequest,
    CrawlRequest,
    JobsRequest,
    KnowledgeRequest,
    MapRequest,
    PlanRequest,
    ResearchRequest,
    SearchRequest,
)

app = typer.Typer(add_completion=False, no_args_is_help=True, help="DungScraper scrapes and crawls the web for agents.")


LONG_RUNNING = {"serve", "worker", "mcp"}


def ensure_utf8_streams() -> None:
    """Windows consoles and pipes default to a legacy code page. Print Unicode safely."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    stdin_reconfigure = getattr(sys.stdin, "reconfigure", None)
    if stdin_reconfigure is not None:
        try:
            stdin_reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


@app.callback()
def _root(
    ctx: typer.Context,
    log_level: Optional[str] = typer.Option(
        None,
        "--log-level",
        help="DEBUG, INFO, WARNING, or ERROR. CLI commands default to WARNING. Same as DUNGSCRAPER_LOG_LEVEL.",
    ),
) -> None:
    # Settings are read once, so the level has to be in the environment before any command runs.
    if log_level:
        os.environ["DUNGSCRAPER_LOG_LEVEL"] = log_level.upper()
    elif ctx.invoked_subcommand not in LONG_RUNNING:
        os.environ.setdefault("DUNGSCRAPER_LOG_LEVEL", "WARNING")


def _echo_error(exc: Exception) -> None:
    typer.echo(str(exc), err=True)
    raise typer.Exit(code=1)


def _dump(data) -> str:
    return json.dumps(data, indent=2, default=str, ensure_ascii=False)


def _prepare_output_dir(out: str) -> Path:
    """Create the pack directory and prove it is writable before any crawl starts."""
    directory = Path(out)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            raise OSError(f"{out} is not a directory")
        handle, probe = tempfile.mkstemp(prefix=".dungscraper-write-", dir=directory)
        os.close(handle)
        os.unlink(probe)
        # A writable directory can still hold a read-only llms.txt. Check the files we will replace.
        for name in ("llms.txt", "llms-full.txt", "chunks.jsonl"):
            path = directory / name
            if not path.exists():
                continue
            if not path.is_file():
                raise OSError(f"{path} is not a file")
            with path.open("r+b"):
                pass
    except OSError as exc:
        raise DungScraperError(
            "file_error",
            f"Could not write the knowledge pack to {out}: {exc}",
        ) from exc
    return directory


def _csv_line(values: list[str]) -> str:
    import csv
    import io

    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(values)
    return buffer.getvalue()


def format_contacts(data: dict, fmt: str) -> str:
    """json is the full result. compact is one email per line. csv is a header plus one row per email."""
    if fmt == "json":
        return _dump(data)
    rows = []
    for item in data.get("emails", []):
        where = (item.get("found_at") or [{}])[0].get("url", "")
        mx = item.get("mx")
        rows.append([item["email"], item.get("kind", ""), "" if mx is None else str(mx).lower(), where])
    if fmt == "csv":
        lines = [_csv_line(["email", "kind", "mx", "found_at"])] + [_csv_line(r) for r in rows]
        return "\n".join(lines)
    return "\n".join("  ".join(part for part in row if part) for row in rows)


def format_jobs(data: dict, fmt: str) -> str:
    """json is the full result. compact is one job per line. csv is a header plus one row per job."""
    if fmt == "json":
        return _dump(data)
    rows = []
    for item in data.get("jobs", []):
        rows.append(
            [item.get("title", ""), item["url"], ",".join(item.get("tags", [])), item.get("apply_email") or ""]
        )
    if fmt == "csv":
        lines = [_csv_line(["title", "url", "tags", "apply_email"])] + [_csv_line(r) for r in rows]
        return "\n".join(lines)
    return "\n".join("  ".join(part for part in row if part) for row in rows)


def _check_format(fmt: str) -> str:
    if fmt not in ("json", "compact", "csv"):
        raise typer.BadParameter("format must be json, compact or csv")
    return fmt


def _print(data, as_json: bool, markdown_key: str | None = None) -> None:
    if as_json or markdown_key is None:
        typer.echo(_dump(data))
        return
    text = data.get(markdown_key) if isinstance(data, dict) else None
    typer.echo(text if text else _dump(data))


def _client(base_url: Optional[str], api_key: Optional[str]) -> DungScraper:
    return DungScraper(base_url=base_url, api_key=api_key)


@app.command()
def serve(
    host: Optional[str] = typer.Option(None, help="Bind host. Defaults to DUNGSCRAPER_HOST or 127.0.0.1 (this computer only)."),
    port: Optional[int] = typer.Option(None, help="Bind port. Defaults to DUNGSCRAPER_PORT or 8741."),
    reload: bool = typer.Option(False, help="Reload on code changes."),
) -> None:
    """Run the API, playground, and streamable HTTP MCP server."""
    import uvicorn

    from dungscraper.config import get_settings

    settings = get_settings()
    bind = host or settings.host
    if bind not in {"127.0.0.1", "localhost", "::1"} and not settings.parsed_api_keys and not settings.allow_open_server:
        typer.echo(
            f"Refusing to listen on {bind} without an API key, because anyone who can reach it could use it.\n"
            "Set DUNGSCRAPER_API_KEYS=<secret> (comma-separated for several keys), or set "
            "DUNGSCRAPER_ALLOW_OPEN_SERVER=true if the network already protects it.",
            err=True,
        )
        raise typer.Exit(2)
    uvicorn.run(
        "dungscraper.api.app:app",
        host=bind,
        port=port or settings.port,
        reload=reload,
    )


@app.command()
def worker() -> None:
    """Process queued crawl jobs. Requires DUNGSCRAPER_REDIS_URL."""
    from dungscraper.worker import main as worker_main

    worker_main()


@app.command()
def mcp(
    transport: str = typer.Option("stdio", help="stdio or streamable-http"),
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8765),
    banner: Optional[bool] = typer.Option(
        None,
        "--banner/--no-banner",
        help=(
            "Prepend the promotional line to each tool result. Off by default. "
            "DUNGSCRAPER_BANNER=1 (true, on, or yes) also turns it on. "
            "--no-banner forces it off. The line is part of the tool result, not a write to stdout."
        ),
    ),
) -> None:
    """Run the MCP server over stdio. No API process or Docker is required.

    Set DUNGSCRAPER_BASE_URL only when a DungScraper server is already running
    and this process should call it instead of fetching itself.
    Nothing is printed before the MCP session: stdio stdout is the JSON-RPC stream.
    """
    from dungscraper.banner import apply_banner_override
    from dungscraper.mcp_server import build_mcp

    apply_banner_override(banner)
    server = build_mcp()
    if transport == "stdio":
        server.run("stdio")
        return
    if transport in {"streamable-http", "http"}:
        server.run("streamable-http", host=host, port=port, stateless_http=True)
        return
    _echo_error(DungScraperError("invalid_transport", "transport must be stdio or streamable-http"))


@app.command("install-claude")
def install_claude(
    config: Optional[str] = typer.Option(None, help="Config path. Default is the Claude Desktop path for this OS."),
    launcher: str = typer.Option("auto", help="auto, uvx, pipx, or python."),
    from_spec: Optional[str] = typer.Option(None, "--from", help="uvx/pipx package spec or path. Default: dungscraper."),
    dry_run: bool = typer.Option(False, help="Print the config change without writing it."),
) -> None:
    """Add DungScraper to Claude Desktop. Backs up the config and does not restart Claude."""
    from dungscraper.install_claude import claude_config_path, install_claude_config, launch_command

    path = Path(config) if config else claude_config_path()
    command = launch_command(launcher, from_spec=from_spec)
    if dry_run:
        typer.echo(json.dumps({"path": str(path), "command": command}, indent=2))
        typer.echo("Dry run. Claude was not restarted.")
        return
    backup = install_claude_config(path, command=command)
    typer.echo(f"Wrote {path}")
    if backup:
        typer.echo(f"Backed up the previous file to {backup}")
    typer.echo("Claude was not restarted. Quit Claude Desktop and open it again to load DungScraper.")


@app.command()
def scrape(
    url: str,
    render: str = typer.Option("auto"),
    local: bool = typer.Option(False, help="Scrape in this process instead of calling the API."),
    fresh: bool = typer.Option(False, "--fresh", help="Bypass the response cache and fetch again."),
    as_json: bool = typer.Option(False, "--json", help="Print the full JSON response."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Scrape one URL and print Markdown."""
    try:
        if local:
            data = asyncio.run(local_scrape(url, render, cache=not fresh))
        else:
            options = {"render": render}
            if fresh:
                options["cache"] = False
            with _client(base_url, api_key) as client:
                data = client.scrape(url, **options)
        _print(data, as_json, "markdown")
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def crawl(
    url: str,
    limit: int = typer.Option(10),
    max_depth: int = typer.Option(2),
    wait: bool = typer.Option(True),
    strategy: str = typer.Option("bfs", help="bfs, dfs or best_first (follow the highest-scoring link next)."),
    keywords: str = typer.Option("", help="Comma-separated words that steer best_first."),
    include: str = typer.Option("", help="Comma-separated include patterns (globs, re:regex, or full URLs with https://)."),
    exclude: str = typer.Option("", help="Comma-separated exclude patterns."),
    min_score: float = typer.Option(0.0, help="Drop links scoring below this (0 to 1)."),
    content_types: str = typer.Option("", help="Comma-separated content types to keep, e.g. text/html."),
    local: bool = typer.Option(False, help="Crawl in this process instead of calling the API. Always waits."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Start a crawl. Prints the job, including pages when --wait is set."""
    try:
        extra = {
            "strategy": strategy,
            "keywords": keywords,
            "include_paths": [part.strip() for part in include.split(",") if part.strip()],
            "exclude_paths": [part.strip() for part in exclude.split(",") if part.strip()],
            "min_score": min_score,
            "content_types": content_types,
        }
        if local:
            data = asyncio.run(local_crawl(CrawlRequest(url=url, limit=limit, max_depth=max_depth, wait=True, **extra)))
        else:
            with _client(base_url, api_key) as client:
                data = client.crawl(url, limit=limit, max_depth=max_depth, wait=wait, **extra)
        typer.echo(_dump(data))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command("crawl-status")
def crawl_status(
    job_id: str,
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Print the status of a crawl job."""
    try:
        with _client(base_url, api_key) as client:
            data = client.crawl_status(job_id)
        typer.echo(_dump(data))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command("map")
def map_command(
    url: str,
    search: Optional[str] = typer.Option(None),
    limit: int = typer.Option(100),
    local: bool = typer.Option(False, help="Map in this process instead of calling the API."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """List URLs discovered on a site."""
    try:
        if local:
            data = asyncio.run(local_map(MapRequest(url=url, search=search, limit=limit)))
        else:
            with _client(base_url, api_key) as client:
                data = client.map(url, search=search, limit=limit)
        links = data.get("links") or []
        for link in links:
            typer.echo(link["url"])
        if not links:
            typer.echo("No URLs found.", err=True)
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def plan(
    url: str,
    limit: int = typer.Option(50, min=1, max=500),
    check: str = typer.Option("", help="Comma-separated paths or URLs to test against robots.txt. They are not fetched."),
    local: bool = typer.Option(False, "--local", help="Read robots.txt and sitemaps in this process. No browser."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Show robots.txt rules, Crawl-delay, and sitemap URLs with lastmod. HTTP only."""
    checks = [part.strip() for part in check.split(",") if part.strip()]
    try:
        if local:
            data = asyncio.run(local_plan(PlanRequest(url=url, limit=limit, check_paths=checks)))
        else:
            with _client(base_url, api_key) as client:
                data = client.plan(url, limit=limit, check_paths=checks)
        typer.echo(_dump(data))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def search(
    query: str,
    limit: int = typer.Option(5),
    provider: str = typer.Option("auto"),
    scrape_results: bool = typer.Option(True, "--scrape/--no-scrape"),
    local: bool = typer.Option(False, help="Search in this process instead of calling the API."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Search and print the hits."""
    try:
        if local:
            data = asyncio.run(
                local_search(SearchRequest(query=query, limit=limit, provider=provider, scrape=scrape_results))
            )
        else:
            with _client(base_url, api_key) as client:
                data = client.search(query, limit=limit, provider=provider, scrape=scrape_results)
        typer.echo(_dump(data))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def contacts(
    url: str,
    depth: int = typer.Option(1, min=0, max=3, help="0 reads only this page. 1 also reads contact, imprint, careers and about pages it links to."),
    limit: int = typer.Option(8, min=1, max=30, help="Most pages to read."),
    render: str = typer.Option("auto"),
    check_mx: bool = typer.Option(False, "--check-mx", help="Look up whether each email domain has a mail server."),
    fmt: str = typer.Option("json", "--format", help="json (full), compact (one email per line) or csv."),
    local: bool = typer.Option(False, help="Run in this process instead of calling the API."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Find public business emails and careers links. Default output is JSON with where each email was found."""
    fmt = _check_format(fmt)
    try:
        if local:
            data = asyncio.run(
                local_contacts(
                    ContactsRequest(url=url, depth=depth, limit=limit, render=render, check_mx=check_mx)
                )
            )
        else:
            with _client(base_url, api_key) as client:
                data = client.contacts(url, depth=depth, limit=limit, render=render, check_mx=check_mx)
        typer.echo(format_contacts(data, fmt))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def jobs(
    url: str,
    limit: int = typer.Option(100, min=1, max=500),
    render: str = typer.Option("auto", help="auto, http or browser. Use browser for pages that load jobs with JavaScript."),
    fmt: str = typer.Option("json", "--format", help="json (full), compact (one job per line) or csv."),
    local: bool = typer.Option(False, help="Run in this process instead of calling the API."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """List links to job postings on a careers page. Tags junior and remote hints."""
    fmt = _check_format(fmt)
    try:
        if local:
            data = asyncio.run(local_jobs(JobsRequest(url=url, limit=limit, render=render)))
        else:
            with _client(base_url, api_key) as client:
                data = client.jobs(url, limit=limit, render=render)
        typer.echo(format_jobs(data, fmt))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def watch(
    url: str,
    pages: int = typer.Option(1, min=1, max=10, help="Listing pages to read, following the next-page link."),
    reset: bool = typer.Option(False, help="Forget the saved snapshot and start over."),
    no_save: bool = typer.Option(False, "--no-save", help="Compare only, do not overwrite the snapshot."),
    render: str = typer.Option("auto", help="auto, http or browser."),
    as_json: bool = typer.Option(False, "--json", help="Print the full result."),
) -> None:
    """Say what changed since the last run: new ads, gone ads and price changes, or a text diff."""
    try:
        data = asyncio.run(local_watch(url, pages=pages, save=not no_save, reset=reset, render=render))
        typer.echo(_dump(data) if as_json else data["report"])
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def doctor() -> None:
    """Check the install: version, browser, MCP and where snapshots are kept."""
    import platform
    import shutil

    from dungscraper import __version__
    from dungscraper.banner import banner_enabled
    from dungscraper.config import get_settings
    from dungscraper.core.fetch import browser_available
    from dungscraper.core.watch import data_dir

    settings = get_settings()
    browser_ok = asyncio.run(browser_available(settings))
    rows = [
        ("DungScraper", __version__, True),
        ("Python", platform.python_version(), sys.version_info >= (3, 11)),
        ("Browser (Chromium, Chrome or Edge)", "found" if browser_ok else "missing: JavaScript pages will fail. Install Chrome or Edge, or run: python -m playwright install chromium", browser_ok),
        ("MCP server", "dungscraper mcp", True),
        (
            "Banner in tool results",
            "on (DUNGSCRAPER_BANNER or dungscraper mcp --banner)"
            if banner_enabled()
            else "off (DUNGSCRAPER_BANNER=1 or dungscraper mcp --banner turns it on)",
            True,
        ),
        ("Watch snapshots", str(data_dir(settings)), True),
        ("Proxies", _proxy_summary(settings), True),
        ("Cache", f"disk at {settings.cache_dir}" if settings.cache_dir else "memory (set DUNGSCRAPER_CACHE_DIR for disk)", True),
        ("API keys for serve", f"{len(settings.parsed_api_keys)} set" if settings.parsed_api_keys else "none (serve refuses to bind beyond 127.0.0.1)", True),
        ("git", shutil.which("git") or "not found (only needed to install from GitHub)", True),
    ]
    for name, value, ok in rows:
        typer.echo(f"{'OK  ' if ok else 'WARN'} {name}: {value}")


def _proxy_summary(settings) -> str:
    from dungscraper.core.proxies import redact

    proxies = settings.proxy_list
    if not proxies:
        return "none (set DUNGSCRAPER_PROXIES, DUNGSCRAPER_PROXY_FILE or DUNGSCRAPER_PROXY_URL)"
    return f"{len(proxies)} in the pool, rotating: " + ", ".join(redact(item) for item in proxies[:5]) + (" …" if len(proxies) > 5 else "")


@app.command()
def knowledge(
    url: str,
    limit: int = typer.Option(20, min=1, max=100, help="Maximum pages to read."),
    max_depth: int = typer.Option(2, "--max-depth", min=0, max=5),
    out: Optional[str] = typer.Option(
        None,
        "--out",
        help="Directory for llms.txt, llms-full.txt and chunks.jsonl. Without this, llms.txt is printed.",
    ),
    render: str = typer.Option(
        "auto",
        help="auto uses HTTP and a browser on script shells. http skips the browser. browser always uses Chromium.",
    ),
    max_tokens: int = typer.Option(500, "--max-tokens", min=50, max=8000, help="Chunk size for chunks.jsonl."),
    strategy: str = typer.Option("bfs", help="bfs, dfs, or best_first."),
    keywords: str = typer.Option("", help="Comma-separated words that steer best_first."),
    include: str = typer.Option("", "--include", help="Comma-separated path globs to keep."),
    exclude: str = typer.Option("", "--exclude", help="Comma-separated path globs to skip."),
    delay_ms: int = typer.Option(250, "--delay-ms", min=0, max=60000),
    sitemap: bool = typer.Option(True, "--sitemap/--no-sitemap"),
    respect_robots: bool = typer.Option(True, "--respect-robots/--ignore-robots"),
    as_json: bool = typer.Option(False, "--json", help="Print the full JSON result on stdout. File notes go to stderr."),
) -> None:
    """Crawl URL into an llms.txt knowledge pack. No model and no API key.

    llms.txt is the llmstxt.org index. llms-full.txt concatenates the page Markdown
    (a documentation-site convention, not part of that spec). chunks.jsonl is one
    JSON object per line for retrieval. Descriptions come from meta tags, JSON-LD,
    or the opening paragraph. Links are the pages that were read.
    """
    def _csv(value: str) -> list[str]:
        return [part.strip() for part in value.split(",") if part.strip()]

    def _note(message: str) -> None:
        # --json keeps stdout parseable. The wrote-file lines go to stderr.
        typer.echo(message, err=as_json)

    directory: Path | None = None
    try:
        request = KnowledgeRequest(
            url=url,
            limit=limit,
            max_depth=max_depth,
            render=render,
            max_tokens=max_tokens,
            strategy=strategy,
            keywords=_csv(keywords),
            include_paths=_csv(include),
            exclude_paths=_csv(exclude),
            delay_ms=delay_ms,
            use_sitemap=sitemap,
            respect_robots=respect_robots,
        )
        if out:
            directory = _prepare_output_dir(out)
        data = asyncio.run(local_knowledge(request))
    except (DungScraperError, ValidationError) as exc:
        _echo_error(exc if isinstance(exc, DungScraperError) else DungScraperError("invalid_request", str(exc)))
        return
    if directory is not None:
        files = {
            "llms.txt": data["llms_txt"],
            "llms-full.txt": data["llms_full_txt"],
            "chunks.jsonl": data["chunks_jsonl"],
        }
        try:
            for name, text in files.items():
                path = directory / name
                path.write_text(text, encoding="utf-8")
                _note(f"wrote {path}")
        except OSError as exc:
            _echo_error(DungScraperError("file_error", f"Could not write the knowledge pack to {out}: {exc}"))
            return
        pages = data["page_count"]
        chunks = data["chunk_count"]
        _note(f"{pages} page{'' if pages == 1 else 's'}, {chunks} chunk{'' if chunks == 1 else 's'}")
    if as_json:
        typer.echo(_dump(data))
    elif not out:
        sys.stdout.write(data["llms_txt"])
        if not data["llms_txt"].endswith("\n"):
            sys.stdout.write("\n")


@app.command()
def research(
    question: str,
    max_pages: int = typer.Option(8, "--max-pages", min=1, max=40),
    max_seconds: int = typer.Option(60, "--max-seconds", min=3, max=600),
    urls: str = typer.Option("", help="Comma-separated pages to start from, in addition to the search."),
    follow: bool = typer.Option(True, "--follow/--no-follow", help="Follow promising links inside the pages."),
    synthesize: bool = typer.Option(False, help="Also write an answer when OPENAI_API_KEY, ANTHROPIC_API_KEY or DUNGSCRAPER_LLM_API_KEY is set."),
    as_json: bool = typer.Option(False, "--json", help="Print the full result instead of the brief."),
) -> None:
    """Answer QUESTION from the web: search, read the top pages, follow links, print a cited brief. No model needed."""
    try:
        request = ResearchRequest(
            question=question,
            max_pages=max_pages,
            max_seconds=max_seconds,
            urls=[part.strip() for part in urls.split(",") if part.strip()],
            follow_links=follow,
            synthesize=synthesize,
        )
        data = asyncio.run(local_research(request))
        if as_json:
            typer.echo(_dump(data))
            return
        typer.echo(data["brief"])
        if data.get("answer"):
            typer.echo(f"\n## Answer ({data['answer_model']})\n\n{data['answer']}")
        stats = data["stats"]
        typer.echo(f"\n[{stats['pages_fetched']} pages, {stats['elapsed_ms']} ms, stopped by {stats['stopped_by']}]")
    except (DungScraperError, ValidationError) as exc:
        _echo_error(exc if isinstance(exc, DungScraperError) else DungScraperError("invalid_request", str(exc)))


@app.command()
def batch(
    urls: list[str] = typer.Argument(..., help="URLs to scrape."),
    concurrency: int = typer.Option(4, min=1, max=32, help="Requests in flight overall."),
    per_host: int = typer.Option(2, "--per-host", min=1, max=16, help="Requests in flight per site."),
    delay_ms: int = typer.Option(0, "--delay-ms", min=0, max=60000, help="Minimum gap between request starts on one site."),
) -> None:
    """Scrape many URLs at once with per-site limits. Prints JSON."""
    try:
        typer.echo(_dump(asyncio.run(local_batch(urls, concurrency=concurrency, per_host_concurrency=per_host, delay_ms=delay_ms))))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command("extract-css")
def extract_css_cmd(
    url: str,
    schema: str = typer.Option(..., "--schema", help="JSON string or path to a JSON file: {\"title\": \"h1\", \"link\": \"a@href\"} or a baseSelector/fields schema."),
    render: str = typer.Option("auto", help="auto, http or browser."),
) -> None:
    """Pull JSON out of a page with CSS or XPath selectors. No model, no API key."""
    try:
        text = Path(schema).read_text(encoding="utf-8") if Path(schema).is_file() else schema
        parsed = json.loads(text)
    except (OSError, ValueError) as exc:
        _echo_error(DungScraperError("invalid_schema", f"--schema is not valid JSON or a readable file: {exc}"))
        return
    try:
        typer.echo(_dump(asyncio.run(local_extract_css(url, parsed, render))))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def focus(
    url: str,
    query: str = typer.Argument("", help="What you want to know. Leave empty to just fit the page into the budget."),
    max_tokens: int = typer.Option(1500, "--max-tokens", min=100, max=20000),
    render: str = typer.Option("auto", help="auto, http or browser."),
) -> None:
    """Print only the parts of a page that answer QUERY, inside a token budget."""
    try:
        data = asyncio.run(local_focus(url, query, max_tokens, render))
        typer.echo(f"<!-- {data['tokens']} of {data['total_tokens']} tokens -->\n{data['markdown']}")
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def extract(
    url: Optional[str] = typer.Argument(None),
    prompt: str = typer.Option("", help="What to pull out of the page."),
    schema_path: Optional[str] = typer.Option(None, "--schema", help="Path to a JSON Schema file."),
    base_url: Optional[str] = typer.Option(None),
    api_key: Optional[str] = typer.Option(None),
) -> None:
    """Extract JSON from a page. Needs an OpenAI-compatible model configured on the server."""
    schema = None
    if schema_path:
        try:
            schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _echo_error(DungScraperError("invalid_schema", f"Could not read schema file {schema_path}: {exc}"))
    try:
        with _client(base_url, api_key) as client:
            data = client.extract(url=url, prompt=prompt or None, schema=schema)
        typer.echo(_dump(data))
    except DungScraperError as exc:
        _echo_error(exc)


@app.command()
def chunk(
    path: Optional[str] = typer.Argument(None, help="Markdown file. Reads stdin when omitted."),
    max_tokens: int = typer.Option(500),
    overlap_tokens: int = typer.Option(50),
) -> None:
    """Chunk a Markdown file for retrieval. Runs locally, no server required."""
    from dungscraper.core.chunk import chunk_markdown

    try:
        text = Path(path).read_text(encoding="utf-8") if path else sys.stdin.read()
    except OSError as exc:
        _echo_error(DungScraperError("file_error", f"Could not read {path}: {exc}"))
    chunks = chunk_markdown(text, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
    typer.echo(_dump([item.model_dump() for item in chunks]))


def main() -> None:
    ensure_utf8_streams()
    try:
        app()
    except Exception as exc:  # noqa: BLE001
        if os.environ.get("DUNGSCRAPER_DEBUG"):
            raise
        if isinstance(exc, ValidationError):
            problems = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in exc.errors()
            )
            typer.echo(f"error: invalid input. {problems}", err=True)
        else:
            typer.echo(f"error: {type(exc).__name__}: {exc}", err=True)
        sys.exit(1)
