"""Sitemap discovery from robots.txt, /sitemap.xml, and nested indexes."""

from __future__ import annotations

import gzip
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx

from dungscraper.core.robots import sitemaps_in_robots
from dungscraper.core.urls import origin_of
from dungscraper.log import get_logger

log = get_logger("dungscraper.sitemap")


@dataclass(frozen=True)
class SitemapRecord:
    url: str
    lastmod: str | None = None


def _local(tag: str) -> str:
    return tag.split("}")[-1].lower()


def parse_sitemap_records(xml_text: str | bytes) -> tuple[list[SitemapRecord], list[SitemapRecord]]:
    """Return (page records, child sitemap records). ``lastmod`` is kept when present."""
    if isinstance(xml_text, bytes):
        xml_text = xml_text.decode("utf-8", errors="replace")
    xml_text = xml_text.lstrip("\ufeff").strip()
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return [], []
    tag = _local(root.tag)
    records: list[SitemapRecord] = []
    for element in root.iter():
        name = _local(element.tag)
        if name not in {"url", "sitemap"}:
            continue
        loc = None
        lastmod = None
        for child in list(element):
            child_name = _local(child.tag)
            if child_name == "loc" and child.text and loc is None:
                loc = child.text.strip()
            elif child_name == "lastmod" and child.text and lastmod is None:
                lastmod = child.text.strip()
        if loc:
            records.append(SitemapRecord(loc, lastmod or None))
    if tag == "sitemapindex":
        return [], records
    return records, []


def parse_sitemap(xml_text: str) -> tuple[list[str], list[str]]:
    """Return (page URLs, child sitemap URLs), in document order."""
    pages, children = parse_sitemap_records(xml_text)
    return [item.url for item in pages], [item.url for item in children]


def _partial_lastmod(text: str) -> datetime | None:
    """W3C allows YYYY and YYYY-MM. Those become UTC midnight on 1 January or the 1st."""
    if re.fullmatch(r"\d{4}", text):
        year = int(text)
        if 1900 <= year <= 9999:
            return datetime(year, 1, 1, tzinfo=timezone.utc)
        return None
    if re.fullmatch(r"\d{4}-\d{2}", text):
        year_text, month_text = text.split("-")
        year, month = int(year_text), int(month_text)
        if 1900 <= year <= 9999 and 1 <= month <= 12:
            return datetime(year, month, 1, tzinfo=timezone.utc)
    return None


def _lastmod_key(value: str) -> tuple:
    """Sort key: parsed instants newest-first, then unparsed text, stable for ties.

    Naive values are treated as UTC. YYYY and YYYY-MM are accepted. Anything else sorts after.
    """
    text = value.strip()
    partial = _partial_lastmod(text)
    if partial is not None:
        return (0, -partial.timestamp())
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return (1, value.strip())
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (0, -parsed.timestamp())


def order_sitemap_records(records: list[SitemapRecord]) -> list[SitemapRecord]:
    """Newest ``lastmod`` first. Undated URLs keep their relative order, after dated ones.

    Offsets are compared as instants, so ``+02:00`` and ``Z`` on the same clock time do not
    sort as plain text. A value that is not a date stays after the ones that parse.
    """
    dated = [item for item in records if item.lastmod]
    undated = [item for item in records if not item.lastmod]
    dated.sort(key=lambda item: _lastmod_key(item.lastmod or ""))
    return dated + undated


def sitemap_seeds(root_url: str, robots_text: str = "") -> list[str]:
    """Sitemap URLs from robots.txt, or ``/sitemap.xml`` when robots lists none."""
    origin = origin_of(root_url)
    seeds = sitemaps_in_robots(robots_text)
    if not seeds:
        seeds = [urljoin(origin + "/", "sitemap.xml")]
    return list(dict.fromkeys(seeds))


def _keep_newest(records: list[SitemapRecord], limit: int) -> list[SitemapRecord]:
    """Newest lastmod first, then undated, at most ``limit`` rows."""
    if len(records) <= limit:
        return order_sitemap_records(records)
    return order_sitemap_records(records)[:limit]


async def discover_sitemap_entries(
    client: httpx.AsyncClient,
    root_url: str,
    *,
    limit: int,
    robots_text: str = "",
    max_sitemaps: int = 20,
    accept=None,
) -> tuple[list[SitemapRecord], int, bool]:
    """Return (newest page records, sitemaps parsed, truncated).

    Each sitemap file that was downloaded and parsed counts. A failed fetch does not.
    ``accept`` drops URLs before they use a slot, so other hosts do not crowd out this site.
    Within the files read (at most ``max_sitemaps``), the newest ``limit`` accepted URLs are kept,
    including ones that appear late in a file. ``truncated`` means another sitemap file was not read.
    """
    queue = sitemap_seeds(root_url, robots_text)
    seen_sitemaps: set[str] = set()
    pages: list[SitemapRecord] = []
    seen_pages: set[str] = set()
    fetched = 0
    while queue and len(seen_sitemaps) < max_sitemaps:
        sitemap_url = queue.pop(0)
        if sitemap_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap_url)
        try:
            response = await client.get(sitemap_url, timeout=20)
        except Exception as exc:
            log.info("sitemap fetch failed", extra={"data": {"url": sitemap_url, "error": str(exc)}})
            continue
        if response.status_code >= 400:
            continue
        payload = response.content
        if sitemap_url.endswith(".gz") or payload[:2] == b"\x1f\x8b":
            try:
                payload = gzip.decompress(payload)
            except Exception:
                continue
        text = payload.decode("utf-8", errors="replace")
        found, children = parse_sitemap_records(text)
        fetched += 1
        for child in children:
            if child.url not in seen_sitemaps and child.url not in queue:
                queue.append(child.url)
        batch: list[SitemapRecord] = []
        for record in found:
            if record.url in seen_pages:
                continue
            if accept is not None and not accept(record.url):
                continue
            seen_pages.add(record.url)
            batch.append(record)
        if batch:
            pages = _keep_newest(pages + batch, limit)
    pending = [url for url in queue if url not in seen_sitemaps]
    truncated = bool(pending) and len(seen_sitemaps) >= max_sitemaps
    return pages, fetched, truncated


async def discover_sitemap_urls(
    client: httpx.AsyncClient,
    root_url: str,
    *,
    limit: int,
    robots_text: str = "",
    max_sitemaps: int = 20,
) -> list[str]:
    pages, _read, _truncated = await discover_sitemap_entries(
        client,
        root_url,
        limit=limit,
        robots_text=robots_text,
        max_sitemaps=max_sitemaps,
    )
    return [item.url for item in pages]
