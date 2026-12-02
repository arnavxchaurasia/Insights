import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .models import CorporateAction, ExchangeFiling, InsiderActivity, OrderCapexEvent

ACTION_TYPES = frozenset(
    {
        "dividend",
        "buyback",
        "bonus",
        "split",
        "demerger",
        "rights",
        "ipo",
        "fpo",
        "qip",
        "ofs",
        "preferential",
        "warrant",
    }
)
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
    elif any(kw in lower for kw in ("initial public offer", "drhp", "rhp", "ipo")):
        action_type = "ipo"
    elif any(kw in lower for kw in ("follow-on public offer", "further public offer", "fpo")):
        action_type = "fpo"
    elif any(kw in lower for kw in ("qualified institutional placement", "qip")):
        action_type = "qip"
    elif any(kw in lower for kw in ("offer for sale", "ofs")):
        action_type = "ofs"
    elif any(kw in lower for kw in ("preferential issue", "preferential allotment")):
        action_type = "preferential"
    elif any(kw in lower for kw in ("convertible warrant", "share warrant", "warrants")):
        action_type = "warrant"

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


def extract_insider_activity(headline: str) -> str | None:
    """Classify promoter/insider/SAST/bulk/block disclosures from a filing headline."""
    if not headline:
        return None
    lower = headline.lower()
    if "sast" in lower or "substantial acquisition" in lower:
        return "sast"
    if "pledge" in lower or "encumbrance" in lower:
        return "pledge_change"
    if "bulk deal" in lower:
        return "bulk_deal"
    if "block deal" in lower:
        return "block_deal"
    if "promoter" in lower and any(kw in lower for kw in ("buy", "bought", "acquir", "purchas")):
        return "promoter_buy"
    if "promoter" in lower and any(kw in lower for kw in ("sell", "sold", "dispos", "offload")):
        return "promoter_sell"
    return None


def populate_insider_from_filings(session: Session) -> int:
    """Extract insider/promoter/bulk-deal disclosures from ExchangeFiling rows idempotently."""
    existing_filing_ids = set(
        session.scalars(
            select(InsiderActivity.filing_id).where(InsiderActivity.filing_id.is_not(None))
        )
    )
    filings = list(session.scalars(select(ExchangeFiling).order_by(ExchangeFiling.id)))
    inserted = 0

    for filing in filings:
        if filing.id in existing_filing_ids:
            continue
        activity_type = extract_insider_activity(filing.headline)
        if activity_type is None:
            continue
        session.add(
            InsiderActivity(
                filing_id=filing.id,
                instrument_id=filing.instrument_id,
                activity_type=activity_type,
                party_name=filing.company_raw[:200],
                value_cr=extract_value_cr(filing.headline),
                disclosed_at=filing.filed_at,
                headline=filing.headline[:1000],
                source_url=filing.attachment_url[:1000],
            )
        )
        inserted += 1

    if inserted > 0:
        session.commit()
    return inserted
