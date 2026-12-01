from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.db import SessionLocal, engine
from app.main import app
from app.models import Base, Finding


def test_outcome_snapshotter_and_calibration_api() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as session:
        f = Finding(
            theme="Defence",
            sector="Defence",
            direction="bullish",
            title="Defence: Bullish",
            summary="Order book expansion",
            significance_score=0.85,
            confidence=0.85,
            contradiction_count=0,
            contradictions_json="[]",
            evidence_json="[]",
            affected_tickers_json='["HAL"]',
            status="active",
            created_at=now,
        )
        session.add(f)
        session.commit()
        fid = f.id

    client = TestClient(app)
    res = client.post(
        f"/api/admin/calibration/outcomes?finding_id={fid}&horizon_days=20"
        "&ticker=HAL&return_pct=8.5&benchmark_return_pct=2.0"
    )
    assert res.status_code == 200
    body = res.json()
    assert body["hit"] is True
    assert body["alpha_pct"] == 6.5

    cal = client.get("/api/admin/calibration")
    assert cal.status_code == 200
    cal_body = cal.json()
    assert cal_body["total_outcomes"] >= 1
    assert any(h["horizon_days"] == 20 for h in cal_body["horizons"])
