import json
import logging
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..taxonomy import normalize_sectors
from .provider import LLMProvider

log = logging.getLogger(__name__)

POLICY_ACTION_TYPES = frozenset(
    {"rate_decision", "liquidity", "risk_weight", "tariff", "regulation"}
)
PolicyActionType = Literal["rate_decision", "liquidity", "risk_weight", "tariff", "regulation"]


class PolicySignalResult(BaseModel):
    authority: str
    action_type: PolicyActionType
    sectors: list[str] = Field(default_factory=list)
    effective_date: date | None = None
    summary: str = ""
    evidence: str
    confidence: float

    @field_validator("authority", "evidence", mode="before")
    @classmethod
    def require_non_empty(cls, v: object) -> str:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("field cannot be empty")
        return s

    @field_validator("action_type", mode="before")
    @classmethod
    def validate_action_type(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in POLICY_ACTION_TYPES:
            return s
        raise ValueError(f"action_type must be one of {sorted(POLICY_ACTION_TYPES)}")

    @field_validator("sectors", mode="before")
    @classmethod
    def normalize_sector_list(cls, v: object) -> list[str]:
        if isinstance(v, list):
            raw = [str(item).strip() for item in v if str(item).strip()]
        elif isinstance(v, str) and v.strip():
            raw = [v.strip()]
        else:
            raw = []
        return normalize_sectors(raw)

    @field_validator("summary", mode="before")
    @classmethod
    def clean_summary(cls, v: object) -> str:
        return str(v).strip() if v is not None else ""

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


POLICY_SYSTEM_PROMPT = """You are an Indian financial regulatory analyst extracting structured
policy and circular actions from RBI, SEBI, Ministry, Fed, ECB, or BoJ announcements.
Informational only — never issue buy/sell recommendations (SEBI compliance).
Respond ONLY with raw JSON matching:
{
  "authority": "RBI|SEBI|Ministry|Fed|ECB|BoJ|Other",
  "action_type": "rate_decision|liquidity|risk_weight|tariff|regulation",
  "sectors": ["<canonical_sector>", ...],
  "effective_date": "YYYY-MM-DD" or null,
  "summary": "<concise summary>",
  "evidence": "<factual quote or data point>",
  "confidence": <float 0.0 to 1.0>
}"""


def parse_policy_response(raw_text: str) -> PolicySignalResult | None:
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
        return PolicySignalResult.model_validate(data)
    except Exception as exc:
        log.warning("Failed to parse policy signal output: %s", exc)
        return None


def extract_policy_signal(
    provider: LLMProvider,
    title: str,
    summary: str = "",
) -> PolicySignalResult | None:
    user_prompt = f"Headline: {title}"
    if summary and summary != title:
        user_prompt += f"\nSummary: {summary}"
    try:
        raw = provider.complete(system=POLICY_SYSTEM_PROMPT, user=user_prompt)
        return parse_policy_response(raw)
    except Exception as exc:
        log.warning("Policy signal extraction failed for '%s': %s", title[:80], exc)
        return None
