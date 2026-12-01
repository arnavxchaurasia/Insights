from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.calendar import load_seasonality, sync_economic_calendar
from app.db import Base, get_session, make_engine, run_migrations
from app.main import app


def test_economic_events_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "calendar.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "economic_events" in set(inspector.get_table_names())


def test_sync_economic_calendar_and_seasonality(tmp_path: Path) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        inserted, updated = sync_economic_calendar(session)
        assert inserted >= 5
        assert updated == 0
        assert sync_economic_calendar(session) == (0, 0)
        assert sync_economic_calendar(session, seed_path=tmp_path / "missing.json") == (0, 0)

    seasonality = load_seasonality()
    assert seasonality["disclaimer"] == "Historical tendency only — not a forecast"
    assert len(seasonality["months"]) == 12
    assert len(seasonality["rows"]) >= 4


def test_api_economic_events() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    with factory() as session:
        sync_economic_calendar(session)

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        res = client.get("/api/economic-events")
        assert res.status_code == 200
        data = res.json()
        assert len(data["events"]) >= 5
        assert data["seasonality"]["disclaimer"] == "Historical tendency only — not a forecast"

        mpc = client.get("/api/economic-events?country=IN&category=rbi_mpc")
        assert mpc.status_code == 200
        assert len(mpc.json()["events"]) >= 1
        assert mpc.json()["events"][0]["category"] == "rbi_mpc"
    finally:
        app.dependency_overrides.clear()
