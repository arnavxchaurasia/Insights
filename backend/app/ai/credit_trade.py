import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, field_validator

from .provider import LLMProvider

log = logging.getLogger(__name__)

CREDIT_TRADE_SIGNAL_TYPES = frozenset(
    {"rating_upgrade", "rating_downgrade", "laf_liquidity", "anti_dumping", "export_duty"}
)
CreditTradeSignalType = Literal[
    "rating_upgrade", "rating_downgrade", "laf_liquidity", "anti_dumping", "export_duty"
]
Direction = Literal["up", "down", "mixed"]


class CreditTradeSignalResult(BaseModel):
    signal_type: CreditTradeSignalType
    agency_or_authority: str = ""
    entity_or_sector: str = ""
    direction: Direction = "mixed"
    evidence: str
    confidence: float

    @field_validator("signal_type", mode="before")
    @classmethod
    def validate_signal_type(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in CREDIT_TRADE_SIGNAL_TYPES:
            return s
        raise ValueError(f"signal_type must be one of {sorted(CREDIT_TRADE_SIGNAL_TYPES)}")

    @field_validator("agency_or_authority", "entity_or_sector", mode="before")
    @classmethod
    def clean_optional_str(cls, v: object) -> str:
        return str(v).strip() if v is not None else ""

    @field_validator("direction", mode="before")
    @classmethod
    def validate_direction(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in {"up", "down", "mixed"}:
            return s
        raise ValueError("direction must be up, down, or mixed")

    @field_validator("evidence", mode="before")
    @classmethod
    def require_evidence(cls, v: object) -> str:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("evidence cannot be empty")
        return s

    @field_validator("confidence", mode="before")
    @classmethod
    def validate_confidence(cls, v: object) -> float:
        if isinstance(v, (int, float, str)):
            val = float(v)
        else:
            raise ValueError("confidence must be a float")
        if not (0.0 <= val <= 1.0):
            raise ValueError("confidence must be between 0.0 and 1.0")
        return round(val, 2)


CREDIT_TRADE_SYSTEM_PROMPT = """You are an Indian credit, liquidity, and trade-tariff analyst.
Track CRISIL/ICRA/CARE rating actions, RBI LAF liquidity shifts, and DGTR anti-dumping / export-duty
actions. Informational only — never issue buy/sell recommendations (SEBI compliance).
Respond ONLY with raw JSON matching:
{
  "signal_type": "rating_upgrade|rating_downgrade|laf_liquidity|anti_dumping|export_duty",
  "agency_or_authority": "<CRISIL|ICRA|CARE|RBI|DGTR|Finance Ministry|Other>",
  "entity_or_sector": "<company or sector>",
  "direction": "up|down|mixed",
  "evidence": "<factual quote or data point>",
  "confidence": <float 0.0 to 1.0>
}"""


def parse_credit_trade_response(raw_text: str) -> CreditTradeSignalResult | None:
    if not raw_text or not raw_text.strip():
        return None
    text = raw_text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        text = match.group(1).strip()
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            return None
        return CreditTradeSignalResult.model_validate(data)
    except Exception as exc:
        log.warning("Failed to parse credit/trade signal output: %s", exc)
        return None


def extract_credit_trade_signal(
    provider: LLMProvider,
    title: str,
    summary: str = "",
) -> CreditTradeSignalResult | None:
    user_prompt = f"Headline: {title}"
    if summary and summary != title:
        user_prompt += f"\nSummary: {summary}"
    try:
        raw = provider.complete(system=CREDIT_TRADE_SYSTEM_PROMPT, user=user_prompt)
        return parse_credit_trade_response(raw)
    except Exception as exc:
        log.warning("Credit/trade extraction failed for '%s': %s", title[:80], exc)
        return None
