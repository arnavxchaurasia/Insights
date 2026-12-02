from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.db import SessionLocal, engine
from app.main import app
from app.models import Base, Finding


def test_user_watchlist_and_filtered_notifications() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add_all(
            [
                Finding(
                    theme="Defence",
                    sector="Defence",
                    direction="bullish",
                    title="Defence: Bullish",
                    summary="Orders up",
                    significance_score=0.95,
                    confidence=0.9,
                    contradiction_count=0,
                    contradictions_json="[]",
                    evidence_json="[]",
                    affected_tickers_json='["HAL"]',
                    status="active",
                    created_at=now,
                ),
                Finding(
                    theme="Textiles",
                    sector="Textiles",
                    direction="bearish",
                    title="Textiles: Bearish",
                    summary="Margins down",
                    significance_score=0.95,
                    confidence=0.9,
                    contradiction_count=0,
                    contradictions_json="[]",
                    evidence_json="[]",
                    affected_tickers_json="[]",
                    status="active",
                    created_at=now,
                ),
            ]
        )
        session.commit()

    client = TestClient(app)
    hdrs = {"X-User-Id": "analyst-1"}
    put_res = client.put(
        "/api/watchlist",
        json={"sectors": ["Defence"], "tickers": ["HAL"], "themes": ["Defence"]},
        headers=hdrs,
    )
    assert put_res.status_code == 200
    assert put_res.json()["sectors"] == ["Defence"]

    get_res = client.get("/api/watchlist", headers=hdrs)
    assert get_res.status_code == 200
    assert get_res.json()["tickers"] == ["HAL"]

    notif = client.get("/api/notifications?watchlist_only=true", headers=hdrs)
    assert notif.status_code == 200
    findings = notif.json()["findings"]
    assert len(findings) >= 1
    assert all(f["sector"] == "Defence" or f["theme"] == "Defence" for f in findings)
