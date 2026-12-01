from pathlib import Path

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.db import Base, make_engine, run_migrations
from app.entities import sync_instruments
from app.graph import seed_supply_chain_graph
from app.models import DependencyEdge, Theme


def test_supply_chain_graph_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "graph.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    tables = set(inspect(make_engine(db_url)).get_table_names())
    assert {"themes", "value_chain_roles", "dependency_edges"}.issubset(tables)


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
