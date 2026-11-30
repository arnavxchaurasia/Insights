import csv
import io
import json
import logging
from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ..config import Settings, settings

log = logging.getLogger(__name__)

ALLOWED_FLOW_SEGMENTS = frozenset(
    {"cash", "index_futures", "index_options", "stock_futures", "debt"}
)


class FlowRecord(BaseModel):
    trade_date: date
    investor_type: Literal["FII", "DII"]
    segment: str = "cash"
    gross_buy_cr: float = Field(ge=0.0)
    gross_sell_cr: float = Field(ge=0.0)
    net_cr: float | None = None
    source_name: str
    source_url: str = ""
    is_sample: bool = False

    @field_validator("investor_type", mode="before")
    @classmethod
    def normalize_investor_type(cls, v: object) -> str:
        if not isinstance(v, str):
            raise ValueError("investor_type must be a string")
        cleaned = v.strip().upper()
        if cleaned == "FPI":
            return "FII"
        if cleaned in {"FII", "DII"}:
            return cleaned
        raise ValueError("investor_type must be FII, FPI, or DII")

    @field_validator("segment", mode="before")
    @classmethod
    def validate_segment(cls, v: object) -> str:
        if not isinstance(v, str):
            raise ValueError("segment must be a string")
        cleaned = v.strip().lower()
        if cleaned not in ALLOWED_FLOW_SEGMENTS:
            raise ValueError(f"segment must be one of {sorted(ALLOWED_FLOW_SEGMENTS)}")
        return cleaned

    @field_validator("gross_buy_cr", "gross_sell_cr")
    @classmethod
    def round_gross(cls, v: float) -> float:
        return round(float(v), 2)

    @field_validator("source_name", mode="before")
    @classmethod
    def validate_source_name(cls, v: object) -> str:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("source_name cannot be empty")
        return s

    @field_validator("source_url", mode="before")
    @classmethod
    def clean_source_url(cls, v: object) -> str:
        return str(v).strip() if v is not None else ""

    @model_validator(mode="after")
    def validate_or_compute_net(self) -> FlowRecord:
        expected = round(self.gross_buy_cr - self.gross_sell_cr, 2)
        if self.net_cr is None:
            self.net_cr = expected
        else:
            rounded = round(float(self.net_cr), 2)
            if abs(rounded - expected) > 1.0:
                raise ValueError(f"net_cr ({rounded}) inconsistent with buy - sell ({expected})")
            self.net_cr = rounded
        return self


class FlowsProvider(ABC):
    """Abstract interface for institutional flow data providers."""

    @abstractmethod
    def fetch_flows(self) -> list[FlowRecord]:
        """Return validated FlowRecord entries."""
        pass


class FakeFlowsProvider(FlowsProvider):
    """Deterministic in-memory provider for offline unit tests."""

    def __init__(self, records: list[FlowRecord] | None = None) -> None:
        self.records = list(records) if records is not None else []

    def fetch_flows(self) -> list[FlowRecord]:
        return list(self.records)


