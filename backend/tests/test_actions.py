from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.actions import (
    compute_materiality,
    extract_corporate_action,
    extract_insider_activity,
    extract_value_cr,
    populate_actions_from_filings,
    populate_insider_from_filings,
    populate_order_capex_from_filings,
)
from app.db import Base, get_session, make_engine, run_migrations
from app.entities import sync_instruments
from app.filings import FakeFilingsProvider, FilingRecord, store_filings, sync_filings
from app.main import app
from app.models import CorporateAction, InsiderActivity, Instrument, OrderCapexEvent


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


def test_order_capex_materiality_and_api() -> None:
    assert extract_value_cr("Company wins Rs 1,250.50 cr order") == 1250.50
    assert extract_value_cr("Board approves ₹ 400 crore capex") == 400.0
    assert extract_value_cr("General order update") is None

    assert compute_materiality(500.0, 4000.0) == (12.5, True)
    assert compute_materiality(200.0, 4000.0) == (5.0, False)
    assert compute_materiality(200.0, None) == (None, False)

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC).replace(tzinfo=None)

    with factory() as session:
        session.add(
            Instrument(
                isin="INE119A01028",
                nse_symbol="BALRAMCHIN",
                bse_code="500038",
                company_name="Balrampur Chini Mills Limited",
                canonical_sector="Sugar & Ethanol",
                mcap_tier="small",
                mcap_cr=10000.0,
                aliases_json="[]",
                active=True,
                updated_at=now,
            )
        )
        session.commit()
        store_filings(
            session,
            [
                FilingRecord(
                    exchange="NSE",
                    external_id="OC-1",
                    symbol_raw="BALRAMCHIN",
                    headline="BALRAMCHIN commissions Rs 1,500 cr ethanol plant",
                    category="capex",
                    filed_at=now,
                ),
                FilingRecord(
                    exchange="NSE",
                    external_id="OC-2",
                    symbol_raw="BALRAMCHIN",
                    headline="BALRAMCHIN wins Rs 250 cr supply order",
                    category="order_win",
                    filed_at=now,
                ),
            ],
        )
        assert populate_order_capex_from_filings(session) == 2
        assert populate_order_capex_from_filings(session) == 0

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        all_res = client.get("/api/order-capex")
        assert all_res.status_code == 200
        assert len(all_res.json()) == 2

        mat_res = client.get("/api/order-capex?material_only=true&symbol=BALRAMCHIN")
        assert mat_res.status_code == 200
        assert len(mat_res.json()) == 1
        assert mat_res.json()[0]["materiality_pct"] == 15.0
        assert mat_res.json()[0]["material_order"] is True
    finally:
        app.dependency_overrides.clear()


def test_insider_activity_extraction_and_api() -> None:
    assert extract_insider_activity("Promoter acquires 2 lakh shares via open market") == (
        "promoter_buy"
    )
    assert extract_insider_activity("Promoter sells 1.5% stake") == "promoter_sell"
    assert extract_insider_activity("Disclosure of pledge creation by promoter") == "pledge_change"
    assert extract_insider_activity("SAST Regulation 29(2) disclosure") == "sast"
    assert extract_insider_activity("Bulk deal reported on NSE") == "bulk_deal"
    assert extract_insider_activity("Block deal worth Rs 300 cr") == "block_deal"
    assert extract_insider_activity("Quarterly board meeting notice") is None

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
                    external_id="IN-1",
                    symbol_raw="INFY",
                    headline="Bulk deal of Rs 450 cr executed on exchange",
                    category="other",
                    filed_at=now,
                )
            ],
        )
        assert populate_insider_from_filings(session) == 1
        assert populate_insider_from_filings(session) == 0

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        res = client.get("/api/insider-activity?activity_type=bulk_deal&symbol=INFY")
        assert res.status_code == 200
        assert len(res.json()) == 1
        assert res.json()[0]["value_cr"] == 450.0
    finally:
        app.dependency_overrides.clear()


def test_sync_filings_wires_all_three_extractors() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)

    with Session(engine) as session:
        sync_instruments(session)
        provider = FakeFilingsProvider(
            [
                FilingRecord(
                    exchange="NSE",
                    external_id="SYNC-1",
                    symbol_raw="BALRAMCHIN",
                    headline="Board recommends interim dividend of Rs 2.50 per share",
                    category="dividend",
                    filed_at=now,
                ),
                FilingRecord(
                    exchange="BSE",
                    external_id="SYNC-2",
                    symbol_raw="BEL",
                    headline="BEL wins Rs 1,200 cr defence order",
                    category="order_win",
                    filed_at=now,
                ),
                FilingRecord(
                    exchange="NSE",
                    external_id="SYNC-3",
                    symbol_raw="INFY",
                    headline="Bulk deal of Rs 300 cr executed on exchange",
                    category="other",
                    filed_at=now,
                ),
            ]
        )
        inserted = sync_filings(session, provider=provider)
        assert inserted == 3
        assert len(list(session.scalars(select(CorporateAction)))) == 1
        assert len(list(session.scalars(select(OrderCapexEvent)))) == 1
        assert len(list(session.scalars(select(InsiderActivity)))) == 1
