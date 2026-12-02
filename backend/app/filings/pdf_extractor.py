from __future__ import annotations

import io
import re
from datetime import UTC, datetime

import httpx
from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.ai import extract_demand_signal
from app.ai.provider import LLMProvider
from app.config import settings
from app.models import CompanyFact, DemandSignal, ExchangeFiling

_TARGET_CATEGORIES = {"financial_results", "order_win", "capex"}


def fetch_and_extract_pdf_text(
    url: str,
    *,
    max_bytes: int = 10_000_000,
    max_pages: int = 5,
    client: httpx.Client | None = None,
) -> str | None:
    """Download a public PDF safely and extract up to max_pages of text (max 8000 chars)."""
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return None
    headers = {"User-Agent": settings.user_agent}
    owns_client = client is None
    http = client or httpx.Client(timeout=15.0, follow_redirects=True)
    try:
        resp = http.get(u, headers=headers)
        if resp.status_code != 200:
            return None
        ctype = (resp.headers.get("content-type") or "").lower()
        if "pdf" not in ctype and not u.lower().endswith(".pdf"):
            return None
        content = resp.content
        if not content or len(content) > max_bytes:
            return None
        reader = PdfReader(io.BytesIO(content))
        pages_text: list[str] = []
        for page in reader.pages[:max_pages]:
            txt = page.extract_text() or ""
            if txt:
                pages_text.append(txt)
        collapsed = re.sub(r"\s+", " ", " ".join(pages_text)).strip()
        return collapsed[:8000] if collapsed else None
    except Exception:
        return None
    finally:
        if owns_client:
            http.close()


def process_filing_report(
    session: Session,
    filing: ExchangeFiling,
    provider: LLMProvider,
    *,
    client: httpx.Client | None = None,
) -> bool:
    """Extract PDF text for key filing categories and store DemandSignal + CompanyFact."""
    if filing.category not in _TARGET_CATEGORIES or not filing.attachment_url:
        return False
    text = fetch_and_extract_pdf_text(filing.attachment_url, client=client)
    if not text:
        return False
    combined = f"{filing.headline}\n\n{text[:4000]}"
    sig = extract_demand_signal(provider, filing.headline, combined)
    now = datetime.now(UTC).replace(tzinfo=None)
    if sig is not None:
        session.add(
            DemandSignal(
                article_id=None,
                created_at=now,
                **sig.model_dump(),
            )
        )
    if filing.instrument_id is not None:
        session.add(
            CompanyFact(
                instrument_id=filing.instrument_id,
                fact_type=filing.category,
                segment_or_unit=filing.symbol_raw or filing.company_raw,
                value_text=(sig.magnitude if sig else filing.headline)[:120],
                as_of_date=filing.filed_at.date(),
                source_url=filing.attachment_url,
                created_at=now,
            )
        )
    session.flush()
    return sig is not None or filing.instrument_id is not None
