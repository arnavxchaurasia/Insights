import html
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import feedparser
import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .models import Article, Subscription

VALID_SUBSCRIPTION_KINDS = frozenset(
    {"rss", "bse_filings", "nse_filings", "x_account", "market_tick"}
)
_TAGS = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")


def _clean_title(raw: str) -> str:
    return _WHITESPACE.sub(" ", html.unescape(_TAGS.sub(" ", raw or ""))).strip()


def compute_items_24h(session: Session, source_id: int, now: datetime) -> int:
    """Count articles fetched for ``source_id`` within the trailing 24 hours."""
    cutoff = now - timedelta(hours=24)
    count = session.scalar(
        select(func.count(Article.id)).where(
            Article.source_id == source_id,
            Article.fetched_at >= cutoff,
        )
    )
    return int(count or 0)


def update_subscription_telemetry(
    session: Session,
    subscription: Subscription,
    *,
    ok: bool,
    status: str,
    latency_ms: int | None,
    now: datetime,
    etag: str | None = None,
    last_modified: str | None = None,
    source_id: int | None = None,
) -> None:
    """Update fetch health telemetry on a ``Subscription`` row."""
    subscription.etag = etag
    subscription.last_modified = last_modified
    subscription.last_fetched_at = now
    subscription.last_status = status
    subscription.last_latency_ms = latency_ms
    if ok:
        subscription.consecutive_failures = 0
    else:
        subscription.consecutive_failures = (subscription.consecutive_failures or 0) + 1
    if source_id is not None:
        subscription.items_24h = compute_items_24h(session, source_id, now)


def _validate_rss(identifier: str, client: httpx.Client | None) -> dict[str, Any]:
    parts = urlsplit(identifier)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return {
            "ok": False,
            "status_code": None,
            "sample_titles": [],
            "error": "RSS identifier must be an http(s) URL",
        }

    owns_client = client is None
    active_client = client or httpx.Client(
        timeout=settings.http_timeout_seconds,
        follow_redirects=True,
        headers={"User-Agent": settings.user_agent},
    )
    try:
        response = active_client.get(identifier)
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "status_code": None,
            "sample_titles": [],
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if owns_client:
            active_client.close()

    if response.status_code == 403:
        return {
            "ok": False,
            "status_code": 403,
            "sample_titles": [],
            "error": "HTTP 403 Forbidden (bot-blocked)",
        }
    if response.status_code == 304:
        return {
            "ok": True,
            "status_code": 304,
            "sample_titles": [],
            "error": None,
        }
    if response.status_code != 200:
        return {
            "ok": False,
            "status_code": response.status_code,
            "sample_titles": [],
            "error": f"HTTP {response.status_code}",
        }

    parsed = feedparser.parse(response.content)
    if not parsed.entries:
        if getattr(parsed, "bozo", False):
            exc_msg = parsed.get("bozo_exception", "XML parse error")
            error = f"Invalid RSS/XML feed: {exc_msg}"
        else:
            error = "No entries found in feed"
        return {
            "ok": False,
            "status_code": 200,
            "sample_titles": [],
            "error": error,
        }

    sample_titles = [
        cleaned
        for entry in parsed.entries
        if (cleaned := _clean_title(str(entry.get("title", ""))))
    ][:3]
    return {
        "ok": True,
        "status_code": 200,
        "sample_titles": sample_titles,
        "error": None,
    }


def validate_subscription_candidate(
    kind: str,
    identifier: str,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Dry-run validate a candidate subscription source without persisting it."""
    clean_kind = kind.strip().lower()
    clean_identifier = identifier.strip()
    if not clean_identifier:
        return {
            "ok": False,
            "status_code": None,
            "sample_titles": [],
            "error": "Identifier cannot be empty",
        }
    if clean_kind not in VALID_SUBSCRIPTION_KINDS:
        return {
            "ok": False,
            "status_code": None,
            "sample_titles": [],
            "error": f"Unsupported subscription kind: {kind}",
        }
    if clean_kind in {"rss", "bse_filings", "nse_filings"}:
        return _validate_rss(clean_identifier, client)
    return {
        "ok": False,
        "status_code": None,
        "sample_titles": [],
        "error": f"Dry-run validation not yet implemented for kind '{clean_kind}'",
    }
