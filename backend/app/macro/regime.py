from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MarketTick

_MAP_PATH = Path(__file__).resolve().parent.parent.parent / "commodity_sector_map.json"


def load_commodity_sector_map() -> dict[str, dict[str, Any]]:
    """Load commodity_sector_map.json mapping FRED commodity symbols to canonical sectors."""
    return dict(json.loads(_MAP_PATH.read_text(encoding="utf-8")))


def evaluate_commodity_impacts(ticks: list[MarketTick]) -> list[dict[str, Any]]:
    """Evaluate input-cost margin headwinds/beneficiaries from latest commodity ticks."""
    cmap = load_commodity_sector_map()
    latest: dict[str, MarketTick] = {}
    for t in ticks:
        if t.symbol in cmap and (
            t.symbol not in latest or t.trade_date > latest[t.symbol].trade_date
        ):
            latest[t.symbol] = t

    notes: list[dict[str, Any]] = []
    for sym, tick in sorted(latest.items()):
        cfg = cmap[sym]
        chg = tick.change_pct or 0.0
        direction = "up" if chg > 0 else ("down" if chg < 0 else "flat")
        notes.append(
            {
                "symbol": sym,
                "name": cfg.get("name", tick.name),
                "close": tick.close,
                "change_pct": tick.change_pct,
                "direction": direction,
                "beneficiary_sectors": cfg.get("beneficiary_sectors", []),
                "margin_headwind_sectors": cfg.get("margin_headwind_sectors", []),
            }
        )
    return notes


def compute_macro_regime(session: Session) -> dict[str, Any]:
    """Compute deterministic macro regime flags and commodity margin notes from MarketTick."""
    ticks = list(session.scalars(select(MarketTick).order_by(MarketTick.trade_date.asc())).all())
    by_sym: dict[str, list[MarketTick]] = {}
    for t in ticks:
        by_sym.setdefault(t.symbol, []).append(t)

    latest_ticks: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    as_of: str | None = None

    for sym, series in sorted(by_sym.items()):
        last = series[-1]
        if as_of is None or last.trade_date.isoformat() > as_of:
            as_of = last.trade_date.isoformat()
        latest_ticks.append(
            {
                "symbol": last.symbol,
                "name": last.name,
                "asset_class": last.asset_class,
                "region": last.region,
                "trade_date": last.trade_date.isoformat(),
                "close": last.close,
                "change_pct": last.change_pct,
                "source_name": last.source_name,
            }
        )

        prev_5 = series[-6] if len(series) >= 6 else (series[0] if len(series) >= 2 else None)
        move_5d = (
            ((last.close - prev_5.close) / abs(prev_5.close)) * 100.0
            if prev_5 and prev_5.close != 0
            else (last.change_pct or 0.0)
        )

        if sym == "VIXCLS" and (last.close >= 20.0 or move_5d >= 20.0):
            flags.append(
                {
                    "flag": "VIX_ELEVATED",
                    "symbol": sym,
                    "value": last.close,
                    "detail": f"VIX at {last.close:.2f} (5d {move_5d:+.1f}%)",
                }
            )
        elif sym == "DCOILBRENTEU":
            if move_5d >= 5.0:
                flags.append(
                    {
                        "flag": "CRUDE_SURGE",
                        "symbol": sym,
                        "value": last.close,
                        "detail": f"Brent 5d {move_5d:+.1f}%",
                    }
                )
            elif move_5d <= -5.0:
                flags.append(
                    {
                        "flag": "CRUDE_DROP",
                        "symbol": sym,
                        "value": last.close,
                        "detail": f"Brent 5d {move_5d:+.1f}%",
                    }
                )
        elif sym == "DEXINUS" and move_5d >= 1.0:
            flags.append(
                {
                    "flag": "INR_WEAKENING",
                    "symbol": sym,
                    "value": last.close,
                    "detail": f"USD/INR 5d {move_5d:+.1f}%",
                }
            )
        elif sym == "DGS10" and last.close >= 4.5:
            flags.append(
                {
                    "flag": "US10Y_HIGH",
                    "symbol": sym,
                    "value": last.close,
                    "detail": f"US 10Y at {last.close:.2f}%",
                }
            )

    return {
        "as_of": as_of,
        "source": "FRED",
        "disclaimer": "Informational only — not investment advice.",
        "ticks": latest_ticks,
        "regime_flags": flags,
        "commodity_impacts": evaluate_commodity_impacts(ticks),
    }
