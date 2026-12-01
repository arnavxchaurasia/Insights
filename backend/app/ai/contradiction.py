from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArticleImpact, CreditTradeSignal, DemandSignal, PolicySignal

_BULLISH_DIRS = {"up", "positive", "bullish", "easing", "tailwind", "supportive"}
_BEARISH_DIRS = {"down", "negative", "bearish", "tightening", "headwind", "restrictive"}


@dataclass
class Contradiction:
    topic: str
    kind: str  # "demand_vs_demand" | "impact_vs_impact" | "demand_vs_credit" | "policy_vs_demand"
    bullish_summary: str
    bearish_summary: str
    severity: str  # "low" | "medium" | "high"
    confidence_penalty: float
    sources: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "kind": self.kind,
            "bullish_summary": self.bullish_summary,
            "bearish_summary": self.bearish_summary,
            "severity": self.severity,
            "confidence_penalty": round(self.confidence_penalty, 3),
            "sources": self.sources,
        }


def _norm_dir(direction: str | None) -> str | None:
    d = (direction or "").strip().lower()
    if d in _BULLISH_DIRS:
        return "bullish"
    if d in _BEARISH_DIRS:
        return "bearish"
    return None


def _severity_from_counts(bull_n: int, bear_n: int) -> tuple[str, float]:
    total = bull_n + bear_n
    if total >= 4 and min(bull_n, bear_n) >= 2:
        return "high", 0.25
    if total >= 2:
        return "medium", 0.15
    return "low", 0.08


def find_contradictions(
    session: Session,
    *,
    window_days: int = 30,
    sector: str | None = None,
) -> list[Contradiction]:
    """Detect opposing macro, demand, credit, and impact signals ("Devil's Advocate").

    Purely deterministic over normalized signal tables — zero LLM calls.
    """
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=max(1, window_days))
    contradictions: list[Contradiction] = []

    # 1. DemandSignal vs DemandSignal on the same theme
    demand_rows = list(
        session.scalars(select(DemandSignal).where(DemandSignal.created_at >= cutoff)).all()
    )
    demand_by_theme: dict[str, dict[str, list[DemandSignal]]] = {}
    for row in demand_rows:
        theme = (row.theme or "").strip()
        if not theme:
            continue
        if sector and sector.lower() not in theme.lower():
            continue
        polarity = _norm_dir(row.direction)
        if polarity is None:
            continue
        bucket = demand_by_theme.setdefault(theme, {"bullish": [], "bearish": []})
        bucket[polarity].append(row)

    for theme, bucket in sorted(demand_by_theme.items()):
        if bucket["bullish"] and bucket["bearish"]:
            sev, pen = _severity_from_counts(len(bucket["bullish"]), len(bucket["bearish"]))
            contradictions.append(
                Contradiction(
                    topic=theme,
                    kind="demand_vs_demand",
                    bullish_summary=bucket["bullish"][0].evidence[:200],
                    bearish_summary=bucket["bearish"][0].evidence[:200],
                    severity=sev,
                    confidence_penalty=pen,
                    sources=[
                        {"table": "demand_signals", "id": r.id, "direction": r.direction}
                        for r in (bucket["bullish"][:2] + bucket["bearish"][:2])
                    ],
                )
            )

    # 2. ArticleImpact vs ArticleImpact on the same sector
    impact_rows = list(
        session.scalars(select(ArticleImpact).where(ArticleImpact.created_at >= cutoff)).all()
    )
    impact_by_sector: dict[str, dict[str, list[tuple[int, str, str]]]] = {}
    for imp in impact_rows:
        for item in imp.first_order:
            sec = str(item.get("sector") or "").strip()
            if not sec:
                continue
            if sector and sec.lower() != sector.lower():
                continue
            raw_dir = str(item.get("direction") or "")
            polarity = _norm_dir(raw_dir)
            if polarity is None:
                continue
            mech = str(item.get("mechanism") or imp.evidence or "")
            sec_bucket = impact_by_sector.setdefault(sec, {"bullish": [], "bearish": []})
            sec_bucket[polarity].append((imp.id, raw_dir, mech))

    for sec, imp_bucket in sorted(impact_by_sector.items()):
        if imp_bucket["bullish"] and imp_bucket["bearish"]:
            sev, pen = _severity_from_counts(len(imp_bucket["bullish"]), len(imp_bucket["bearish"]))
            contradictions.append(
                Contradiction(
                    topic=sec,
                    kind="impact_vs_impact",
                    bullish_summary=imp_bucket["bullish"][0][2][:200],
                    bearish_summary=imp_bucket["bearish"][0][2][:200],
                    severity=sev,
                    confidence_penalty=pen,
                    sources=[
                        {"table": "impacts", "id": r_id, "direction": r_dir}
                        for r_id, r_dir, _ in (
                            imp_bucket["bullish"][:2] + imp_bucket["bearish"][:2]
                        )
                    ],
                )
            )

    # 3. Bullish DemandSignal vs Bearish CreditTradeSignal on overlapping entity/sector/theme
    credit_rows = list(
        session.scalars(
            select(CreditTradeSignal).where(CreditTradeSignal.created_at >= cutoff)
        ).all()
    )
    for cr in credit_rows:
        if _norm_dir(cr.direction) != "bearish":
            continue
        ent = (cr.entity_or_sector or "").strip()
        if not ent:
            continue
        if sector and sector.lower() not in ent.lower():
            continue
        for theme, bucket in demand_by_theme.items():
            if bucket["bullish"] and (ent.lower() in theme.lower() or theme.lower() in ent.lower()):
                contradictions.append(
                    Contradiction(
                        topic=f"{theme} / {ent}",
                        kind="demand_vs_credit",
                        bullish_summary=bucket["bullish"][0].evidence[:200],
                        bearish_summary=cr.evidence[:200],
                        severity="medium",
                        confidence_penalty=0.15,
                        sources=[
                            {"table": "demand_signals", "id": bucket["bullish"][0].id},
                            {"table": "credit_trade_signals", "id": cr.id},
                        ],
                    )
                )

    # 4. PolicySignal headwinds vs Bullish DemandSignal
    policy_rows = list(
        session.scalars(select(PolicySignal).where(PolicySignal.created_at >= cutoff)).all()
    )
    for pol in policy_rows:
        if pol.action_type not in {"rate_hike", "tariff", "restriction", "tax_hike", "penalty"}:
            continue
        try:
            pol_sectors = [str(s).lower() for s in json.loads(pol.sectors_json or "[]")]
        except Exception:
            pol_sectors = []
        for theme, bucket in demand_by_theme.items():
            if not bucket["bullish"]:
                continue
            if any(ps in theme.lower() or theme.lower() in ps for ps in pol_sectors):
                contradictions.append(
                    Contradiction(
                        topic=theme,
                        kind="policy_vs_demand",
                        bullish_summary=bucket["bullish"][0].evidence[:200],
                        bearish_summary=(pol.summary or pol.evidence)[:200],
                        severity="medium",
                        confidence_penalty=0.15,
                        sources=[
                            {"table": "demand_signals", "id": bucket["bullish"][0].id},
                            {"table": "policy_signals", "id": pol.id},
                        ],
                    )
                )

    return contradictions
