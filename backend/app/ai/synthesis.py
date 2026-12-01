from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.ai.contradiction import find_contradictions
from app.models import (
    ArticleImpact,
    CreditTradeSignal,
    DemandSignal,
    DependencyEdge,
    Finding,
    PolicySignal,
)


def _norm_polarity(direction: str | None) -> str:
    d = (direction or "").strip().lower()
    if d in {"up", "positive", "bullish", "easing", "tailwind", "supportive"}:
        return "bullish"
    if d in {"down", "negative", "bearish", "tightening", "headwind", "restrictive"}:
        return "bearish"
    return "mixed"


def synthesize_findings(
    session: Session,
    *,
    window_days: int = 30,
    min_significance: float = 0.55,
) -> list[Finding]:
    """Synthesize L1 signals + L2 DependencyEdges + V9.2 contradictions into Finding rows.

    Applies the Significance Gate (`significance_score >= min_significance`) so only
    corroborated, material themes are persisted as active findings.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    cutoff = now - timedelta(days=max(1, window_days))

    demand_rows = list(
        session.scalars(select(DemandSignal).where(DemandSignal.created_at >= cutoff)).all()
    )
    impact_rows = list(
        session.scalars(select(ArticleImpact).where(ArticleImpact.created_at >= cutoff)).all()
    )
    policy_rows = list(
        session.scalars(select(PolicySignal).where(PolicySignal.created_at >= cutoff)).all()
    )
    credit_rows = list(
        session.scalars(
            select(CreditTradeSignal).where(CreditTradeSignal.created_at >= cutoff)
        ).all()
    )
    edge_rows = list(
        session.scalars(
            select(DependencyEdge)
            .options(joinedload(DependencyEdge.theme), joinedload(DependencyEdge.instrument))
            .where(DependencyEdge.verification_status == "verified")
        ).all()
    )
    contradictions = find_contradictions(session, window_days=window_days)

    # Group signals by normalized theme/sector key
    buckets: dict[str, dict[str, Any]] = {}

    def _bucket(key: str, sector_hint: str = "") -> dict[str, Any]:
        k = key.strip()
        if k not in buckets:
            buckets[k] = {
                "theme": k,
                "sector": sector_hint or k,
                "bullish": 0,
                "bearish": 0,
                "confidences": [],
                "evidence": [],
                "tickers": set(),
                "graph_edges": 0,
            }
        return buckets[k]

    for d in demand_rows:
        if not d.theme:
            continue
        b = _bucket(d.theme)
        pol = _norm_polarity(d.direction)
        if pol in ("bullish", "bearish"):
            b[pol] += 1
        b["confidences"].append(float(d.confidence))
        b["evidence"].append({"table": "demand_signals", "id": d.id, "text": d.evidence[:160]})

    for imp in impact_rows:
        for item in imp.first_order:
            sec = str(item.get("sector") or "").strip()
            if not sec:
                continue
            b = _bucket(sec, sector_hint=sec)
            pol = _norm_polarity(str(item.get("direction") or ""))
            if pol in ("bullish", "bearish"):
                b[pol] += 1
            b["confidences"].append(float(imp.confidence))
            b["evidence"].append(
                {
                    "table": "impacts",
                    "id": imp.id,
                    "text": str(item.get("why") or imp.evidence)[:160],
                }
            )

    for p in policy_rows:
        try:
            secs = [str(s).strip() for s in json.loads(p.sectors_json or "[]") if str(s).strip()]
        except Exception:
            secs = []
        for sec in secs:
            b = _bucket(sec, sector_hint=sec)
            b["confidences"].append(float(p.confidence))
            b["evidence"].append(
                {"table": "policy_signals", "id": p.id, "text": (p.summary or p.evidence)[:160]}
            )

    for cr in credit_rows:
        ent = (cr.entity_or_sector or "").strip()
        if not ent:
            continue
        b = _bucket(ent, sector_hint=ent)
        pol = _norm_polarity(cr.direction)
        if pol in ("bullish", "bearish"):
            b[pol] += 1
        b["confidences"].append(float(cr.confidence))
        b["evidence"].append(
            {"table": "credit_trade_signals", "id": cr.id, "text": cr.evidence[:160]}
        )

    for edge in edge_rows:
        theme_slug = (edge.theme.slug if edge.theme else "").replace("_", " ").lower()
        theme_name = (edge.theme.name if edge.theme else "").lower()
        for k, b in buckets.items():
            kl = k.lower()
            if (
                (theme_slug and (kl in theme_slug or theme_slug in kl))
                or (theme_name and (kl in theme_name or theme_name in kl))
                or kl in (edge.evidence_quote or "").lower()
            ):
                b["graph_edges"] += 1
                if edge.instrument is not None and edge.instrument.nse_symbol:
                    b["tickers"].add(edge.instrument.nse_symbol)

    created: list[Finding] = []
    for k, b in sorted(buckets.items()):
        n_ev = len(b["evidence"])
        if n_ev == 0:
            continue
        avg_conf = sum(b["confidences"]) / len(b["confidences"])
        # Significance score: corroboration (up to 0.5) + avg_conf * 0.35 + graph bonus (0.15)
        corrob = min(0.5, n_ev * 0.15)
        graph_bonus = 0.15 if b["graph_edges"] > 0 else 0.0
        sig_score = min(1.0, round(corrob + avg_conf * 0.35 + graph_bonus, 3))

        if sig_score < min_significance:
            continue

        rel_contras = [c for c in contradictions if k.lower() in c.topic.lower()]
        penalty = min(0.4, sum(c.confidence_penalty for c in rel_contras))
        adj_conf = max(0.05, round(avg_conf - penalty, 3))

        if b["bullish"] > b["bearish"]:
            direction = "bullish"
        elif b["bearish"] > b["bullish"]:
            direction = "bearish"
        else:
            direction = "mixed"

        existing = session.scalar(
            select(Finding.id).where(
                Finding.status == "active",
                Finding.theme == b["theme"],
                Finding.direction == direction,
                Finding.created_at >= cutoff,
            )
        )
        if existing is not None:
            continue

        finding = Finding(
            theme=b["theme"],
            sector=b["sector"],
            direction=direction,
            title=f"{b['theme']}: {direction.capitalize()} multi-signal synthesis ({n_ev} signals)",
            summary="; ".join(ev["text"] for ev in b["evidence"][:3]),
            significance_score=sig_score,
            confidence=adj_conf,
            contradiction_count=len(rel_contras),
            contradictions_json=json.dumps([c.to_dict() for c in rel_contras]),
            evidence_json=json.dumps(b["evidence"][:10]),
            affected_tickers_json=json.dumps(sorted(b["tickers"])),
            status="active",
            created_at=now,
        )
        session.add(finding)
        created.append(finding)

    session.commit()
    return created


def list_findings(
    session: Session,
    *,
    limit: int = 50,
    min_significance: float = 0.0,
    sector: str | None = None,
) -> list[Finding]:
    stmt = (
        select(Finding)
        .where(Finding.status == "active", Finding.significance_score >= min_significance)
        .order_by(Finding.significance_score.desc(), Finding.id.desc())
        .limit(limit)
    )
    if sector:
        stmt = stmt.where(Finding.sector == sector)
    return list(session.scalars(stmt).all())
