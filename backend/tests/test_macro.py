from __future__ import annotations

import httpx
from sqlalchemy import select

from app.db import SessionLocal, engine
from app.macro.provider import FakeMarketProvider, FredCsvMarketProvider, upsert_ticks
from app.models import Base, MarketTick


def test_fake_and_fred_market_providers() -> None:
    Base.metadata.create_all(bind=engine)

    # 1. FakeMarketProvider + idempotent upsert
    fake_recs = FakeMarketProvider().fetch_ticks()
    assert len(fake_recs) >= 4
    with SessionLocal() as session:
        n1 = upsert_ticks(session, fake_recs)
        n2 = upsert_ticks(session, fake_recs)
        assert n1 >= 0
        assert n2 == 0

    # 2. FredCsvMarketProvider with MockTransport (including '.' missing values)
    def handler(request: httpx.Request) -> httpx.Response:
        if "DGS10" in str(request.url):
            csv_body = "DATE,DGS10\n2026-11-28,4.20\n2026-11-29,.\n2026-11-30,4.41\n"
            return httpx.Response(200, text=csv_body)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fred_recs = FredCsvMarketProvider(client=client).fetch_ticks()
        assert len(fred_recs) == 1
        assert fred_recs[0].symbol == "DGS10"
        assert fred_recs[0].close == 4.41
        assert fred_recs[0].change_pct == 5.0

    with SessionLocal() as session:
        upsert_ticks(session, fred_recs)
        row = session.scalar(select(MarketTick).where(MarketTick.symbol == "DGS10"))
        assert row is not None


def test_commodity_sector_map_valid_in_taxonomy() -> None:
    import json
    from pathlib import Path

    from app.macro.regime import load_commodity_sector_map

    tax_path = Path(__file__).resolve().parent.parent / "taxonomy.json"
    valid_sectors = set(json.loads(tax_path.read_text(encoding="utf-8"))["sectors"])
    cmap = load_commodity_sector_map()
    assert len(cmap) >= 3
    for cfg in cmap.values():
        for sec in cfg["beneficiary_sectors"] + cfg["margin_headwind_sectors"]:
            assert sec in valid_sectors


def test_macro_api_and_regime_flags() -> None:
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient

    from app.macro.provider import MarketTickRecord
    from app.main import app

    Base.metadata.create_all(bind=engine)
    today = datetime.now(UTC).date()
    with SessionLocal() as session:
        upsert_ticks(
            session,
            [
                MarketTickRecord(
                    symbol="VIXCLS",
                    name="CBOE VIX",
                    asset_class="volatility",
                    region="US",
                    trade_date=today,
                    close=23.5,
                    change_pct=15.0,
                    source_name="FRED",
                )
            ],
        )

    client = TestClient(app)
    res = client.get("/api/macro")
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "FRED"
    assert any(f["flag"] == "VIX_ELEVATED" for f in body["regime_flags"])