class SeedFlowsProvider(FlowsProvider):
    """Reads curated or sample FII/DII flow records from a local JSON file."""

    def __init__(self, seed_path: Path) -> None:
        self.seed_path = seed_path

    def fetch_flows(self) -> list[FlowRecord]:
        if not self.seed_path.exists():
            log.warning("Flows seed file not found at %s; returning []", self.seed_path)
            return []

        try:
            payload = json.loads(self.seed_path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Failed to read flows seed file %s: %s", self.seed_path, exc)
            return []

        default_source_name = ""
        default_source_url = ""
        default_is_sample = False

        if isinstance(payload, dict):
            default_source_name = str(payload.get("source_name") or "").strip()
            default_source_url = str(payload.get("source_url") or "").strip()
            default_is_sample = bool(payload.get("is_sample", False))
            raw_records = payload.get("records", [])
        elif isinstance(payload, list):
            raw_records = payload
        else:
            log.warning("Unexpected JSON structure in flows seed file %s", self.seed_path)
            return []

        if not isinstance(raw_records, list):
            log.warning("Seed 'records' is not a list in %s", self.seed_path)
            return []

        valid: list[FlowRecord] = []
        for idx, item in enumerate(raw_records):
            if not isinstance(item, dict):
                log.warning("Skipping non-object flow seed item at index %d", idx)
                continue
            merged: dict[str, Any] = {
                "source_name": default_source_name,
                "source_url": default_source_url,
                "is_sample": default_is_sample,
                **item,
            }
            try:
                valid.append(FlowRecord.model_validate(merged))
            except ValidationError as exc:
                log.warning("Skipping invalid flow seed item at index %d: %s", idx, exc)
        return valid


class HttpJsonFlowsProvider(FlowsProvider):
    """Fetches FII/DII flow records from a configured permitted JSON API."""

    def __init__(
        self,
        api_url: str | None,
        api_key: str | None = None,
        timeout_seconds: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_url or not api_url.strip():
            raise ValueError(
                "Flows API URL is required for HttpJsonFlowsProvider (set MI_FLOWS_API_URL)"
            )
        self.api_url = api_url.strip()
        self.api_key = api_key.strip() if api_key and api_key.strip() else None
        self.timeout_seconds = timeout_seconds
        self._client = client

    def fetch_flows(self) -> list[FlowRecord]:
        headers: dict[str, str] = {"User-Agent": settings.user_agent}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        if self._client is not None:
            response = self._client.get(self.api_url, headers=headers)
        else:
            with httpx.Client(timeout=self.timeout_seconds, follow_redirects=True) as client:
                response = client.get(self.api_url, headers=headers)

        if response.status_code != 200:
            snippet = response.text[:200]
            raise RuntimeError(
                f"Flows API request failed with status {response.status_code}: {snippet}"
            )

        payload = response.json()
        default_source_name = ""
        default_source_url = self.api_url
        default_is_sample = False

        if isinstance(payload, dict):
            default_source_name = str(payload.get("source_name") or "").strip()
            default_source_url = str(payload.get("source_url") or self.api_url).strip()
            default_is_sample = bool(payload.get("is_sample", False))
            raw_records = payload.get("records", [])
        elif isinstance(payload, list):
            raw_records = payload
        else:
            raise RuntimeError("Malformed flows JSON payload: expected object or list")

        if not isinstance(raw_records, list):
            raise RuntimeError("Malformed flows JSON payload: 'records' must be a list")

        valid: list[FlowRecord] = []
        for idx, item in enumerate(raw_records):
            if not isinstance(item, dict):
                log.warning("Skipping non-object flow API item at index %d", idx)
                continue
            merged: dict[str, Any] = {
                **({"source_name": default_source_name} if default_source_name else {}),
                "source_url": default_source_url,
                "is_sample": default_is_sample,
                **item,
            }
            try:
                valid.append(FlowRecord.model_validate(merged))
            except ValidationError as exc:
                log.warning("Skipping invalid flow API item at index %d: %s", idx, exc)
        return valid


def parse_flows_csv(
    csv_text: str,
    source_name: str,
    source_url: str = "",
    segment: str = "cash",
    is_sample: bool = False,
) -> list[FlowRecord]:
    """Parse CSV text with trade_date, investor_type, gross_buy_cr, gross_sell_cr columns."""
    if not csv_text or not csv_text.strip():
        return []

    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    valid: list[FlowRecord] = []
    for line_num, row in enumerate(reader, start=2):
        raw_net = (row.get("net_cr") or "").strip()
        raw_segment = (row.get("segment") or "").strip() or segment
        candidate: dict[str, Any] = {
            "trade_date": (row.get("trade_date") or "").strip(),
            "investor_type": (row.get("investor_type") or "").strip(),
            "segment": raw_segment,
            "gross_buy_cr": (row.get("gross_buy_cr") or "").strip(),
            "gross_sell_cr": (row.get("gross_sell_cr") or "").strip(),
            "net_cr": raw_net if raw_net != "" else None,
            "source_name": source_name,
            "source_url": source_url,
            "is_sample": is_sample,
        }
        try:
            valid.append(FlowRecord.model_validate(candidate))
        except ValidationError as exc:
            log.warning("Skipping invalid CSV row at line %d: %s", line_num, exc)
    return valid


def get_flows_provider(settings_obj: Settings | None = None) -> FlowsProvider:
    """Factory returning the configured FlowsProvider."""
    cfg = settings_obj or settings
    provider_type = cfg.flows_provider.strip().lower()

    if provider_type in {"fake", "mock", "test"}:
        return FakeFlowsProvider()
    if provider_type == "seed":
        return SeedFlowsProvider(cfg.flows_seed_file)
    if provider_type in {"http_json", "http"}:
        return HttpJsonFlowsProvider(
            api_url=cfg.flows_api_url,
            api_key=cfg.flows_api_key,
            timeout_seconds=cfg.flows_timeout_seconds,
        )
    raise ValueError(f"Unknown flows provider configured: '{cfg.flows_provider}'")
