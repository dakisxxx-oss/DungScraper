"""Site-to-knowledge pack: llms.txt, a full-text bundle, and RAG JSONL.

No model and no API key. Descriptions come from meta tags, schema.org
JSON-LD, or the opening paragraph. Links point at the pages that were read.

llms.txt follows the llmstxt.org index (H1, blockquote, Base URL, then H2
sections of markdown links). llms-full.txt is the documentation-site
convention of concatenating those pages. It is not part of the llms.txt spec.
chunks.jsonl is one JSON object per line for a retrieval index.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from dungscraper.config import Settings
from dungscraper.core.chunk import chunk_markdown
from dungscraper.core.crawl import crawl_site
from dungscraper.core.urls import dedupe_key, host_key, origin_of
from dungscraper.errors import DungScraperError
from dungscraper.models import CrawlRequest, KnowledgeData, KnowledgeRequest, ScrapeData, ScrapeOptions
from dungscraper.security import assert_public_url

# Path segments that are almost never worth a slot in an index.
SKIP_SEGMENTS = frozenset(
    {
        "login",
        "log-in",
        "signin",
        "sign-in",
        "signup",
        "sign-up",
        "register",
        "cart",
        "checkout",
        "account",
        "wp-admin",
        "wp-login.php",
        "search",
        "tag",
        "tags",
        "author",
        "authors",
        "feed",
        "cdn-cgi",
        "amp",
    }
)

SECTION_ORDER = (
    "Overview",
    "Docs",
    "Reference",
    "Guides",
    "Product",
    "Blog",
    "Company",
    "Pages",
    "Optional",
)

# First match wins. Checked against path segments and title words.
SECTION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Optional", ("privacy", "terms", "termsofservice", "terms-of-service", "cookie", "cookies", "legal", "gdpr", "imprint", "disclaimer", "license", "licensing")),
    ("Reference", ("api", "reference", "sdk", "cli")),
    ("Guides", ("guide", "guides", "tutorial", "tutorials", "howto", "how-to", "learn", "getting-started", "quickstart", "quick-start")),
    ("Docs", ("docs", "doc", "documentation", "handbook", "manual")),
    ("Product", ("pricing", "plans", "features", "product", "enterprise", "customers")),
    ("Blog", ("blog", "news", "posts", "post", "articles", "article", "changelog", "releases")),
    ("Company", ("about", "team", "contact", "careers", "jobs", "company", "press")),
)

SECTION_BLURB = {
    "Overview": "Entry pages for the site.",
    "Docs": "Documentation pages.",
    "Reference": "API and reference pages.",
    "Guides": "Guides and tutorials.",
    "Product": "Product, pricing and feature pages.",
    "Blog": "Posts and announcements.",
    "Company": "About, contact and company pages.",
    "Pages": "Other pages from the crawl.",
    "Optional": "Secondary pages such as legal and privacy. Safe to skip when context is short.",
}

INDEX_NOTE = (
    "Descriptions come from each page's meta description, schema.org description, or opening paragraph. "
    "No language model is used. Each link is a page that was read, not a separate Markdown copy."
)

FULL_NOTE = (
    "This file concatenates the pages indexed by llms.txt. "
    "The llms.txt specification does not define this bundle. "
    "The layout is the usual documentation-site convention: a title, a source URL, and the page Markdown. "
    "chunks.jsonl holds the same text split for retrieval."
)

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_H1 = re.compile(r"^#\s+(.+?)\s*$", re.M)
_FENCE = re.compile(r"```.*?```", re.S)
_WORDS = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

MCP_TEXT_LIMIT = 32_000


@dataclass
class PackSource:
    url: str
    title: str = ""
    description: str = ""
    markdown: str = ""
    language: str = ""
    site_name: str = ""
    json_ld: list = field(default_factory=list)
    render_mode: str = ""


@dataclass
class IndexedPage:
    url: str
    title: str
    description: str
    section: str
    markdown: str
    language: str
    render_mode: str


def path_segments(url: str) -> list[str]:
    return [part.lower() for part in urlsplit(url).path.split("/") if part]


def is_boilerplate(url: str) -> bool:
    return any(part in SKIP_SEGMENTS for part in path_segments(url))


def one_line(text: str, limit: int = 220) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip().strip("\"'")
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit + 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(".,;:—- ") + "…"


def plain_text(markdown: str) -> str:
    text = _FENCE.sub(" ", markdown or "")
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"[#>*_`|]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def opening_paragraph(markdown: str) -> str:
    in_code = False
    for raw in (markdown or "").replace("\r\n", "\n").split("\n\n"):
        block = raw.strip()
        if not block:
            continue
        if block.startswith("```"):
            in_code = block.count("```") == 1
            continue
        if in_code:
            if "```" in block:
                in_code = False
            continue
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        kept = [line for line in lines if not line.startswith(("#", "|", "!"))]
        text = plain_text(" ".join(kept))
        if len(text) >= 40:
            return text
    return ""


def _tokens(url: str, title: str) -> set[str]:
    tokens: set[str] = set()
    for part in path_segments(url):
        tokens.add(part)
        tokens.add(part.replace("-", ""))
        tokens.update(piece for piece in part.split("-") if piece)
    tokens.update(_WORDS.findall((title or "").lower()))
    return tokens


def _rule_hit(tokens: set[str], words: tuple[str, ...]) -> bool:
    for word in words:
        if word in tokens or word.replace("-", "") in tokens:
            return True
    return False


def classify_section(url: str, title: str = "") -> str:
    """Group a page by its path and title. The site root is Overview."""
    path = urlsplit(url).path or "/"
    segments = path_segments(url)
    leaf = segments[-1] if segments else ""
    root_index = not segments or (len(segments) == 1 and leaf in {"index", "index.html", "index.htm"})
    if path in {"", "/"} or root_index:
        return "Overview"
    tokens = _tokens(url, title)
    for section, words in SECTION_RULES:
        if _rule_hit(tokens, words):
            return section
    return "Pages"


def _node_types(node: dict) -> set[str]:
    value = node.get("@type")
    if isinstance(value, list):
        return {str(item).lower() for item in value if item}
    return {str(value).lower()} if value else set()


def _node_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("name", "@value", "text"):
            inner = value.get(key)
            if isinstance(inner, str) and inner.strip():
                return inner.strip()
    return ""


def jsonld_text(nodes: list, key: str, prefer: set[str] | None = None) -> str:
    """First string for key. prefer limits the match to those schema.org types."""
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        if prefer is not None and not (_node_types(node) & prefer):
            continue
        text = _node_text(node.get(key))
        if text:
            return text
    return ""


def first_heading(markdown: str) -> str:
    match = _H1.search(markdown or "")
    return match.group(1).strip() if match else ""


def humanize_path(url: str) -> str:
    segments = path_segments(url)
    if not segments:
        return host_key(url) or "Home"
    leaf = re.sub(r"\.(html|htm|md|php)$", "", segments[-1], flags=re.I)
    words = leaf.replace("_", " ").replace("-", " ").strip()
    if not words:
        return host_key(url) or "Page"
    return words[:1].upper() + words[1:]


def strip_site_suffix(title: str, site_name: str) -> str:
    site = (site_name or "").strip()
    if not site:
        return title
    for sep in (" | ", " — ", " – ", " :: ", " - "):
        if sep not in title:
            continue
        left, right = title.rsplit(sep, 1)
        if right.strip().lower() == site.lower() and left.strip():
            return left.strip()
    return title


def base_url_of(url: str) -> str:
    """Origin with a trailing slash, the form the llms.txt Base URL line uses."""
    return origin_of(url).rstrip("/") + "/"


def _label(title: str) -> str:
    label = one_line(title, 140).replace("[", "").replace("]", "")
    return label or "Page"


def _link(title: str, url: str, description: str) -> str:
    safe = url.replace(" ", "%20").replace(")", "%29")
    item = f"- [{_label(title)}]({safe})"
    note = one_line(description, 220)
    if len(note) < 3 or note.lower() == _label(title).lower():
        return item
    return f"{item}: {note}"


def _keep(source: PackSource, *, seed: bool, skip_boilerplate: bool, description: str) -> str | None:
    """Return a skip reason, or None when the page belongs in the pack."""
    if not seed and skip_boilerplate and is_boilerplate(source.url):
        return "boilerplate"
    body = plain_text(source.markdown)
    # A schema.org or meta description is enough to index a short page.
    if seed or len(body) >= 40 or len(one_line(description, 300)) >= 20:
        return None
    return "thin"


def _choose_site_name(pages: list[PackSource], seed: PackSource) -> str:
    ordered = [seed, *[page for page in pages if page is not seed]]
    for page in ordered:
        if page.site_name.strip():
            return one_line(page.site_name, 120)
        name = jsonld_text(page.json_ld, "name", {"website", "organization"})
        if name:
            return one_line(name, 120)
    if seed.title.strip():
        return one_line(seed.title, 120)
    return host_key(seed.url) or seed.url


def _page_description(source: PackSource) -> str:
    if source.description.strip():
        return source.description.strip()
    typed = jsonld_text(source.json_ld, "description", {"article", "webpage", "website", "product", "techarticle"})
    if typed:
        return typed
    return jsonld_text(source.json_ld, "description") or opening_paragraph(source.markdown)


def _page_title(source: PackSource, site_name: str) -> str:
    title = source.title.strip() or jsonld_text(source.json_ld, "headline") or jsonld_text(source.json_ld, "name")
    title = title or first_heading(source.markdown) or humanize_path(source.url)
    return one_line(strip_site_suffix(title, site_name), 160)


def source_from_scrape(data: ScrapeData) -> PackSource:
    meta = data.metadata
    structured = data.structured or {}
    og = meta.og if meta is not None else {}
    return PackSource(
        url=data.url,
        title=(meta.title or "") if meta is not None else "",
        description=(meta.description or "") if meta is not None else "",
        markdown=data.markdown or "",
        language=(meta.language or "") if meta is not None else "",
        site_name=og.get("site_name") or "",
        json_ld=list(structured.get("json_ld") or []),
        render_mode=data.render_mode or "",
    )


def assemble_pack(
    sources: list[PackSource],
    *,
    seed_url: str,
    max_tokens: int = 500,
    overlap_tokens: int = 50,
    max_page_chars: int = 40_000,
    skip_boilerplate: bool = True,
) -> dict:
    """Build the three files from pages that have already been fetched."""
    if not sources:
        raise DungScraperError("empty_pack", "No pages could be read from that URL.", status=422)

    seed_key = dedupe_key(seed_url)
    deduped: list[PackSource] = []
    seen: set[str] = set()
    for source in sources:
        key = dedupe_key(source.url)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(source)
    seed = next((page for page in deduped if dedupe_key(page.url) == seed_key), deduped[0])
    site_name = _choose_site_name(deduped, seed)
    summary = one_line(
        _page_description(seed) or f"Pages read from {host_key(seed_url) or seed_url}.",
        320,
    )

    kept: list[IndexedPage] = []
    skipped: list[dict[str, str]] = []
    warnings: list[str] = []
    for source in deduped:
        reason = _keep(
            source,
            seed=source is seed,
            skip_boilerplate=skip_boilerplate,
            description=_page_description(source),
        )
        if reason == "boilerplate":
            skipped.append({"url": source.url, "reason": reason})
            continue
        if reason == "thin":
            skipped.append({"url": source.url, "reason": reason})
            warnings.append(f"Skipped {source.url}: not enough text to index.")
            continue
        body = (source.markdown or "").strip()
        if len(body) > max_page_chars:
            body = body[:max_page_chars].rstrip()
            warnings.append(
                f"Truncated {source.url} to {max_page_chars} characters in llms-full.txt and chunks.jsonl."
            )
        kept.append(
            IndexedPage(
                url=source.url,
                title=_page_title(source, site_name),
                description=one_line(_page_description(source), 300),
                section=classify_section(source.url, _page_title(source, site_name)),
                markdown=body,
                language=source.language or "",
                render_mode=source.render_mode or "",
            )
        )

    kept.sort(key=lambda page: (SECTION_ORDER.index(page.section), _path_depth(page.url), page.url))
    modes = {page.render_mode for page in kept if page.render_mode}
    render_mode = modes.pop() if len(modes) == 1 else ("mixed" if modes else "")

    groups: list[tuple[str, list[IndexedPage]]] = []
    for section in SECTION_ORDER:
        members = [page for page in kept if page.section == section]
        if members:
            groups.append((section, members))

    llms_txt = _render_llms_txt(site_name, summary, base_url_of(seed_url), groups)
    llms_full = _render_llms_full(site_name, summary, base_url_of(seed_url), kept)
    chunks_jsonl, pages_out, chunk_count = _render_jsonl(kept, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
    for item in skipped:
        if item["reason"] == "boilerplate":
            warnings.append(f"Skipped {item['url']}: boilerplate path.")

    return {
        "url": seed_url,
        "title": site_name,
        "summary": summary,
        "base_url": base_url_of(seed_url),
        "render_mode": render_mode,
        "page_count": len(kept),
        "chunk_count": chunk_count,
        "sections": {section: len(members) for section, members in groups},
        "llms_txt": llms_txt,
        "llms_full_txt": llms_full,
        "chunks_jsonl": chunks_jsonl,
        "pages": pages_out,
        "warnings": warnings,
        "skipped": skipped,
    }


def _path_depth(url: str) -> int:
    path = urlsplit(url).path.strip("/")
    if not path:
        return 0
    return path.count("/") + 1


def _render_llms_txt(title: str, summary: str, base_url: str, groups: list[tuple[str, list[IndexedPage]]]) -> str:
    lines = [f"# {title}", "", f"> {summary}", "", f"Base URL: {base_url}", "", INDEX_NOTE, ""]
    for section, members in groups:
        lines.extend(["", f"## {section}", "", SECTION_BLURB[section], ""])
        lines.extend(_link(page.title, page.url, page.description) for page in members)
    lines.append("")
    return "\n".join(lines).replace("\n\n\n", "\n\n")


def _render_llms_full(title: str, summary: str, base_url: str, pages: list[IndexedPage]) -> str:
    parts = [f"# {title}", "", f"> {summary}", "", f"Base URL: {base_url}", "", FULL_NOTE, ""]
    for page in pages:
        block = ["---", "", f"## {page.title}", "", f"Source: {page.url}", ""]
        if page.description:
            block.extend([f"> {page.description}", ""])
        if page.markdown:
            block.extend([page.markdown.rstrip(), ""])
        parts.extend(block)
    parts.append("")
    return "\n".join(parts)


def _render_jsonl(pages: list[IndexedPage], *, max_tokens: int, overlap_tokens: int):
    rows: list[dict] = []
    page_rows: list[dict] = []
    for page in pages:
        meta = {"url": page.url, "title": page.title, "section": page.section}
        chunks = chunk_markdown(page.markdown, max_tokens=max_tokens, overlap_tokens=overlap_tokens, metadata=meta) if page.markdown else []
        tokens = 0
        for chunk in chunks:
            heading = str(chunk.metadata.get("heading") or "")
            rows.append(
                {
                    "id": len(rows),
                    "url": page.url,
                    "title": page.title,
                    "section": page.section,
                    "heading": heading,
                    "text": chunk.text,
                    "token_count": chunk.token_count,
                }
            )
            tokens += chunk.token_count
        page_rows.append(
            {
                "url": page.url,
                "title": page.title,
                "section": page.section,
                "description": page.description,
                "tokens": tokens,
            }
        )
    lines = [json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows]
    text = ("\n".join(lines) + "\n") if lines else ""
    return text, page_rows, len(rows)


def clip_pack_text(data: dict, limit: int = MCP_TEXT_LIMIT) -> dict:
    """Shorten the two large fields for an MCP tool result. REST and the CLI keep the full text."""
    copied = dict(data)
    warnings = list(copied.get("warnings") or [])
    for key in ("llms_full_txt", "chunks_jsonl"):
        text = copied.get(key) or ""
        if len(text) <= limit:
            continue
        flag = "llms_full" if key == "llms_full_txt" else "chunks_jsonl"
        copied[f"{flag}_chars"] = len(text)
        copied[f"{flag}_truncated"] = True
        copied[key] = text[:limit]
        warnings.append(
            f"{key} is truncated to {limit} characters in this tool result. "
            "POST /v1/knowledge or `dungscraper knowledge --out` returns the full text."
        )
    copied["warnings"] = warnings
    return copied


def _seed_failure(request: KnowledgeRequest, errors: list[dict]) -> DungScraperError | None:
    seed = dedupe_key(request.url)
    for err in errors:
        url = err.get("url") or ""
        if not url or dedupe_key(url) != seed:
            continue
        code = str(err.get("code") or "fetch_failed")
        message = str(err.get("message") or "Could not read the URL.")
        if code == "blocked_url":
            status = 403
        elif code in {"invalid_url", "dns_error"}:
            status = 400
        else:
            status = 502
        return DungScraperError(code, message, status=status)
    return None


async def build_knowledge_pack(
    request: KnowledgeRequest,
    *,
    settings: Settings,
    client,
    cache=None,
    browser=None,
    limiter=None,
) -> KnowledgeData:
    """Crawl request.url and return llms.txt, llms-full.txt and chunks.jsonl."""
    assert_public_url(request.url, allow_private=settings.allow_private_networks)
    excludes = list(request.exclude_paths)
    if request.skip_boilerplate:
        for segment in sorted(SKIP_SEGMENTS):
            pattern = "/" + segment
            if pattern not in excludes:
                excludes.append(pattern)
    crawl_request = CrawlRequest(
        url=request.url,
        limit=request.limit,
        max_depth=request.max_depth,
        include_paths=list(request.include_paths),
        exclude_paths=excludes,
        strategy=request.strategy,
        keywords=list(request.keywords),
        same_domain=True,
        respect_robots=request.respect_robots,
        use_sitemap=request.use_sitemap,
        concurrency=request.concurrency,
        delay_ms=request.delay_ms,
        dedupe=True,
        scrape_options=ScrapeOptions(
            formats=["markdown", "metadata"],
            render=request.render,
            only_main_content=True,
            respect_robots=request.respect_robots,
        ),
    )
    try:
        result = await asyncio.wait_for(
            crawl_site(
                crawl_request,
                settings=settings,
                client=client,
                cache=cache,
                browser=browser,
                limiter=limiter,
            ),
            timeout=request.timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        raise DungScraperError(
            "timeout",
            f"Stopped after {request.timeout_seconds:g} s. Raise timeout_seconds or lower limit.",
            status=504,
        ) from exc

    failure = _seed_failure(request, result.get("errors") or [])
    sources = [source_from_scrape(page) for page in result.get("pages") or []]
    if failure is not None and not sources:
        raise failure
    if not sources:
        raise DungScraperError(
            "empty_pack",
            "No pages could be read from that URL.",
            status=422,
            details={"errors": result.get("errors") or []},
        )
    pack = assemble_pack(
        sources,
        seed_url=request.url,
        max_tokens=request.max_tokens,
        overlap_tokens=request.overlap_tokens,
        max_page_chars=request.max_page_chars,
        skip_boilerplate=request.skip_boilerplate,
    )
    if pack["page_count"] == 0:
        raise DungScraperError(
            "empty_pack",
            "Pages were fetched but none had enough text to index.",
            status=422,
            details={"skipped": pack["skipped"]},
        )
    warnings = list(pack["warnings"])
    for err in (result.get("errors") or [])[:20]:
        warnings.append(f"Failed {err.get('url')}: {err.get('message')}")
    if failure is not None:
        warnings.insert(0, failure.message)
    pack["warnings"] = warnings
    pack["stats"] = {
        "fetched": result.get("completed", 0),
        "failed": result.get("failed", 0),
        "skipped_robots": result.get("skipped_robots", 0),
        "skipped_duplicates": result.get("skipped_duplicates", 0),
        "skipped_content_type": result.get("skipped_content_type", 0),
        "strategy": result.get("strategy", request.strategy),
    }
    return KnowledgeData.model_validate(pack)
