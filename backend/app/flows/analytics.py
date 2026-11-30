from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Protocol

from pydantic import BaseModel


class FlowRow(Protocol):
    trade_date: date
    investor_type: str
    segment: str
    gross_buy_cr: float
    gross_sell_cr: float
    net_cr: float
    source_name: str
    source_url: str
    is_sample: bool


class DailyFlowDay(BaseModel):
    trade_date: date
    fii_buy_cr: float | None = None
    fii_sell_cr: float | None = None
    fii_net_cr: float | None = None
    dii_buy_cr: float | None = None
    dii_sell_cr: float | None = None
    dii_net_cr: float | None = None
    combined_net_cr: float | None = None
    source_name: str = ""
    source_url: str = ""
    is_sample: bool = False


class FlowSummary(BaseModel):
    as_of: date | None = None
    latest_fii_net_cr: float | None = None
    latest_dii_net_cr: float | None = None
    latest_combined_net_cr: float | None = None
    rolling_5d_fii_cr: float | None = None
    rolling_5d_dii_cr: float | None = None
    rolling_20d_fii_cr: float | None = None
    rolling_20d_dii_cr: float | None = None
    fii_streak_days: int = 0
    dii_streak_days: int = 0
    regime_label: str = "Insufficient data"


class FlowsResponse(BaseModel):
    segment: str
    as_of: date | None = None
    is_sample: bool = False
    source_name: str | None = None
    source_url: str | None = None
    summary: FlowSummary
    items: list[DailyFlowDay]


def _compute_streak(days_asc: list[DailyFlowDay], attr: str) -> int:
    if not days_asc:
        return 0
    latest_val: float | None = getattr(days_asc[-1], attr)
    if latest_val is None or latest_val == 0:
        return 0

    positive = latest_val > 0
    count = 0
    for day in reversed(days_asc):
        val: float | None = getattr(day, attr)
        if val is None or val == 0:
            break
        if (val > 0) != positive:
            break
        count += 1
    return count if positive else -count


def _rolling_sum(days_desc: list[DailyFlowDay], attr: str, window: int) -> float | None:
    vals: list[float] = []
    for day in days_desc[:window]:
        val: float | None = getattr(day, attr)
        if val is not None:
            vals.append(val)
    if not vals:
        return None
    return round(sum(vals), 2)


def classify_flow_regime(fii_net: float | None, dii_net: float | None) -> str:
    """Strictly descriptive classification of latest FII vs DII flows."""
    if fii_net is None and dii_net is None:
        return "Insufficient data"
    if fii_net is None or dii_net is None:
        return "Balanced / mixed flows"
    if fii_net > 0 and dii_net > 0:
        return "Synchronized institutional inflows"
    if fii_net < 0 and dii_net < 0:
        return "Synchronized institutional outflows"
    if fii_net < 0 and dii_net > 0:
        if dii_net >= abs(fii_net):
            return "DII fully absorbing FII outflows"
        return "FII selling partially offset by DII buying"
    if fii_net > 0 and dii_net < 0:
        if fii_net >= abs(dii_net):
            return "FII inflows outpacing DII selling"
        return "DII selling outpacing FII inflows"
    return "Balanced / mixed flows"


def build_daily_flows(rows: Sequence[FlowRow]) -> list[DailyFlowDay]:
    """Group raw flow rows into daily buckets ordered ascending by trade_date."""
    grouped: dict[date, dict[str, FlowRow]] = defaultdict(dict)
    for row in rows:
        grouped[row.trade_date][row.investor_type.upper()] = row

    days: list[DailyFlowDay] = []
    for trade_day in sorted(grouped):
        pair = grouped[trade_day]
        fii = pair.get("FII")
        dii = pair.get("DII")

        fii_net = round(fii.net_cr, 2) if fii is not None else None
        dii_net = round(dii.net_cr, 2) if dii is not None else None
        if fii_net is not None or dii_net is not None:
            combined_net: float | None = round((fii_net or 0.0) + (dii_net or 0.0), 2)
        else:
            combined_net = None

        primary = fii or dii
        days.append(
            DailyFlowDay(
                trade_date=trade_day,
                fii_buy_cr=round(fii.gross_buy_cr, 2) if fii is not None else None,
                fii_sell_cr=round(fii.gross_sell_cr, 2) if fii is not None else None,
                fii_net_cr=fii_net,
                dii_buy_cr=round(dii.gross_buy_cr, 2) if dii is not None else None,
                dii_sell_cr=round(dii.gross_sell_cr, 2) if dii is not None else None,
                dii_net_cr=dii_net,
                combined_net_cr=combined_net,
                source_name=primary.source_name if primary is not None else "",
                source_url=primary.source_url if primary is not None else "",
                is_sample=bool((fii and fii.is_sample) or (dii and dii.is_sample)),
            )
        )
    return days


def summarize_flows(days_asc: list[DailyFlowDay]) -> FlowSummary:
    if not days_asc:
        return FlowSummary()

    days_desc = list(reversed(days_asc))
    latest = days_desc[0]
    return FlowSummary(
        as_of=latest.trade_date,
        latest_fii_net_cr=latest.fii_net_cr,
        latest_dii_net_cr=latest.dii_net_cr,
        latest_combined_net_cr=latest.combined_net_cr,
        rolling_5d_fii_cr=_rolling_sum(days_desc, "fii_net_cr", 5),
        rolling_5d_dii_cr=_rolling_sum(days_desc, "dii_net_cr", 5),
        rolling_20d_fii_cr=_rolling_sum(days_desc, "fii_net_cr", 20),
        rolling_20d_dii_cr=_rolling_sum(days_desc, "dii_net_cr", 20),
        fii_streak_days=_compute_streak(days_asc, "fii_net_cr"),
        dii_streak_days=_compute_streak(days_asc, "dii_net_cr"),
        regime_label=classify_flow_regime(latest.fii_net_cr, latest.dii_net_cr),
    )


def build_flows_response(rows: Sequence[FlowRow], segment: str = "cash") -> FlowsResponse:
    days_asc = build_daily_flows(rows)
    days_desc = list(reversed(days_asc))
    summary = summarize_flows(days_asc)
    return FlowsResponse(
        segment=segment,
        as_of=summary.as_of,
        is_sample=any(d.is_sample for d in days_desc),
        source_name=days_desc[0].source_name if days_desc else None,
        source_url=days_desc[0].source_url if days_desc else None,
        summary=summary,
        items=days_desc,
    )
