from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from app.ai.provider import FakeProvider
from app.db import SessionLocal, engine
from app.entities import import_instruments_csv, resolve_company
from app.filings.pdf_extractor import fetch_and_extract_pdf_text, process_filing_report
from app.filings.provider import classify_filing_category
from app.models import Base, CompanyFact, ExchangeFiling, Instrument

# Minimal valid 1-page PDF containing "Q3 revenue up 22% YoY"
_MINI_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
    b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R"
    b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj\n"
    b"4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
    b"5 0 obj<</Length 49>>stream\n"
    b"BT /F1 12 Tf 72 720 Td (Q3 revenue up 22% YoY) Tj ET\nendstream\nendobj\n"
    b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000056 00000 n \n"
    b"0000000111 00000 n \n0000000232 00000 n \n0000000300 00000 n \n"
    b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n398\n%%EOF"
)


def test_csv_import_and_financial_results_and_pdf_extractor() -> None:
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    tag = str(int(now.timestamp() * 1000))

    # 1. CSV import + resolve_company
    csv_text = (
        "SYMBOL,NAME OF COMPANY,ISIN NUMBER,Sector,MCap Cr\n"
        f"MICRO{tag[-4:]},MicroCap Alpha Limited,INE000{tag[-6:]},Industrials,450\n"
    )
    with SessionLocal() as session:
        ins, _ = import_instruments_csv(session, csv_text)
        assert ins >= 1
        instruments = list(session.scalars(select(Instrument).where(Instrument.active)).all())
        matched = resolve_company("MicroCap Alpha Limited", instruments)
        assert matched is not None
        assert matched.mcap_tier == "micro"
        inst_id = matched.id

    # 2. classify_filing_category -> financial_results
    assert classify_filing_category("Q3 Unaudited Financial Results") == "financial_results"
    assert classify_filing_category("Q2 Earnings Investor Presentation") == "financial_results"

    # 3. fetch_and_extract_pdf_text with MockTransport
    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "ok.pdf" in u:
            return httpx.Response(
                200,
                content=_MINI_PDF,
                headers={"content-type": "application/pdf"},
            )
        if "big.pdf" in u:
            return httpx.Response(
                200,
                content=b"%PDF-1.4 " + b"x" * 200,
                headers={"content-type": "application/pdf"},
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        txt = fetch_and_extract_pdf_text("https://example.com/ok.pdf", client=client)
        assert txt is not None
        assert "Q3 revenue up 22% YoY" in txt
        assert fetch_and_extract_pdf_text("https://example.com/missing.pdf", client=client) is None
        assert (
            fetch_and_extract_pdf_text("https://example.com/big.pdf", max_bytes=50, client=client)
            is None
        )

        # 4. process_filing_report
        with SessionLocal() as session:
            filing = ExchangeFiling(
                exchange="NSE",
                external_id=f"pdf-{tag}",
                instrument_id=inst_id,
                symbol_raw=f"MICRO{tag[-4:]}",
                company_raw="MicroCap Alpha Limited",
                headline="Q3 Unaudited Financial Results",
                category="financial_results",
                attachment_url="https://example.com/ok.pdf",
                filed_at=now,
                fetched_at=now,
            )
            session.add(filing)
            session.flush()
            ok = process_filing_report(session, filing, FakeProvider(), client=client)
            assert ok is True
            session.commit()
            facts = list(
                session.scalars(
                    select(CompanyFact).where(CompanyFact.instrument_id == inst_id)
                ).all()
            )
            assert len(facts) >= 1
