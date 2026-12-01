from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ArticleImpact, DemandSignal, Finding


def compute_narrative_velocity(
    session: Session,
    *,
    theme: str,
    days_short: int = 7,
    days_long: int = 30,
) -> dict[str, Any]:
    """Compute 7d vs 30d mention velocity for a theme across L1 signals."""
    now = datetime.now(UTC).replace(tzinfo=None)
    cutoff_long = now - timedelta(days=max(1, days_long))
    cutoff_short = now - timedelta(days=max(1, days_short))
    theme_l = theme.strip().lower()

    count_7d = 0
    count_30d = 0

    for d in session.scalars(
        select(DemandSignal).where(DemandSignal.created_at >= cutoff_long)
    ).all():
        if theme_l in (d.theme or "").lower():
            count_30d += 1
            if d.created_at >= cutoff_short:
                count_7d += 1

    for imp in session.scalars(
        select(ArticleImpact).where(ArticleImpact.created_at >= cutoff_long)
    ).all():
        matched = any(theme_l in str(item.get("sector") or "").lower() for item in imp.first_order)
        if matched:
            count_30d += 1
            if imp.created_at >= cutoff_short:
                count_7d += 1

    rate_7d = count_7d / max(1, days_short)
    rate_30d = count_30d / max(1, days_long)
    velocity_ratio = round(rate_7d / rate_30d, 3) if rate_30d > 0 else 0.0

    if velocity_ratio >= 1.5:
        regime = "accelerating"
    elif velocity_ratio >= 0.75:
        regime = "steady"
    else:
        regime = "cooling"

    return {
        "theme": theme,
        "count_7d": count_7d,
        "count_30d": count_30d,
        "velocity_ratio": velocity_ratio,
        "velocity_regime": regime,
    }


def detect_priced_in(
    velocity_ratio: float,
    price_move_20d_pct: float | None,
) -> str:
    """Classify whether a narrative appears early, in-motion, or likely priced-in."""
    if price_move_20d_pct is None:
        return "unknown"
    move = abs(price_move_20d_pct)
    if move >= 12.0 and velocity_ratio < 1.2:
        return "likely_priced_in"
    if velocity_ratio >= 1.5 and move < 5.0:
        return "early_narrative"
    return "in_motion"


def list_finding_velocities(
    session: Session,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return active findings enriched with 7d/30d narrative velocity."""
    findings = list(
        session.scalars(
            select(Finding)
            .where(Finding.status == "active")
            .order_by(Finding.significance_score.desc(), Finding.id.desc())
            .limit(limit)
        ).all()
    )
    out: list[dict[str, Any]] = []
    for f in findings:
        vel = compute_narrative_velocity(session, theme=f.theme)
        out.append(
            {
                "finding_id": f.id,
                "theme": f.theme,
                "sector": f.sector,
                "direction": f.direction,
                "significance_score": f.significance_score,
                "affected_tickers": json.loads(f.affected_tickers_json or "[]"),
                **vel,
                "priced_in_status": detect_priced_in(vel["velocity_ratio"], None),
            }
        )
    return out
