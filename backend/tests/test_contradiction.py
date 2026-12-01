from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.ai.contradiction import find_contradictions
from app.db import SessionLocal, engine
from app.main import app
from app.models import (
    Article,
    ArticleImpact,
    Base,
    CreditTradeSignal,
    DemandSignal,
    PolicySignal,
    Source,
)


def test_contradiction_checker_and_api() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    tag = str(int(now.timestamp() * 1000))
    with SessionLocal() as session:
        src = Source(
            name=f"TestSrc-{tag}", url=f"https://example.com/rss-{tag}", category="business"
        )
        session.add(src)
        session.flush()
        a1 = Article(
            url=f"https://example.com/c1-{tag}",
            url_hash=f"c1_hash_{tag}",
            title="Power demand surges",
            source_id=src.id,
            published_at=now,
            summary="Power demand up",
            fetched_at=now,
        )
        a2 = Article(
            url=f"https://example.com/c2-{tag}",
            url_hash=f"c2_hash_{tag}",
            title="Power demand slows",
            source_id=src.id,
            published_at=now,
            summary="Power demand down",
            fetched_at=now,
        )
        session.add_all([a1, a2])
        session.flush()

        session.add_all(
            [
                DemandSignal(
                    article_id=a1.id,
                    trigger_type="demand_surge",
                    theme="Power",
                    direction="up",
                    magnitude="strong",
                    horizon="1-4q",
                    evidence="Grid load up 12% YoY",
                    confidence=0.85,
                    created_at=now,
                ),
                DemandSignal(
                    article_id=a2.id,
                    trigger_type="demand_slowdown",
                    theme="Power",
                    direction="down",
                    magnitude="moderate",
                    horizon="1-2q",
                    evidence="Industrial power off-take slowed",
                    confidence=0.75,
                    created_at=now,
                ),
                ArticleImpact(
                    article_id=a1.id,
                    first_order_json=json.dumps(
                        [
                            {
                                "sector": "Power",
                                "direction": "positive",
                                "mechanism": "Higher utilization",
                            }
                        ]
                    ),
                    second_order_json="[]",
                    horizon="1-4q",
                    confidence=0.8,
                    evidence="Grid load",
                    created_at=now,
                ),
                ArticleImpact(
                    article_id=a2.id,
                    first_order_json=json.dumps(
                        [
                            {
                                "sector": "Power",
                                "direction": "negative",
                                "mechanism": "Tariff cap pressure",
                            }
                        ]
                    ),
                    second_order_json="[]",
                    horizon="1-2q",
                    confidence=0.7,
                    evidence="Tariff cap",
                    created_at=now,
                ),
                CreditTradeSignal(
                    article_id=a2.id,
                    signal_type="rating_downgrade",
                    agency_or_authority="CRISIL",
                    entity_or_sector="Power",
                    direction="tightening",
                    evidence="Discom receivables stretched",
                    confidence=0.8,
                    created_at=now,
                ),
                PolicySignal(
                    article_id=a1.id,
                    authority="CERC",
                    action_type="tariff",
                    sectors_json='["Power"]',
                    summary="Tariff ceiling imposed",
                    evidence="CERC order",
                    confidence=0.9,
                    created_at=now,
                ),
            ]
        )
        session.commit()

        found = find_contradictions(session, window_days=30, sector="Power")
        kinds = {c.kind for c in found}
        assert "demand_vs_demand" in kinds
        assert "impact_vs_impact" in kinds
        assert "demand_vs_credit" in kinds
        assert "policy_vs_demand" in kinds

    client = TestClient(app)
    res = client.get("/api/contradictions?days=30&sector=Power")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 4
