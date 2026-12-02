import calendar
import hashlib
import html
import logging
import re
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any, Literal

import feedparser
import httpx
from pydantic import BaseModel, ValidationError, field_validator

from ..config import Settings, settings

log = logging.getLogger(__name__)

FILING_CATEGORIES = frozenset(
    {
        "order_win",
        "capex",
        "dividend",
        "board_meeting",
        "regulatory",
        "acquisition",
        "other",
    }
)

_TAGS = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")


def _clean_text(raw: str) -> str:
    return _WHITESPACE.sub(" ", html.unescape(_TAGS.sub(" ", raw or ""))).strip()


def _to_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def classify_filing_category(headline: str, raw_category: str = "") -> str:
    """Deterministically classify an exchange filing into a canonical category."""
    blob = f"{headline} {raw_category}".lower()
    if any(
        kw in blob
        for kw in (
            "quarterly results",
            "financial results",
            "unaudited",
            "audited",
            "q1",
            "q2",
            "q3",
            "q4",
            "investor presentation",
            "earnings",
        )
    ):
        return "financial_results"
    if any(kw in blob for kw in ("order", "award", "contract")):
        return "order_win"
    if any(kw in blob for kw in ("capex", "capacity", "commissioning", "expansion")):
        return "capex"
    if "dividend" in blob:
        return "dividend"
    if "board meeting" in blob:
        return "board_meeting"
    if any(kw in blob for kw in ("amalgamation", "acquisition", "demerger")):
        return "acquisition"
    if "regulation 30" in blob:
        return "regulatory"
    return "other"


class FilingRecord(BaseModel):
    exchange: Literal["BSE", "NSE"]
    external_id: str
    symbol_raw: str = ""
    company_raw: str = ""
    headline: str
    category: str = "other"
    attachment_url: str = ""
    filed_at: datetime

    @field_validator("exchange", mode="before")
    @classmethod
    def normalize_exchange(cls, v: object) -> str:
        if not isinstance(v, str):
            raise ValueError("exchange must be a string")
        cleaned = v.strip().upper()
        if cleaned not in {"BSE", "NSE"}:
            raise ValueError("exchange must be BSE or NSE")
        return cleaned

    @field_validator("external_id", "headline", mode="before")
    @classmethod
    def require_non_empty(cls, v: object) -> str:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("field cannot be empty")
        return s

    @field_validator("symbol_raw", "company_raw", "attachment_url", mode="before")
    @classmethod
    def strip_optional_str(cls, v: object) -> str:
        return str(v).strip() if v is not None else ""

    @field_validator("category", mode="before")
    @classmethod
    def normalize_category(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else "other"
        return s if s in FILING_CATEGORIES else "other"

    @field_validator("filed_at", mode="after")
    @classmethod
    def ensure_naive_utc(cls, v: datetime) -> datetime:
        return _to_naive_utc(v)


class FilingsProvider(ABC):
    """Abstract interface for exchange filing providers."""

    @abstractmethod
    def fetch_filings(self) -> list[FilingRecord]:
        """Fetch validated exchange filing records."""
        pass


class FakeFilingsProvider(FilingsProvider):
    """In-memory provider for deterministic offline tests."""

    def __init__(self, records: list[FilingRecord] | None = None) -> None:
        self.records = list(records) if records is not None else []

    def fetch_filings(self) -> list[FilingRecord]:
        return list(self.records)


class BseRssFilingsProvider(FilingsProvider):
    """Fetches BSE corporate announcements/notices via official RSS without bot-spoofing."""

    def __init__(
        self,
        rss_url: str,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.rss_url = rss_url.strip()
        self.timeout = timeout
        self._client = client

    def fetch_filings(self) -> list[FilingRecord]:
        headers = {"User-Agent": settings.user_agent}
        try:
            if self._client is not None:
                response = self._client.get(self.rss_url, headers=headers)
            else:
                with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                    response = client.get(self.rss_url, headers=headers)
        except httpx.HTTPError as exc:
            log.warning("BSE RSS fetch failed (%s): %s", type(exc).__name__, exc)
            return []

        if response.status_code != 200:
            log.warning("BSE RSS fetch returned HTTP %d", response.status_code)
            return []

        parsed = feedparser.parse(response.content)
        if not parsed.entries:
            log.warning("BSE RSS returned no entries")
            return []

        now = datetime.now(UTC).replace(tzinfo=None)
        records: list[FilingRecord] = []
        for entry in parsed.entries:
            headline = _clean_text(str(entry.get("title", "")))
            if not headline:
                continue
            link = str(entry.get("link") or "").strip()
            raw_id = str(entry.get("id") or entry.get("guid") or link).strip()
            if not raw_id:
                raw_id = hashlib.sha256(headline.encode("utf-8")).hexdigest()[:32]
            raw_cat = str(entry.get("category") or "").strip()
            published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
            if published_parsed:
                filed_at = datetime.fromtimestamp(calendar.timegm(published_parsed), UTC).replace(
                    tzinfo=None
                )
            else:
                filed_at = now

            company_raw = _clean_text(str(entry.get("author") or ""))
            try:
                records.append(
                    FilingRecord(
                        exchange="BSE",
                        external_id=raw_id[:120],
                        symbol_raw="",
                        company_raw=company_raw[:250],
                        headline=headline[:1000],
                        category=classify_filing_category(headline, raw_cat),
                        attachment_url=link[:1000],
                        filed_at=filed_at,
                    )
                )
            except ValidationError as exc:
                log.warning("Skipping invalid BSE RSS entry: %s", exc)
        return records


class JsonFilingsProvider(FilingsProvider):
    """Fetches exchange filings from a configured permitted JSON endpoint."""

    def __init__(
        self,
        api_url: str | None,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_url or not api_url.strip():
            raise ValueError(
                "Filings JSON URL is required for JsonFilingsProvider (set MI_FILINGS_JSON_URL)"
            )
        self.api_url = api_url.strip()
        self.timeout = timeout
        self._client = client

    def fetch_filings(self) -> list[FilingRecord]:
        headers = {"User-Agent": settings.user_agent}
        if self._client is not None:
            response = self._client.get(self.api_url, headers=headers)
        else:
            with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                response = client.get(self.api_url, headers=headers)

        if response.status_code != 200:
            raise RuntimeError(f"Filings JSON API failed with HTTP {response.status_code}")

        payload: Any = response.json()
        raw_records = payload.get("records", []) if isinstance(payload, dict) else payload
        if not isinstance(raw_records, list):
            raise RuntimeError("Malformed filings JSON payload: expected list")

        records: list[FilingRecord] = []
        for idx, item in enumerate(raw_records):
            if not isinstance(item, dict):
                continue
            try:
                records.append(FilingRecord.model_validate(item))
            except ValidationError as exc:
                log.warning("Skipping invalid filing JSON item at %d: %s", idx, exc)
        return records


def get_filings_provider(settings_obj: Settings | None = None) -> FilingsProvider:
    """Factory returning the configured FilingsProvider."""
    cfg = settings_obj or settings
    provider_type = cfg.filings_provider.strip().lower()
    if provider_type in {"fake", "mock", "test"}:
        return FakeFilingsProvider()
    if provider_type == "bse_rss":
        return BseRssFilingsProvider(
            rss_url=cfg.filings_bse_rss_url,
            timeout=cfg.filings_timeout_seconds,
        )
    if provider_type == "json":
        return JsonFilingsProvider(
            api_url=cfg.filings_json_url,
            timeout=cfg.filings_timeout_seconds,
        )
    raise ValueError(f"Unknown filings provider configured: '{cfg.filings_provider}'")
