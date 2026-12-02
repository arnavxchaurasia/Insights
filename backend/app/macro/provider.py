from __future__ import annotations

import csv
import io
from abc import ABC, abstractmethod
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import MarketTick

FRED_SERIES: list[
    tuple[
        str,
        str,
        Literal["index", "volatility", "rate", "fx", "commodity"],
        Literal["IN", "US", "GLOBAL"],
    ]
] = [
    ("DGS10", "US 10Y Treasury Yield", "rate", "US"),
    ("DCOILBRENTEU", "Brent Crude Oil", "commodity", "GLOBAL"),
    ("DEXINUS", "USD / INR", "fx", "IN"),
    ("DTWEXBGS", "Broad Dollar Index", "fx", "US"),
    ("VIXCLS", "CBOE VIX", "volatility", "US"),
    ("GOLDAMGBD228NLBM", "Gold (London AM)", "commodity", "GLOBAL"),
    ("PCOPPUSDM", "Copper (Global)", "commodity", "GLOBAL"),
]


class MarketTickRecord(BaseModel):
    symbol: str
    name: str
    asset_class: Literal["index", "volatility", "rate", "fx", "commodity"]
    region: Literal["IN", "US", "GLOBAL"] = "GLOBAL"
    trade_date: date
    close: float
    change_pct: float | None = None
    source_name: str = "FRED"


class MarketDataProvider(ABC):
    @abstractmethod
    def fetch_ticks(self) -> list[MarketTickRecord]:
        """Fetch latest market/macro ticks."""


class FakeMarketProvider(MarketDataProvider):
    """Offline deterministic provider for tests and local dev."""

    def fetch_ticks(self) -> list[MarketTickRecord]:
        today = datetime.now(UTC).date()
        prev = today - timedelta(days=1)
        return [
            MarketTickRecord(
                symbol="VIXCLS",
                name="CBOE VIX",
                asset_class="volatility",
                region="US",
                trade_date=prev,
                close=15.0,
                change_pct=0.0,
                source_name="FakeMarket",
            ),
            MarketTickRecord(
                symbol="VIXCLS",
                name="CBOE VIX",
                asset_class="volatility",
                region="US",
                trade_date=today,
                close=16.5,
                change_pct=10.0,
                source_name="FakeMarket",
            ),
            MarketTickRecord(
                symbol="DCOILBRENTEU",
                name="Brent Crude Oil",
                asset_class="commodity",
                region="GLOBAL",
                trade_date=today,
                close=78.4,
                change_pct=1.2,
                source_name="FakeMarket",
            ),
            MarketTickRecord(
                symbol="DEXINUS",
                name="USD / INR",
                asset_class="fx",
                region="IN",
                trade_date=today,
                close=84.4,
                change_pct=0.15,
                source_name="FakeMarket",
            ),
            MarketTickRecord(
                symbol="DGS10",
                name="US 10Y Treasury Yield",
                asset_class="rate",
                region="US",
                trade_date=today,
                close=4.25,
                change_pct=-0.5,
                source_name="FakeMarket",
            ),
        ]


class FredCsvMarketProvider(MarketDataProvider):
    """Free zero-key provider reading official St. Louis Fed fredgraph.csv."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client

    def fetch_ticks(self) -> list[MarketTickRecord]:
        out: list[MarketTickRecord] = []
        owns = self._client is None
        http = self._client or httpx.Client(
            timeout=settings.market_timeout_seconds, follow_redirects=True
        )
        headers = {"User-Agent": settings.user_agent}
        try:
            for sym, name, asset_class, region in FRED_SERIES:
                url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sym}"
                try:
                    resp = http.get(url, headers=headers)
                    if resp.status_code != 200:
                        continue
                    valid: list[tuple[date, float]] = []
                    reader = csv.reader(io.StringIO(resp.text))
                    next(reader, None)  # header
                    for row in reader:
                        if len(row) < 2 or row[1].strip() in ("", "."):
                            continue
                        try:
                            d = date.fromisoformat(row[0].strip())
                            v = float(row[1].strip())
                            valid.append((d, v))
                        except ValueError:
                            continue
                    if not valid:
                        continue
                    last_d, last_v = valid[-1]
                    chg: float | None = None
                    if len(valid) >= 2 and valid[-2][1] != 0:
                        chg = round(((last_v - valid[-2][1]) / abs(valid[-2][1])) * 100.0, 3)
                    out.append(
                        MarketTickRecord(
                            symbol=sym,
                            name=name,
                            asset_class=asset_class,
                            region=region,
                            trade_date=last_d,
                            close=last_v,
                            change_pct=chg,
                            source_name="FRED",
                        )
                    )
                except Exception:
                    continue
        finally:
            if owns:
                http.close()
        return out


def upsert_ticks(session: Session, records: list[MarketTickRecord]) -> int:
    """Idempotently upsert MarketTick rows by (symbol, trade_date)."""
    now = datetime.now(UTC).replace(tzinfo=None)
    inserted = 0
    for rec in records:
        existing = session.scalar(
            select(MarketTick).where(
                MarketTick.symbol == rec.symbol, MarketTick.trade_date == rec.trade_date
            )
        )
        if existing is None:
            session.add(
                MarketTick(
                    symbol=rec.symbol,
                    name=rec.name,
                    asset_class=rec.asset_class,
                    region=rec.region,
                    trade_date=rec.trade_date,
                    close=rec.close,
                    change_pct=rec.change_pct,
                    source_name=rec.source_name,
                    fetched_at=now,
                )
            )
            inserted += 1
        else:
            existing.close = rec.close
            existing.change_pct = rec.change_pct
            existing.fetched_at = now
    session.commit()
    return inserted
