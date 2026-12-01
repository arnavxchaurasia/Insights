from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.ai.velocity import compute_narrative_velocity, detect_priced_in
from app.db import SessionLocal, engine
from app.main import app
from app.models import Base, DemandSignal, Finding


def test_narrative_velocity_and_priced_in_detector() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    tag = str(int(now.timestamp() * 1000))
    theme = f"Railways-{tag}"

    with SessionLocal() as session:
        for i in range(3):
            session.add(
                DemandSignal(
                    article_id=None,
                    trigger_type="capex_expansion",
                    theme=theme,
                    direction="up",
                    magnitude="strong",
                    horizon="1-4q",
                    evidence=f"Wagon order {i}",
                    confidence=0.85,
                    created_at=now,
                )
            )
        session.add(
            Finding(
                theme=theme,
                sector="Railways",
                direction="bullish",
                title=f"{theme}: Bullish",
                summary="Wagon orders",
                significance_score=0.99,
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

        vel = compute_narrative_velocity(session, theme=theme)
        assert vel["count_7d"] == 3
        assert vel["count_30d"] == 3
        assert vel["velocity_regime"] == "accelerating"

    assert detect_priced_in(2.0, 2.5) == "early_narrative"
    assert detect_priced_in(0.9, 18.0) == "likely_priced_in"
    assert detect_priced_in(1.0, None) == "unknown"

    client = TestClient(app)
    res = client.get("/api/findings/velocity")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 1
    assert any(item["theme"] == theme for item in body["items"])
