from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.config import settings
from app.db import SessionLocal, engine
from app.main import app
from app.models import Base, Finding


def test_bell_config_and_findings_first_notifications(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_token", "test-admin")
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add(
            Finding(
                theme="GridStorage",
                sector="Power",
                direction="bullish",
                title="GridStorage: Bullish multi-signal synthesis",
                summary="Battery storage tenders surging",
                significance_score=0.82,
                confidence=0.85,
                contradiction_count=0,
                contradictions_json="[]",
                evidence_json="[]",
                affected_tickers_json="[]",
                status="active",
                created_at=now,
            )
        )
        session.commit()

    client = TestClient(app)
    hdrs = {"X-Admin-Token": "test-admin"}
    res = client.get("/api/admin/bell-config", headers=hdrs)
    assert res.status_code == 200
    assert "min_significance" in res.json()

    upd = client.post(
        "/api/admin/bell-config?min_significance=0.7&cooldown_seconds=120", headers=hdrs
    )
    assert upd.status_code == 200
    assert upd.json()["min_significance"] == 0.7
    assert upd.json()["cooldown_seconds"] == 120

    notif = client.get("/api/notifications")
    assert notif.status_code == 200
    body = notif.json()
    assert "findings" in body
    assert any(f["theme"] == "GridStorage" for f in body["findings"])
