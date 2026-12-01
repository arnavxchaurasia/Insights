import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, field_validator

from .provider import LLMProvider

log = logging.getLogger(__name__)

DEMAND_TRIGGER_TYPES = frozenset(
    {"govt_order", "pli_subsidy", "capex_cycle", "export_tailwind", "supply_shortage"}
)
DemandTriggerType = Literal[
    "govt_order", "pli_subsidy", "capex_cycle", "export_tailwind", "supply_shortage"
]
Direction = Literal["up", "down", "mixed"]
Horizon = Literal["immediate", "1-4q", "multi-year"]


class DemandSignalResult(BaseModel):
    trigger_type: DemandTriggerType
    theme: str
    direction: Direction = "up"
    magnitude: str = ""
    horizon: Horizon = "1-4q"
    evidence: str
    confidence: float

    @field_validator("trigger_type", mode="before")
    @classmethod
    def validate_trigger_type(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in DEMAND_TRIGGER_TYPES:
            return s
        raise ValueError(f"trigger_type must be one of {sorted(DEMAND_TRIGGER_TYPES)}")

    @field_validator("theme", "evidence", mode="before")
    @classmethod
    def require_non_empty(cls, v: object) -> str:
        s = str(v).strip() if v is not None else ""
        if not s:
            raise ValueError("field cannot be empty")
        return s

    @field_validator("magnitude", mode="before")
    @classmethod
    def clean_magnitude(cls, v: object) -> str:
        return str(v).strip() if v is not None else ""

    @field_validator("direction", mode="before")
    @classmethod
    def validate_direction(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in {"up", "down", "mixed"}:
            return s
        raise ValueError("direction must be up, down, or mixed")

    @field_validator("horizon", mode="before")
    @classmethod
    def validate_horizon(cls, v: object) -> str:
        s = str(v).strip().lower() if v is not None else ""
        if s in {"immediate", "1-4q", "multi-year"}:
            return s
        raise ValueError("horizon must be immediate, 1-4q, or multi-year")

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


DEMAND_RADAR_SYSTEM_PROMPT = """You are an Indian market analyst detecting demand and order-book
triggers. Informational only — never issue buy/sell recommendations (SEBI compliance).
Respond ONLY with raw JSON matching:
{
  "trigger_type": "govt_order|pli_subsidy|capex_cycle|export_tailwind|supply_shortage",
  "theme": "<concise theme name>",
  "direction": "up|down|mixed",
  "magnitude": "<optional INR/pct magnitude>",
  "horizon": "immediate|1-4q|multi-year",
  "evidence": "<factual quote or data point>",
  "confidence": <float 0.0 to 1.0>
}"""


def parse_demand_response(raw_text: str) -> DemandSignalResult | None:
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
        return DemandSignalResult.model_validate(data)
    except Exception as exc:
        log.warning("Failed to parse demand radar output: %s", exc)
        return None


def extract_demand_signal(
    provider: LLMProvider,
    title: str,
    summary: str = "",
) -> DemandSignalResult | None:
    user_prompt = f"Headline: {title}"
    if summary and summary != title:
        user_prompt += f"\nSummary: {summary}"
    try:
        raw = provider.complete(system=DEMAND_RADAR_SYSTEM_PROMPT, user=user_prompt)
        return parse_demand_response(raw)
    except Exception as exc:
        log.warning("Demand radar extraction failed for '%s': %s", title[:80], exc)
        return None
