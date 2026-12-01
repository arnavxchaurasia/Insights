from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Finding, FindingOutcome


def record_finding_outcome(
    session: Session,
    *,
    finding_id: int,
    horizon_days: int,
    ticker: str,
    return_pct: float,
    benchmark_return_pct: float,
) -> FindingOutcome:
    """Record a T+5/20/60 outcome snapshot for a Finding vs benchmark."""
    finding = session.get(Finding, finding_id)
    direction = (finding.direction if finding else "mixed").lower()
    alpha = round(return_pct - benchmark_return_pct, 4)
    if direction == "bullish":
        hit = alpha > 0
    elif direction == "bearish":
        hit = alpha < 0
    else:
        hit = abs(alpha) > 0

    row = FindingOutcome(
        finding_id=finding_id,
        horizon_days=horizon_days,
        ticker=ticker.upper(),
        return_pct=return_pct,
        benchmark_return_pct=benchmark_return_pct,
        alpha_pct=alpha,
        hit=hit,
        captured_at=datetime.now(UTC).replace(tzinfo=None),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def calibration_summary(session: Session) -> dict[str, Any]:
    """Aggregate FDE calibration metrics (hit rate and avg alpha) by horizon."""
    rows = list(session.scalars(select(FindingOutcome)).all())
    by_horizon: dict[int, list[FindingOutcome]] = {}
    for r in rows:
        by_horizon.setdefault(r.horizon_days, []).append(r)

    horizons: list[dict[str, Any]] = []
    for h in sorted(by_horizon):
        items = by_horizon[h]
        n = len(items)
        hits = sum(1 for x in items if x.hit)
        avg_alpha = round(sum(x.alpha_pct for x in items) / n, 3)
        horizons.append(
            {
                "horizon_days": h,
                "count": n,
                "hits": hits,
                "hit_rate": round(hits / n, 3),
                "avg_alpha_pct": avg_alpha,
            }
        )
    return {"total_outcomes": len(rows), "horizons": horizons}
