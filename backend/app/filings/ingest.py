from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..actions import (
    populate_actions_from_filings,
    populate_insider_from_filings,
    populate_order_capex_from_filings,
)
from ..entities import resolve_company
from ..models import ExchangeFiling, Instrument
from .provider import FilingRecord, FilingsProvider, get_filings_provider


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def store_filings(
    session: Session,
    records: list[FilingRecord],
    now: datetime | None = None,
) -> int:
    """Deduplicate by external_id, link to Security Master, and persist new filings."""
    if not records:
        return 0

    deduped: dict[str, FilingRecord] = {}
    for rec in records:
        deduped.setdefault(rec.external_id, rec)

    existing_ids = set(
        session.scalars(
            select(ExchangeFiling.external_id).where(ExchangeFiling.external_id.in_(deduped))
        )
    )
    new_records = [rec for ext_id, rec in deduped.items() if ext_id not in existing_ids]
    if not new_records:
        return 0

    instruments = list(session.scalars(select(Instrument).where(Instrument.active)))
    ts = now or _utcnow()

    for rec in new_records:
        inst = None
        if rec.symbol_raw:
            inst = resolve_company(rec.symbol_raw, instruments)
        if inst is None and rec.company_raw:
            inst = resolve_company(rec.company_raw, instruments)

        session.add(
            ExchangeFiling(
                exchange=rec.exchange,
                external_id=rec.external_id,
                instrument_id=inst.id if inst is not None else None,
                symbol_raw=rec.symbol_raw,
                company_raw=rec.company_raw,
                headline=rec.headline,
                category=rec.category,
                attachment_url=rec.attachment_url,
                filed_at=rec.filed_at,
                fetched_at=ts,
            )
        )

    session.commit()
    return len(new_records)


def sync_filings(
    session: Session,
    provider: FilingsProvider | None = None,
    *,
    extract_pdfs: bool | None = None,
) -> int:
    """Fetch filings from configured (or injected) FilingsProvider and store new rows."""
    from app.ai import get_llm_provider
    from app.config import settings
    from app.filings.pdf_extractor import process_filing_report

    prov = provider or get_filings_provider()
    records = prov.fetch_filings()
    inserted = store_filings(session, records)
    populate_actions_from_filings(session)
    populate_order_capex_from_filings(session)
    populate_insider_from_filings(session)
    do_pdfs = settings.filings_extract_pdfs if extract_pdfs is None else extract_pdfs
    if do_pdfs and inserted > 0:
        llm = get_llm_provider()
        recent = list(
            session.scalars(
                select(ExchangeFiling).order_by(ExchangeFiling.id.desc()).limit(inserted)
            ).all()
        )
        for f in recent:
            process_filing_report(session, f, llm)
        session.commit()
    return inserted
