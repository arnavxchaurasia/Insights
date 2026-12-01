import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CorporateAction, ExchangeFiling

ACTION_TYPES = frozenset({"dividend", "buyback", "bonus", "split", "demerger", "rights"})

_AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*[\d,]+(?:\.\d+)?(?:\s*(?:cr|crore|crores))?", re.I)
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
