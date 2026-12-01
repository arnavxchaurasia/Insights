from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.actions import extract_corporate_action, populate_actions_from_filings
from app.db import Base, get_session, make_engine, run_migrations
from app.entities import sync_instruments
from app.filings import FilingRecord, store_filings
from app.main import app


def test_corporate_actions_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "actions.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "corporate_actions" in set(inspector.get_table_names())


def test_extract_corporate_action() -> None:
    assert extract_corporate_action("Board recommends final dividend of Rs 12.50 per share") == (
        "dividend",
        "Rs 12.50",
    )
    assert extract_corporate_action("Approval of share buyback up to Rs 1,200 cr") == (
        "buyback",
        "Rs 1,200 cr",
    )
    assert extract_corporate_action("Board approves 1:1 bonus issue") == ("bonus", "1:1")
    assert extract_corporate_action("Stock split in ratio 10:2 approved") == ("split", "10:2")
    assert extract_corporate_action("Scheme of demerger of power business") == ("demerger", "")
    assert extract_corporate_action("Board approves rights issue of equity shares") == (
        "rights",
        "",
    )
    assert extract_corporate_action("Company wins Rs 500 cr highway contract") is None


def test_populate_actions_and_api_endpoint() -> None:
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
                    external_id="CA-1",
                    symbol_raw="BALRAMCHIN",
                    headline="Board declares interim dividend of Rs 3.50 per share",
                    category="dividend",
                    attachment_url="https://nse.test/ca1.pdf",
                    filed_at=now,
                ),
                FilingRecord(
                    exchange="BSE",
                    external_id="CA-2",
                    symbol_raw="INFY",
                    headline="Infosys announces Rs 9,300 cr share buyback",
                    category="other",
                    attachment_url="https://bse.test/ca2.pdf",
                    filed_at=now,
                ),
                FilingRecord(
                    exchange="BSE",
                    external_id="CA-3",
                    symbol_raw="BEL",
                    headline="BEL wins Rs 1,000 cr order",
                    category="order_win",
                    filed_at=now,
                ),
            ],
        )
        assert populate_actions_from_filings(session) == 2
        assert populate_actions_from_filings(session) == 0

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        res = client.get("/api/actions")
        assert res.status_code == 200
        assert len(res.json()) == 2

        div = client.get("/api/actions?action_type=dividend&symbol=BALRAMCHIN")
        assert div.status_code == 200
        assert len(div.json()) == 1
        assert div.json()[0]["amount_or_ratio"] == "Rs 3.50"
        assert div.json()[0]["instrument"]["nse_symbol"] == "BALRAMCHIN"
    finally:
        app.dependency_overrides.clear()
