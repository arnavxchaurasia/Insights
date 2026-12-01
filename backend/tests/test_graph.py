from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_session, make_engine, run_migrations
from app.entities import sync_instruments
from app.filings import FilingRecord, store_filings
from app.graph import run_dependency_discovery, seed_supply_chain_graph
from app.main import app
from app.models import DependencyEdge, Theme


def test_supply_chain_graph_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "graph.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    tables = set(inspect(make_engine(db_url)).get_table_names())
    assert {"themes", "value_chain_roles", "dependency_edges", "company_facts"}.issubset(tables)


def test_seed_supply_chain_graph_idempotent() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        sync_instruments(session)
        themes_added, edges_added = seed_supply_chain_graph(session)
        assert themes_added == 5
        assert edges_added >= 5
        assert seed_supply_chain_graph(session) == (0, 0)

        slugs = {t.slug for t in session.scalars(select(Theme))}
        assert slugs == {
            "smart_meters",
            "industrial_ethanol",
            "power_transformers",
            "rail_kavach",
            "data_centers",
        }
        verified_edges = list(
            session.scalars(
                select(DependencyEdge).where(DependencyEdge.verification_status == "verified")
            )
        )
        assert len(verified_edges) == edges_added
        assert all(e.instrument_id is not None for e in verified_edges)


def test_run_dependency_discovery_inserts_pending_review_edges() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)

    with Session(engine) as session:
        sync_instruments(session)
        store_filings(
            session,
            [
                FilingRecord(
                    exchange="NSE",
                    external_id="DD-1",
                    symbol_raw="SIEMENS",
                    headline="SIEMENS wins smart meters order in Maharashtra",
                    category="order_win",
                    attachment_url="https://nse.test/dd1.pdf",
                    filed_at=now,
                )
            ],
        )
        job = run_dependency_discovery(session, theme_slug="smart_meters")
        assert job.status == "completed"

        pending = list(
            session.scalars(
                select(DependencyEdge).where(DependencyEdge.verification_status == "pending_review")
            )
        )
        assert len(pending) == 1
        assert pending[0].evidence_url == "https://nse.test/dd1.pdf"
        assert "smart meters" in pending[0].evidence_quote.lower()


def test_admin_graph_curation_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_token", "tok")
    headers = {"X-Admin-Token": "tok"}

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC).replace(tzinfo=None)

    with factory() as session:
        sync_instruments(session)
        store_filings(
            session,
            [
                FilingRecord(
                    exchange="NSE",
                    external_id="CUR-1",
                    symbol_raw="SIEMENS",
                    headline="SIEMENS wins smart meters order",
                    category="order_win",
                    filed_at=now,
                )
            ],
        )
        run_dependency_discovery(session, theme_slug="smart_meters")

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        res = client.get(
            "/api/admin/graph/edges?verification_status=pending_review", headers=headers
        )
        assert res.status_code == 200
        assert len(res.json()) == 1
        edge_id = res.json()[0]["id"]

        approved = client.patch(
            f"/api/admin/graph/edges/{edge_id}",
            headers=headers,
            json={"verification_status": "verified"},
        )
        assert approved.status_code == 200
        assert approved.json()["verification_status"] == "verified"

        assert (
            client.get(
                "/api/admin/graph/edges?verification_status=pending_review", headers=headers
            ).json()
            == []
        )
    finally:
        app.dependency_overrides.clear()
