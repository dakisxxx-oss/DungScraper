"""Errors returned to API clients and agents."""

from __future__ import annotations

import json


class DungScraperError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.headers = headers or {}
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}
        super().__init__(message)


class DungScraperAPIError(DungScraperError):
    """Raised by the Python SDK when the HTTP API returns an error."""

    def __init__(self, code: str, message: str, *, status: int = 400, payload: dict | None = None) -> None:
        super().__init__(code, message, status=status, details={"payload": payload or {}})
        self.payload = payload or {}


_NOT_RETRYABLE = {
    "robots_disallowed",
    "invalid_url",
    "invalid_request",
    "invalid_pattern",
    "invalid_schema",
    "invalid_transport",
    "blocked_url",
    "unsupported_content",
    "browser_unavailable",
    "job_not_found",
    "search_not_configured",
    "file_error",
    "watch_empty",
    "dns_error",
    "reddit_bad_name",
    "reddit_banned",
}


def _status_retryable(status: int) -> bool:
    """408, 425, 429, and 5xx can succeed on another try. A site's 403 cannot."""
    return status in {408, 425, 429} or status >= 500


def _server_retryable(exc: DungScraperError) -> bool | None:
    """The retryable flag or site status from an API error body, when the SDK stored one."""
    payload = exc.details.get("payload") if exc.details else None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    if isinstance(error.get("retryable"), bool):
        return error["retryable"]
    nested = error.get("details")
    if isinstance(nested, dict) and isinstance(nested.get("status_code"), int):
        return _status_retryable(nested["status_code"])
    return None


def is_retryable(exc: DungScraperError) -> bool:
    """True when repeating the same call can succeed. A site's 403 is not one of those."""
    if exc.code in _NOT_RETRYABLE:
        return False
    if exc.code.endswith("rate_limited"):
        return True
    reported = _server_retryable(exc)
    if reported is not None:
        return reported
    site_status = exc.details.get("status_code") if exc.details else None
    if isinstance(site_status, int):
        return _status_retryable(site_status)
    if exc.status == 429:
        return True
    if _status_retryable(exc.status):
        return True
    return exc.code in {"http_error", "fetch_failed", "search_failed", "reddit_api_error"} and exc.status >= 500


def error_hint(exc: DungScraperError) -> str | None:
    """One sentence an agent can act on. Empty when the message already says what to do."""
    if exc.code == "robots_disallowed":
        return "Call site_plan to see which paths robots.txt allows. Set respect_robots=false only for a site you may access."
    if exc.code == "browser_unavailable":
        return "HTTP fetching still works. Install a browser with: python -m playwright install chromium"
    if exc.code == "blocked_url":
        return "Private and internal addresses are blocked unless the server sets DUNGSCRAPER_ALLOW_PRIVATE_NETWORKS."
    if exc.code == "unsupported_content":
        return "HTML, PDF, and DOCX can be read. This response was something else."
    if exc.status == 429 or exc.code.endswith("rate_limited"):
        return "The site or a search provider asked us to slow down. Wait, then retry."
    if is_retryable(exc):
        return "This can be a temporary failure. Retry the same call once."
    return None


def tool_error_text(exc: DungScraperError) -> str:
    """``code: message`` plus a JSON object with status, retryable, and hint."""
    meta: dict = {"status": exc.status, "retryable": is_retryable(exc)}
    hint = error_hint(exc)
    if hint:
        meta["hint"] = hint
    if exc.details:
        meta["details"] = {key: value for key, value in exc.details.items() if key != "payload"}
    return f"{exc.code}: {exc.message} {json.dumps(meta, separators=(',', ':'), default=str, ensure_ascii=False)}"
