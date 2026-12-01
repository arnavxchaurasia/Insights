import json
from collections.abc import Iterator
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.main import app
from app.models import Article, ArticleImpact, Source


def test_impact_summary_and_graph_endpoints() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    now = datetime(2026, 11, 28, 10, 0, 0, tzinfo=UTC).replace(tzinfo=None)

    with factory() as session:
        src = Source(id=1, name="Mint", url="https://mint.test/rss", category="news")
        session.add(src)
        session.flush()

        art = Article(
            id=1,
            source_id=1,
            url="https://mint.test/1",
            url_hash="h1",
            title="Govt approves highway capex",
            summary="",
            published_at=now,
            fetched_at=now,
        )
        art.impact = ArticleImpact(
            first_order_json=json.dumps(
                [{"sector": "Infrastructure", "direction": "up", "why": "Direct capex"}]
            ),
            second_order_json=json.dumps(
                [{"sector": "Cement", "direction": "up", "why": "Demand lift"}]
            ),
            horizon="1-4q",
            confidence=0.9,
            evidence="Rs 20,000 cr highway outlay",
            created_at=now,
        )
        session.add(art)
        session.commit()

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        sum_res = client.get("/api/impact-summary?from=2026-11-01&to=2026-11-30")
        assert sum_res.status_code == 200
        sectors = {s["sector"]: s for s in sum_res.json()["sectors"]}
        assert sectors["Infrastructure"]["up_count"] == 1
        assert sectors["Infrastructure"]["first_order_count"] == 1
        assert sectors["Cement"]["second_order_count"] == 1
        assert sectors["Infrastructure"]["source_urls"] == ["https://mint.test/1"]

        filtered = client.get("/api/impact-summary?sector=infra")
        assert filtered.status_code == 200
        assert [s["sector"] for s in filtered.json()["sectors"]] == ["Infrastructure"]

        graph_res = client.get("/api/impact-graph?from=2026-11-01&to=2026-11-30")
        assert graph_res.status_code == 200
        g = graph_res.json()
        assert len(g["nodes"]) == 3
        assert len(g["edges"]) == 2
        assert all(
            e["source_url"] == "https://mint.test/1" and e["confidence"] == 0.9 for e in g["edges"]
        )
    finally:
        app.dependency_overrides.clear()
