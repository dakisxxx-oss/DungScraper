"""REST routes. Shapes are stable and documented in OpenAPI."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from dungscraper import __version__
from dungscraper.api.auth import client_ip, require_api_key
from dungscraper.core.batch import batch_scrape_urls
from dungscraper.core.contacts import find_contacts
from dungscraper.core.chunk import chunk_markdown, estimate_tokens
from dungscraper.core.diff import markdown_diff, remember_snapshot
from dungscraper.core.extract import extract_structured
from dungscraper.core.joblinks import find_job_links
from dungscraper.core.jobs import cancel_crawl, job_view, resume_crawl, start_crawl
from dungscraper.core.map import map_site
from dungscraper.core.plan import plan_site
from dungscraper.core.scrape import scrape_url
from dungscraper.core.pagetools import extract_css, focus_page
from dungscraper.core.knowledge import build_knowledge_pack
from dungscraper.core.research import research
from dungscraper.core.search import search_web
from dungscraper.errors import DungScraperError
from dungscraper.models import (
    BatchItem,
    BatchScrapeData,
    BatchScrapeRequest,
    BatchScrapeResponse,
    ChunkData,
    ChunkRequest,
    ChunkResponse,
    ContactsRequest,
    ContactsResponse,
    CssExtractRequest,
    FocusRequest,
    DiffRequest,
    DiffResponse,
    CrawlRequest,
    CrawlResponse,
    ExtractRequest,
    ExtractResponse,
    JobsRequest,
    JobsResponse,
    KnowledgeRequest,
    KnowledgeResponse,
    MapRequest,
    MapResponse,
    PlanRequest,
    PlanResponse,
    ResearchRequest,
    ScrapeRequest,
    ScrapeResponse,
    SearchRequest,
    SearchResponse,
)

bearer = HTTPBearer(auto_error=False, description="API key as Bearer token. Omit when the server has no keys configured.")


async def authorized(
    request: Request,
    response: Response,
    _credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> None:
    key = await require_api_key(request)
    settings = request.app.state.services.settings
    request.state.anonymous = bool(settings.allow_anonymous and key is None)
    usage = request.app.state.services.usage
    state = usage.check(key, request.url.path, client_ip=client_ip(request))
    request.state.key_id = state["key_id"]
    for name, value in state["headers"].items():
        response.headers[name] = value


def _cap_anon_request(request: Request, body):
    """Clamp crawl/batch size and timeouts for anonymous public use."""
    if not getattr(request.state, "anonymous", False):
        return body
    settings = request.app.state.services.settings
    updates: dict = {}
    max_pages = settings.anon_max_pages
    max_timeout = settings.anon_timeout_seconds
    if hasattr(body, "limit") and body.limit > max_pages:
        updates["limit"] = max_pages
    if hasattr(body, "max_pages") and body.max_pages > max_pages:
        updates["max_pages"] = max_pages
    if hasattr(body, "timeout_seconds") and body.timeout_seconds > max_timeout:
        updates["timeout_seconds"] = max_timeout
    if hasattr(body, "urls") and isinstance(getattr(body, "urls", None), list) and len(body.urls) > max_pages:
        updates["urls"] = list(body.urls)[:max_pages]
    return body.model_copy(update=updates) if updates else body


router = APIRouter(dependencies=[Depends(authorized)])


def _services(request: Request):
    return request.app.state.services


@router.post(
    "/v1/scrape",
    response_model=ScrapeResponse,
    response_model_exclude_none=True,
    tags=["scrape"],
    summary="Scrape one URL into Markdown",
)
async def scrape(body: ScrapeRequest, request: Request) -> ScrapeResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await scrape_url(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
    )
    return ScrapeResponse(success=True, data=data)


@router.post(
    "/v1/batch/scrape",
    response_model=BatchScrapeResponse,
    response_model_exclude_none=True,
    tags=["scrape"],
    summary="Scrape many URLs",
)
async def batch_scrape(body: BatchScrapeRequest, request: Request) -> BatchScrapeResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    results = await batch_scrape_urls(
        body.urls,
        body.scrape_options,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
        concurrency=body.concurrency,
        per_host_concurrency=body.per_host_concurrency,
        delay_ms=body.delay_ms,
        limiter=services.limiter,
    )
    return BatchScrapeResponse(success=True, data=BatchScrapeData(results=results))


@router.post(
    "/v1/crawl",
    response_model=CrawlResponse,
    response_model_exclude_none=True,
    tags=["crawl"],
    summary="Start a site crawl",
)
async def crawl(body: CrawlRequest, request: Request) -> CrawlResponse:
    body = _cap_anon_request(request, body)
    job = await start_crawl(body, _services(request))
    return CrawlResponse(success=True, data=job)


@router.get(
    "/v1/crawl/{job_id}",
    response_model=CrawlResponse,
    response_model_exclude_none=True,
    tags=["crawl"],
    summary="Poll a crawl job",
)
async def crawl_status(job_id: str, request: Request) -> CrawlResponse:
    job = await _services(request).jobs.get(job_id)
    if job is None:
        raise DungScraperError("job_not_found", f"No crawl job {job_id}.", status=404)
    return CrawlResponse(success=True, data=job_view(job))


@router.delete(
    "/v1/crawl/{job_id}",
    response_model=CrawlResponse,
    response_model_exclude_none=True,
    tags=["crawl"],
    summary="Cancel a crawl job",
)
async def crawl_cancel(job_id: str, request: Request) -> CrawlResponse:
    job = await cancel_crawl(job_id, _services(request))
    return CrawlResponse(success=True, data=job)


@router.post(
    "/v1/crawl/{job_id}/resume",
    response_model=CrawlResponse,
    response_model_exclude_none=True,
    tags=["crawl"],
    summary="Resume a crawl from its saved frontier",
)
async def crawl_resume(job_id: str, request: Request) -> CrawlResponse:
    job = await resume_crawl(job_id, _services(request))
    return CrawlResponse(success=True, data=job)


@router.post(
    "/v1/diff",
    response_model=DiffResponse,
    response_model_exclude_none=True,
    tags=["diff"],
    summary="Diff markdown against a baseline or the last snapshot",
)
async def diff_page(body: DiffRequest, request: Request) -> DiffResponse:
    body = _cap_anon_request(request, body)
    current = body.current
    baseline = body.baseline
    if body.url and current is None:
        services = _services(request)
        from dungscraper.core.scrape import scrape_url
        from dungscraper.models import ScrapeRequest

        scraped = await scrape_url(
            ScrapeRequest(url=body.url, formats=["markdown"]),
            settings=services.settings,
            client=services.client,
            cache=services.cache,
            browser=services.browser,
        )
        current = scraped.markdown or ""
        if baseline is None:
            baseline = remember_snapshot(body.url, current) or ""
    data = markdown_diff(baseline or "", current or "", url=body.url)
    return DiffResponse(success=True, data=data)


@router.post(
    "/v1/map",
    response_model=MapResponse,
    response_model_exclude_none=True,
    tags=["map"],
    summary="Discover URLs on a site",
)
async def map_urls(body: MapRequest, request: Request) -> MapResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await map_site(
        body,
        settings=services.settings,
        client=services.client,
        browser=services.browser,
    )
    return MapResponse(success=True, data=data)


@router.post(
    "/v1/plan",
    response_model=PlanResponse,
    response_model_exclude_none=True,
    tags=["map"],
    summary="Read robots.txt and sitemaps for one site",
)
async def plan(body: PlanRequest, request: Request) -> PlanResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await plan_site(body, settings=services.settings, client=services.client)
    return PlanResponse(success=True, data=data)


@router.post(
    "/v1/search",
    response_model=SearchResponse,
    response_model_exclude_none=True,
    tags=["search"],
    summary="Search the web and optionally scrape the hits",
)
async def search(body: SearchRequest, request: Request) -> SearchResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await search_web(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
    )
    return SearchResponse(success=True, data=data)


@router.post(
    "/v1/contacts",
    response_model=ContactsResponse,
    response_model_exclude_none=True,
    tags=["contacts"],
    summary="Find public business emails and careers links on a page or small site",
)
async def contacts(body: ContactsRequest, request: Request) -> ContactsResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await find_contacts(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
        limiter=services.limiter,
    )
    return ContactsResponse(success=True, data=data)


@router.post(
    "/v1/jobs",
    response_model=JobsResponse,
    response_model_exclude_none=True,
    tags=["contacts"],
    summary="List links to job postings on a careers page",
)
async def jobs(body: JobsRequest, request: Request) -> JobsResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await find_job_links(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
    )
    return JobsResponse(success=True, data=data)


@router.post(
    "/v1/extract",
    response_model=ExtractResponse,
    response_model_exclude_none=True,
    tags=["extract"],
    summary="Extract JSON with a schema or a prompt",
)
async def extract(body: ExtractRequest, request: Request) -> ExtractResponse:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await extract_structured(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
    )
    return ExtractResponse(success=True, data=data)


@router.post(
    "/v1/chunk",
    response_model=ChunkResponse,
    response_model_exclude_none=True,
    tags=["chunk"],
    summary="Split Markdown into token-aware RAG chunks",
)
async def chunk(body: ChunkRequest, request: Request) -> ChunkResponse:
    body = _cap_anon_request(request, body)
    chunks = chunk_markdown(
        body.text,
        max_tokens=body.max_tokens,
        overlap_tokens=body.overlap_tokens,
        metadata=body.metadata,
    )
    return ChunkResponse(
        success=True,
        data=ChunkData(chunks=chunks, total_tokens=sum(item.token_count for item in chunks) or estimate_tokens(body.text)),
    )


def api_version() -> str:
    return __version__


@router.post("/v1/extract/css", tags=["extract"], summary="Extract JSON with CSS or XPath selectors, no model")
async def extract_css_route(body: CssExtractRequest, request: Request) -> dict:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await extract_css(
        body, settings=services.settings, client=services.client, cache=services.cache, browser=services.browser
    )
    return {"success": True, "data": data}


@router.post("/v1/focus", tags=["scrape"], summary="Only the parts of a page that answer a query, within a token budget")
async def focus_route(body: FocusRequest, request: Request) -> dict:
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await focus_page(
        body, settings=services.settings, client=services.client, cache=services.cache, browser=services.browser
    )
    return {"success": True, "data": data}


@router.get("/r/{target:path}", tags=["scrape"], summary="Reader mode: GET /r/<url> returns Markdown", response_class=PlainTextResponse)
async def reader(target: str, request: Request, query: str = "", max_tokens: int = 0) -> PlainTextResponse:
    """Jina-style: `curl http://127.0.0.1:8741/r/https://example.com`. Add ?query=...&max_tokens=800 to focus."""
    services = _services(request)
    url = target
    for scheme in ("https", "http"):
        if url.startswith(f"{scheme}:/") and not url.startswith(f"{scheme}://"):
            url = f"{scheme}://" + url[len(scheme) + 2 :]
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    forwarded = [pair for pair in request.url.query.split("&") if pair and pair.split("=")[0] not in {"query", "max_tokens"}]
    if forwarded:
        url += ("&" if "?" in url else "?") + "&".join(forwarded)
    if query or max_tokens:
        data = await focus_page(
            FocusRequest(url=url, query=query, max_tokens=max_tokens or 1500),
            settings=services.settings, client=services.client, cache=services.cache, browser=services.browser,
        )
        text = data["markdown"]
    else:
        scraped = await scrape_url(
            ScrapeRequest(url=url, formats=["markdown", "metadata"]),
            settings=services.settings, client=services.client, cache=services.cache, browser=services.browser,
        )
        text = f"# {scraped.metadata.title}\n\n{scraped.markdown}" if scraped.metadata and scraped.metadata.title and not (scraped.markdown or "").startswith("#") else (scraped.markdown or "")
    return PlainTextResponse(text, headers={"X-Powered-By": f"DungScraper/{__version__}"}, media_type="text/markdown; charset=utf-8")


@router.post(
    "/v1/knowledge",
    response_model=KnowledgeResponse,
    response_model_exclude_none=True,
    tags=["knowledge"],
    summary="Crawl a site into llms.txt, a full-text bundle, and RAG JSONL. No model.",
)
async def knowledge(body: KnowledgeRequest, request: Request) -> KnowledgeResponse:
    """Reads a site and returns an llms.txt index, llms-full.txt (a documentation-site convention, not part of
    the llms.txt spec), and chunks.jsonl. Descriptions come from meta tags, JSON-LD, or the opening paragraph.
    Links are the pages that were read. render=auto uses HTTP first and a browser only when a page needs it."""
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await build_knowledge_pack(
        body,
        settings=services.settings,
        client=services.client,
        cache=services.cache,
        browser=services.browser,
        limiter=services.limiter,
    )
    return KnowledgeResponse(success=True, data=data)


@router.post("/v1/research", tags=["research"], summary="Answer a question from the web with cited passages, no model needed")
async def research_route(body: ResearchRequest, request: Request) -> dict:
    """Searches, reads the top pages, follows promising links within a page and time budget, and returns ranked
    passages with their sources and a cited brief. Add `synthesize: true` to also get a written answer when an
    OpenAI or Anthropic key is configured."""
    body = _cap_anon_request(request, body)
    services = _services(request)
    data = await research(
        body, settings=services.settings, client=services.client, cache=services.cache, browser=services.browser
    )
    return {"success": True, "data": data}


@router.get("/v1/usage", tags=["meta"], summary="Requests made with this API key and its remaining rate limit")
async def usage(request: Request) -> dict:
    services = _services(request)
    return {"success": True, "data": services.usage.report(getattr(request.state, "key_id", "anonymous"))}
