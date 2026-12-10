"""Robots.txt and sitemap plan for one site. HTTP only, no browser."""

from __future__ import annotations

from urllib.parse import urljoin

import httpx

from dungscraper.config import Settings
from dungscraper.core.robots import RobotsGate, sitemaps_in_robots
from dungscraper.core.sitemap import discover_sitemap_entries, order_sitemap_records, sitemap_seeds
from dungscraper.core.urls import origin_of, same_site
from dungscraper.models import PlanCheck, PlanData, PlanPage, PlanRequest, PlanRobots
from dungscraper.security import assert_public_url


def _check_target(origin: str, value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    if text.startswith(("http://", "https://")):
        return text
    path = text if text.startswith("/") else f"/{text}"
    return urljoin(origin + "/", path.lstrip("/"))


async def plan_site(
    request: PlanRequest,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
) -> PlanData:
    """Read robots.txt and sitemaps. Does not fetch HTML and does not open a browser.

    Page URLs stay on the start host. ``lastmod`` is copied from the sitemap when
    the entry has one. Newest dates come first. A path in ``check_paths`` is
    tested against the same robots rules and is not fetched.
    """
    assert_public_url(request.url, allow_private=settings.allow_private_networks)
    respect = settings.respect_robots_default if request.respect_robots is None else request.respect_robots
    # Always parse the file so the plan can report the rules. ``respect`` only
    # decides whether ``allowed`` is enforced or reported as true.
    gate = RobotsGate(
        client,
        settings.robots_user_agent,
        respect=True,
        fail_open=settings.robots_fail_open,
    )
    raw = await gate.raw(request.url)
    origin = origin_of(request.url)
    known = gate.known(request.url)
    rules_allowed = await gate.allowed(request.url)
    delay = await gate.crawl_delay(request.url)
    declared = sitemaps_in_robots(raw)
    notes: list[str] = []
    if not known:
        notes.append("robots.txt could not be read. Allowed follows the server's robots_fail_open setting.")
    elif not declared:
        notes.append("No Sitemap line in robots.txt. Tried /sitemap.xml.")
    if not respect:
        notes.append("respect_robots is false, so allowed is reported true and the file is not enforced.")

    # Read past the page limit, then keep the newest same-host URLs. The cap stays
    # small so a huge sitemap cannot fill a 0.5 GB host. Other hosts do not count.
    window = min(2000, max(request.limit * 8, request.limit))
    entries, read, truncated = await discover_sitemap_entries(
        client,
        request.url,
        limit=window,
        robots_text=raw,
    )
    ordered = order_sitemap_records(entries)
    pages: list[PlanPage] = []
    left_out_other_host = False
    for record in ordered:
        if not same_site(record.url, request.url, allow_subdomains=False):
            left_out_other_host = True
            continue
        allowed = True if not respect else await gate.allowed(record.url)
        pages.append(PlanPage(url=record.url, lastmod=record.lastmod, allowed=allowed))
        if len(pages) >= request.limit:
            break
    if left_out_other_host:
        notes.append("Sitemap URLs on other hosts were left out.")

    checks: list[PlanCheck] = []
    seen_checks: set[str] = set()
    for value in request.check_paths[:20]:
        target = _check_target(origin, value)
        if target is None or target in seen_checks:
            continue
        seen_checks.add(target)
        assert_public_url(target, allow_private=settings.allow_private_networks)
        allowed = True if not respect else await gate.allowed(target)
        checks.append(PlanCheck(url=target, allowed=allowed))

    return PlanData(
        url=request.url,
        user_agent=settings.robots_user_agent,
        robots=PlanRobots(
            respect=respect,
            known=known,
            allowed=True if not respect else rules_allowed,
            crawl_delay_seconds=delay,
            sitemaps=sitemap_seeds(request.url, raw),
        ),
        pages=pages,
        checks=checks,
        truncated=truncated,
        sitemaps_read=read,
        notes=notes,
    )
