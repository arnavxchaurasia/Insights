from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import InstitutionalFlow
from .provider import FlowRecord, FlowsProvider, get_flows_provider


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def upsert_flows(
    session: Session,
    records: list[FlowRecord],
    now: datetime | None = None,
) -> tuple[int, int]:
    """Idempotently upsert FlowRecords by (trade_date, investor_type, segment)."""
    if not records:
        return (0, 0)

    deduped: dict[tuple[date, str, str], FlowRecord] = {}
    for rec in records:
        deduped[(rec.trade_date, rec.investor_type, rec.segment)] = rec

    dates = {key[0] for key in deduped}
    existing_rows = session.scalars(
        select(InstitutionalFlow).where(InstitutionalFlow.trade_date.in_(dates))
    )
    existing_map: dict[tuple[date, str, str], InstitutionalFlow] = {
        (row.trade_date, row.investor_type, row.segment): row for row in existing_rows
    }

    ts = now or _utcnow()
    inserted = 0
    updated = 0

    for key, rec in deduped.items():
        resolved_net = (
            rec.net_cr if rec.net_cr is not None else round(rec.gross_buy_cr - rec.gross_sell_cr, 2)
        )
        existing = existing_map.get(key)
        if existing is None:
            session.add(
                InstitutionalFlow(
                    trade_date=rec.trade_date,
                    investor_type=rec.investor_type,
                    segment=rec.segment,
                    gross_buy_cr=rec.gross_buy_cr,
                    gross_sell_cr=rec.gross_sell_cr,
                    net_cr=resolved_net,
                    source_name=rec.source_name,
                    source_url=rec.source_url,
                    is_sample=rec.is_sample,
                    fetched_at=ts,
                )
            )
            inserted += 1
        elif (
            existing.gross_buy_cr != rec.gross_buy_cr
            or existing.gross_sell_cr != rec.gross_sell_cr
            or existing.net_cr != resolved_net
            or existing.source_name != rec.source_name
            or existing.source_url != rec.source_url
            or existing.is_sample != rec.is_sample
        ):
            existing.gross_buy_cr = rec.gross_buy_cr
            existing.gross_sell_cr = rec.gross_sell_cr
            existing.net_cr = resolved_net
            existing.source_name = rec.source_name
            existing.source_url = rec.source_url
            existing.is_sample = rec.is_sample
            existing.fetched_at = ts
            updated += 1

    session.commit()
    return (inserted, updated)


def sync_flows(
    session: Session,
    provider: FlowsProvider | None = None,
) -> tuple[int, int]:
    """Fetch records from configured (or injected) FlowsProvider and upsert them."""
    prov = provider or get_flows_provider()
    records = prov.fetch_flows()
    return upsert_flows(session, records)
