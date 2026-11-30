from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import BACKEND_DIR, Settings, settings
from app.db import Base, get_session, make_engine, run_migrations
from app.flows import (
    FakeFlowsProvider,
    FlowRecord,
    HttpJsonFlowsProvider,
    SeedFlowsProvider,
    build_flows_response,
    classify_flow_regime,
    get_flows_provider,
    parse_flows_csv,
    sync_flows,
    upsert_flows,
)
from app.flows import sync as flows_sync_cli
from app.main import app
from app.models import InstitutionalFlow


def test_flow_record_validation() -> None:
    rec = FlowRecord(
        trade_date=date(2026, 11, 20),
        investor_type="fpi",  # type: ignore[arg-type]
        gross_buy_cr=1200.125,
        gross_sell_cr=1000.0,
        source_name="NSE",
    )
    assert rec.investor_type == "FII"
    assert rec.net_cr == 200.12  # 1200.12 - 1000.0 after rounding

    with pytest.raises(ValidationError):
        FlowRecord(
            trade_date=date(2026, 11, 20),
            investor_type="FII",
            gross_buy_cr=1000.0,
            gross_sell_cr=500.0,
            net_cr=100.0,  # inconsistent beyond 1.0 tolerance
            source_name="NSE",
        )

    with pytest.raises(ValidationError):
        FlowRecord(
            trade_date=date(2026, 11, 20),
            investor_type="FII",
            gross_buy_cr=-10.0,
            gross_sell_cr=500.0,
            source_name="NSE",
        )

    with pytest.raises(ValidationError):
        FlowRecord(
            trade_date=date(2026, 11, 20),
            investor_type="RETAIL",  # type: ignore[arg-type]
            gross_buy_cr=100.0,
            gross_sell_cr=50.0,
            source_name="NSE",
        )

    with pytest.raises(ValidationError):
        FlowRecord(
            trade_date=date(2026, 11, 20),
            investor_type="DII",
            segment="crypto",
            gross_buy_cr=100.0,
            gross_sell_cr=50.0,
            source_name="NSE",
        )


def test_fake_and_seed_providers(tmp_path: Path) -> None:
    sample = FlowRecord(
        trade_date=date(2026, 11, 20),
        investor_type="DII",
        gross_buy_cr=500.0,
        gross_sell_cr=300.0,
        source_name="Test",
    )
    assert FakeFlowsProvider([sample]).fetch_flows() == [sample]
    assert FakeFlowsProvider().fetch_flows() == []

    # Missing seed file degrades safely to []
    assert SeedFlowsProvider(tmp_path / "missing.json").fetch_flows() == []

    # Valid JSON with one malformed row skips bad entry cleanly
    seed_file = tmp_path / "seed.json"
    seed_file.write_text(
        """{
          "source_name": "Sample Seed",
          "is_sample": true,
          "records": [
            {
              "trade_date": "2026-11-20",
              "investor_type": "FII",
              "gross_buy_cr": 100,
              "gross_sell_cr": 80
            },
            {
              "trade_date": "bad-date",
              "investor_type": "FII",
              "gross_buy_cr": 100,
              "gross_sell_cr": 80
            }
          ]
        }""",
        encoding="utf-8",
    )
    parsed = SeedFlowsProvider(seed_file).fetch_flows()
    assert len(parsed) == 1
    assert parsed[0].is_sample is True
    assert parsed[0].net_cr == 20.0

    # Real repo seed file parses all 20 sample records cleanly
    repo_seed = SeedFlowsProvider(BACKEND_DIR / "fii_dii_seed.json").fetch_flows()
    assert len(repo_seed) == 20
    assert all(r.is_sample is True for r in repo_seed)


