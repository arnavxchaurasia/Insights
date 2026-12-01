import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .models import CorporateAction, ExchangeFiling, OrderCapexEvent

ACTION_TYPES = frozenset({"dividend", "buyback", "bonus", "split", "demerger", "rights"})
MATERIALITY_THRESHOLD_PCT = 10.0

_AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*[\d,]+(?:\.\d+)?(?:\s*(?:cr|crore|crores))?", re.I)
_VALUE_CR_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:cr|crore|crores)\b", re.I)
_RATIO_RE = re.compile(r"\b\d+\s*:\s*\d+\b")


def extract_corporate_action(headline: str) -> tuple[str, str] | None:
    """Extract (action_type, amount_or_ratio) from an exchange filing headline."""
    if not headline:
        return None
    lower = headline.lower()

    action_type: str | None = None
    if "dividend" in lower:
        action_type = "dividend"
    elif "buyback" in lower or "buy-back" in lower or "buy back" in lower:
        action_type = "buyback"
    elif "bonus" in lower:
        action_type = "bonus"
    elif "stock split" in lower or "sub-division" in lower or "split" in lower:
        action_type = "split"
    elif "demerger" in lower or "de-merger" in lower:
        action_type = "demerger"
    elif "rights issue" in lower or "rights entitlement" in lower:
        action_type = "rights"

    if action_type is None:
        return None

    ratio_match = _RATIO_RE.search(headline)
    if ratio_match:
        return (action_type, ratio_match.group(0).replace(" ", ""))

    amt_match = _AMOUNT_RE.search(headline)
    if amt_match:
        return (action_type, " ".join(amt_match.group(0).split()))

    return (action_type, "")


def populate_actions_from_filings(session: Session, now: datetime | None = None) -> int:
    """Extract corporate actions from unlinked ExchangeFiling rows idempotently."""
    existing_filing_ids = set(
        session.scalars(
            select(CorporateAction.filing_id).where(CorporateAction.filing_id.is_not(None))
        )
    )
    filings = list(session.scalars(select(ExchangeFiling).order_by(ExchangeFiling.id)))
    ts = now or datetime.now(UTC).replace(tzinfo=None)
    inserted = 0

    for filing in filings:
        if filing.id in existing_filing_ids:
            continue
        extracted = extract_corporate_action(filing.headline)
        if extracted is None:
            continue
        action_type, amount_or_ratio = extracted
        session.add(
            CorporateAction(
                filing_id=filing.id,
                instrument_id=filing.instrument_id,
                action_type=action_type,
                amount_or_ratio=amount_or_ratio[:100],
                ex_date=None,
                record_date=None,
                headline=filing.headline[:1000],
                source_url=filing.attachment_url[:1000],
                created_at=ts,
            )
        )
        inserted += 1

    if inserted > 0:
        session.commit()
    return inserted


def extract_value_cr(headline: str) -> float | None:
    """Extract INR crore value from an order-win or capex headline."""
    if not headline:
        return None
    match = _VALUE_CR_RE.search(headline)
    if not match:
        return None
    raw_num = match.group(1).replace(",", "")
    try:
        return round(float(raw_num), 2)
    except ValueError:
        return None


def compute_materiality(value_cr: float | None, mcap_cr: float | None) -> tuple[float | None, bool]:
    """Compute order/capex materiality percentage vs market cap and flag >= 10%."""
    if value_cr is None or mcap_cr is None or mcap_cr <= 0:
        return (None, False)
    pct = round((value_cr / mcap_cr) * 100.0, 2)
    return (pct, pct >= MATERIALITY_THRESHOLD_PCT)


def populate_order_capex_from_filings(session: Session, now: datetime | None = None) -> int:
    """Extract order_win and capex events from ExchangeFiling rows idempotently."""
    existing_filing_ids = set(
        session.scalars(
            select(OrderCapexEvent.filing_id).where(OrderCapexEvent.filing_id.is_not(None))
        )
    )
    filings = list(
        session.scalars(
            select(ExchangeFiling)
            .options(joinedload(ExchangeFiling.instrument))
            .where(ExchangeFiling.category.in_(("order_win", "capex")))
            .order_by(ExchangeFiling.id)
        )
    )
    ts = now or datetime.now(UTC).replace(tzinfo=None)
    inserted = 0

    for filing in filings:
        if filing.id in existing_filing_ids:
            continue
        value_cr = extract_value_cr(filing.headline)
        mcap_cr = filing.instrument.mcap_cr if filing.instrument is not None else None
        materiality_pct, material_order = compute_materiality(value_cr, mcap_cr)
        session.add(
            OrderCapexEvent(
                filing_id=filing.id,
                instrument_id=filing.instrument_id,
                event_kind=filing.category,
                value_cr=value_cr,
                materiality_pct=materiality_pct,
                material_order=material_order,
                headline=filing.headline[:1000],
                source_url=filing.attachment_url[:1000],
                created_at=ts,
            )
        )
        inserted += 1

    if inserted > 0:
        session.commit()
    return inserted
