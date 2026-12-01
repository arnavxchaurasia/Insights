from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.ai.synthesis import synthesize_findings
from app.db import SessionLocal, engine
from app.main import app
from app.models import Article, ArticleImpact, Base, DemandSignal, Source


def test_synthesis_engine_and_significance_gate() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    tag = str(int(now.timestamp() * 1000))
    with SessionLocal() as session:
        src = Source(
            name=f"SynthSrc-{tag}",
            url=f"https://example.com/synth-rss-{tag}",
            category="business",
        )
        session.add(src)
        session.flush()

        a1 = Article(
            url=f"https://example.com/s1-{tag}",
            url_hash=f"s1_hash_{tag}",
            title="Solar capacity addition accelerates",
            source_id=src.id,
            published_at=now,
            summary="Solar up",
            fetched_at=now,
        )
        a2 = Article(
            url=f"https://example.com/s2-{tag}",
            url_hash=f"s2_hash_{tag}",
            title="Solar module demand strong",
            source_id=src.id,
            published_at=now,
            summary="Solar demand up",
            fetched_at=now,
        )
        session.add_all([a1, a2])
        session.flush()

        # Strong corroborated theme (3 signals -> passes significance gate >= 0.55)
        session.add_all(
            [
                DemandSignal(
                    article_id=a1.id,
                    trigger_type="capex_expansion",
                    theme=f"Solar-{tag}",
                    direction="up",
                    magnitude="strong",
                    horizon="1-4q",
                    evidence="Solar module orders up 40%",
                    confidence=0.9,
                    created_at=now,
                ),
                DemandSignal(
                    article_id=a2.id,
                    trigger_type="demand_surge",
                    theme=f"Solar-{tag}",
                    direction="up",
                    magnitude="strong",
                    horizon="1-4q",
                    evidence="Utility-scale solar tenders at record",
                    confidence=0.85,
                    created_at=now,
                ),
                ArticleImpact(
                    article_id=a1.id,
                    first_order_json=json.dumps(
                        [
                            {
                                "sector": f"Solar-{tag}",
                                "direction": "positive",
                                "why": "Order book visibility",
                            }
                        ]
                    ),
                    second_order_json="[]",
                    horizon="1-4q",
                    confidence=0.85,
                    evidence="Solar tenders",
                    created_at=now,
                ),
                # Weak single low-confidence signal -> should be gated out
                DemandSignal(
                    article_id=None,
                    trigger_type="rumor",
                    theme=f"NicheNoise-{tag}",
                    direction="up",
                    magnitude="tiny",
                    horizon="1q",
                    evidence="Single uncorroborated mention",
                    confidence=0.2,
                    created_at=now,
                ),
            ]
        )
        session.commit()

        created = synthesize_findings(session, window_days=30, min_significance=0.55)
        themes = {f.theme for f in created}
        assert f"Solar-{tag}" in themes
        assert f"NicheNoise-{tag}" not in themes

    client = TestClient(app)
    res = client.get(f"/api/findings?sector=Solar-{tag}")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] >= 1
    assert body["items"][0]["theme"] == f"Solar-{tag}"
    assert body["items"][0]["direction"] == "bullish"