def test_http_json_flows_provider_with_mock_transport() -> None:
    with pytest.raises(ValueError, match="MI_FLOWS_API_URL"):
        HttpJsonFlowsProvider(api_url=None)

    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization", ""))
        return httpx.Response(
            200,
            json={
                "source_name": "Licensed Flows Feed",
                "records": [
                    {
                        "trade_date": "2026-11-25",
                        "investor_type": "FPI",
                        "gross_buy_cr": 2000.0,
                        "gross_sell_cr": 2500.0,
                    },
                    {"trade_date": "invalid", "investor_type": "FII"},
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = HttpJsonFlowsProvider(
            api_url="https://flows.test/api/v1/daily",
            api_key="flow-secret",
            client=client,
        )
        rows = provider.fetch_flows()

    assert len(rows) == 1
    assert rows[0].investor_type == "FII"
    assert rows[0].net_cr == -500.0
    assert rows[0].source_name == "Licensed Flows Feed"
    assert seen_auth == ["Bearer flow-secret"]


def test_parse_flows_csv() -> None:
    csv_text = """trade_date,investor_type,gross_buy_cr,gross_sell_cr,net_cr,segment
2026-11-28,FII,1000.0,1250.0,-250.0,cash
2026-11-28,DII,1500.0,900.0,,
bad-date,DII,100.0,50.0,,cash
"""
    rows = parse_flows_csv(csv_text, source_name="Manual CSV Import")
    assert len(rows) == 2
    assert rows[0].net_cr == -250.0
    assert rows[1].net_cr == 600.0
    assert rows[1].segment == "cash"


def test_get_flows_provider_factory() -> None:
    assert isinstance(get_flows_provider(Settings(flows_provider="fake")), FakeFlowsProvider)
    assert isinstance(get_flows_provider(Settings(flows_provider="seed")), SeedFlowsProvider)
    assert isinstance(
        get_flows_provider(
            Settings(flows_provider="http_json", flows_api_url="https://flows.test/v1")
        ),
        HttpJsonFlowsProvider,
    )
    with pytest.raises(ValueError):
        get_flows_provider(Settings(flows_provider="unknown"))


def test_institutional_flows_migration_and_uniqueness(tmp_path: Path) -> None:
    db_file = tmp_path / "flows.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "institutional_flows" in set(inspector.get_table_names())

    mem_engine = create_engine("sqlite://")
    Base.metadata.create_all(mem_engine)

    now = datetime.now(UTC).replace(tzinfo=None)
    with Session(mem_engine) as session:
        session.add(
            InstitutionalFlow(
                trade_date=date(2026, 11, 20),
                investor_type="FII",
                segment="cash",
                gross_buy_cr=100.0,
                gross_sell_cr=80.0,
                net_cr=20.0,
                source_name="Seed",
                fetched_at=now,
            )
        )
        session.commit()
        session.add(
            InstitutionalFlow(
                trade_date=date(2026, 11, 20),
                investor_type="FII",
                segment="cash",
                gross_buy_cr=110.0,
                gross_sell_cr=90.0,
                net_cr=20.0,
                source_name="Seed",
                fetched_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_upsert_flows_is_idempotent_and_updates_changes() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    batch1 = [
        FlowRecord(
            trade_date=date(2026, 11, 25),
            investor_type="FII",
            gross_buy_cr=1000.0,
            gross_sell_cr=1200.0,
            source_name="Seed",
            is_sample=True,
        ),
        FlowRecord(
            trade_date=date(2026, 11, 25),
            investor_type="DII",
            gross_buy_cr=1400.0,
            gross_sell_cr=900.0,
            source_name="Seed",
            is_sample=True,
        ),
    ]

    with Session(engine) as session:
        assert upsert_flows(session, batch1) == (2, 0)
        assert upsert_flows(session, batch1) == (0, 0)

        updated_batch = [
            FlowRecord(
                trade_date=date(2026, 11, 25),
                investor_type="FII",
                gross_buy_cr=1100.0,
                gross_sell_cr=1200.0,
                source_name="NSE Official",
                is_sample=False,
            ),
            batch1[1],
        ]
        assert upsert_flows(session, updated_batch) == (0, 1)

        rows = list(
            session.scalars(select(InstitutionalFlow).order_by(InstitutionalFlow.investor_type))
        )
        assert len(rows) == 2
        fii = next(r for r in rows if r.investor_type == "FII")
        assert fii.net_cr == -100.0
        assert fii.source_name == "NSE Official"
        assert fii.is_sample is False


def test_sync_flows_with_provider() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    provider = FakeFlowsProvider(
        [
            FlowRecord(
                trade_date=date(2026, 11, 26),
                investor_type="FPI",  # type: ignore[arg-type]
                gross_buy_cr=800.0,
                gross_sell_cr=650.0,
                source_name="Fake",
            )
        ]
    )
    with Session(engine) as session:
        assert sync_flows(session, provider=provider) == (1, 0)
        assert sync_flows(session, provider=provider) == (0, 0)


def test_flows_sync_cli_csv_and_default_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db_file = tmp_path / "cli_flows.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(settings, "database_url", db_url)
    test_engine = make_engine(db_url)
    monkeypatch.setattr(
        flows_sync_cli,
        "SessionLocal",
        sessionmaker(test_engine, expire_on_commit=False),
    )

    csv_file = tmp_path / "flows.csv"
    csv_file.write_text(
        "trade_date,investor_type,gross_buy_cr,gross_sell_cr\n"
        "2026-11-29,FII,2000.0,2300.0\n"
        "2026-11-29,DII,2500.0,1900.0\n",
        encoding="utf-8",
    )

    rc = flows_sync_cli.main(
        ["--file", str(csv_file), "--source-name", "Exchange CSV", "--segment", "cash"]
    )
    assert rc == 0
    assert "inserted=2 updated=0" in capsys.readouterr().out

    # Default sync via SeedFlowsProvider seeds the 20 sample rows
    rc2 = flows_sync_cli.main([])
    assert rc2 == 0
    assert "inserted=20 updated=0" in capsys.readouterr().out


def test_analytics_empty_and_regime_labels() -> None:
    empty = build_flows_response([], segment="cash")
    assert empty.as_of is None
    assert empty.items == []
    assert empty.summary.rolling_5d_fii_cr is None
    assert empty.summary.rolling_20d_dii_cr is None
    assert empty.summary.fii_streak_days == 0
    assert empty.summary.dii_streak_days == 0
    assert empty.summary.regime_label == "Insufficient data"

    assert classify_flow_regime(None, None) == "Insufficient data"
    assert classify_flow_regime(100.0, 200.0) == "Synchronized institutional inflows"
    assert classify_flow_regime(-100.0, -200.0) == "Synchronized institutional outflows"
    assert classify_flow_regime(-300.0, 450.0) == "DII fully absorbing FII outflows"
    assert classify_flow_regime(-500.0, 200.0) == "FII selling partially offset by DII buying"
    assert classify_flow_regime(400.0, -150.0) == "FII inflows outpacing DII selling"
    assert classify_flow_regime(100.0, -350.0) == "DII selling outpacing FII inflows"
    assert classify_flow_regime(0.0, 100.0) == "Balanced / mixed flows"


def test_analytics_rolling_windows_and_streaks() -> None:
    start = date(2026, 11, 1)
    records: list[FlowRecord] = []
    # Build 22 days: first 18 days FII=+100, DII=+50; last 4 days FII=-200, DII=+300
    for idx in range(22):
        day = start + timedelta(days=idx)
        fii_net = 100.0 if idx < 18 else -200.0
        dii_net = 50.0 if idx < 19 else 300.0
        records.append(
            FlowRecord(
                trade_date=day,
                investor_type="FII",
                gross_buy_cr=max(fii_net, 0.0) + 500.0,
                gross_sell_cr=max(-fii_net, 0.0) + 500.0,
                source_name="Test",
            )
        )
        records.append(
            FlowRecord(
                trade_date=day,
                investor_type="DII",
                gross_buy_cr=dii_net + 500.0,
                gross_sell_cr=500.0,
                source_name="Test",
            )
        )

    resp = build_flows_response(records)  # type: ignore[arg-type]
    assert resp.as_of == start + timedelta(days=21)
    assert resp.items[0].trade_date == start + timedelta(days=21)  # newest-first
    assert resp.items[-1].trade_date == start
    assert resp.summary.fii_streak_days == -4
    assert resp.summary.dii_streak_days == 22
    # Last 5 days FII: 1 day of +100, 4 days of -200 -> -700
    assert resp.summary.rolling_5d_fii_cr == -700.0
    # Last 20 days FII: 16 days of +100, 4 days of -200 -> +800
    assert resp.summary.rolling_20d_fii_cr == 800.0
    # Last 5 days DII: 2 days of +50, 3 days of +300 -> +1000
    assert resp.summary.rolling_5d_dii_cr == 1000.0
    assert resp.summary.regime_label == "DII fully absorbing FII outflows"


def test_api_get_flows_empty_and_populated() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        empty_res = client.get("/api/flows")
        assert empty_res.status_code == 200
        empty_data = empty_res.json()
        assert empty_data["as_of"] is None
        assert empty_data["items"] == []
        assert empty_data["summary"]["regime_label"] == "Insufficient data"

        with factory() as session:
            upsert_flows(
                session,
                [
                    FlowRecord(
                        trade_date=date(2026, 11, 26),
                        investor_type="FII",
                        segment="cash",
                        gross_buy_cr=1000.0,
                        gross_sell_cr=1300.0,
                        source_name="Sample Seed",
                        is_sample=True,
                    ),
                    FlowRecord(
                        trade_date=date(2026, 11, 26),
                        investor_type="DII",
                        segment="cash",
                        gross_buy_cr=1400.0,
                        gross_sell_cr=1000.0,
                        source_name="Sample Seed",
                        is_sample=True,
                    ),
                    FlowRecord(
                        trade_date=date(2026, 11, 27),
                        investor_type="FII",
                        segment="cash",
                        gross_buy_cr=1500.0,
                        gross_sell_cr=1200.0,
                        source_name="Sample Seed",
                        is_sample=True,
                    ),
                    FlowRecord(
                        trade_date=date(2026, 11, 27),
                        investor_type="DII",
                        segment="cash",
                        gross_buy_cr=1100.0,
                        gross_sell_cr=900.0,
                        source_name="Sample Seed",
                        is_sample=True,
                    ),
                    FlowRecord(
                        trade_date=date(2026, 11, 27),
                        investor_type="FII",
                        segment="index_futures",
                        gross_buy_cr=500.0,
                        gross_sell_cr=400.0,
                        source_name="Futures Feed",
                        is_sample=False,
                    ),
                ],
            )

        res = client.get("/api/flows?days=1&segment=cash")
        assert res.status_code == 200
        data = res.json()
        assert data["segment"] == "cash"
        assert data["as_of"] == "2026-11-27"
        assert data["is_sample"] is True
        assert data["source_name"] == "Sample Seed"
        assert len(data["items"]) == 1
        assert data["items"][0]["fii_net_cr"] == 300.0
        assert data["items"][0]["dii_net_cr"] == 200.0
        assert data["items"][0]["combined_net_cr"] == 500.0
        assert data["summary"]["regime_label"] == "Synchronized institutional inflows"

        fut = client.get("/api/flows?segment=index_futures")
        assert fut.status_code == 200
        assert fut.json()["is_sample"] is False
        assert len(fut.json()["items"]) == 1
    finally:
        app.dependency_overrides.clear()
