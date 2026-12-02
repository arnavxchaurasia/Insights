# Workorder: Full Equity Master Import & Quarterly Results PDF Extractor (`WO-V2-PDF`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Extends:** `V2.1–V2.3` (Security Master + Exchange Filings) & `V8.4` (`CompanyFact`)
- **Cost:** **₹0** (uses official public PDFs + local `pypdf` + CSV equity-list import)
- **Do NOT touch `mx-agent/`.**

---

## 0. Rules & Verification

- **No bot-spoofing / no bypassing 403s:** Only download `attachment_url` PDFs with standard `settings.user_agent`. Degrade gracefully on HTTP non-200, timeouts, or non-PDF content-types.
- **Safety bounds:** Enforce max PDF download size (`<= 10 MB`) and max pages extracted (`<= 5` pages) so large annual reports never stall ingestion.
- **Offline tests:** Tests MUST NEVER hit the network; use `httpx.MockTransport` + tiny in-memory/fixture PDF bytes.
- **Verification before commit:**
  - `backend/`: `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head` (temp DB), `pytest -q`

---

## 1. Full Listed-Company Coverage (`backend/app/entities.py`)

1. Add `import_instruments_csv(session: Session, csv_text: str) -> tuple[int, int]` supporting official NSE/BSE equity-list CSV columns (`SYMBOL` / `NSE Symbol`, `NAME OF COMPANY`, `ISIN NUMBER`, optional `BSE Code`, `Sector`, `MCap Cr`).
2. Add CLI `python -m app.entities --csv <path>` so the operator can load **all** NSE/BSE listed companies (large, mid, small, and micro-cap) into `instruments` idempotently by `isin`.
3. Unit-test CSV import + resolution of newly imported micro-cap/small-cap firms.

## 2. Quarterly Results Category (`backend/app/filings/provider.py`)

1. Add `"financial_results"` to `classify_filing_category()` matching `"quarterly results"`, `"financial results"`, `"unaudited"`, `"audited"`, `"q1"`, `"q2"`, `"q3"`, `"q4"`, `"investor presentation"`, `"earnings"`.
2. Ensure `ExchangeFiling` rows with `"financial_results"` are persisted and queryable via `GET /api/filings?category=financial_results`.

## 3. PDF Report Extractor (`backend/app/filings/pdf_extractor.py`)

1. Add `pypdf>=5.0` to `backend/requirements.in` (and install/pin in `backend/requirements.txt`).
2. Implement `fetch_and_extract_pdf_text(url: str, *, max_bytes: int = 10_000_000, max_pages: int = 5, client: httpx.Client | None = None) -> str | None`:
   - Validates `http(s)` URL.
   - Fetches with `settings.user_agent` and timeout; returns `None` on non-200 or non-PDF (`application/pdf` / `.pdf`).
   - Extracts text from up to `max_pages` pages via `pypdf.PdfReader(io.BytesIO(content))`, collapsing whitespace and capping at `8000` chars.
3. Add `process_filing_report(session: Session, filing: ExchangeFiling, provider: LLMProvider, *, client: httpx.Client | None = None) -> bool`:
   - For `"financial_results"`, `"order_win"`, and `"capex"` filings that have an `attachment_url`, extracts PDF text and passes `headline + "\n\n" + extracted_text[:4000]` to `extract_demand_signal()` (and stores `DemandSignal` + `CompanyFact` when `filing.instrument_id` is linked).
4. Wire optional `extract_pdfs: bool = False` (or `MI_FILINGS_EXTRACT_PDFS: bool = False` in `config.py`) into `sync_filings()` so live runs can turn on automatic PDF reading via `.env` without slowing down offline tests.

## 4. Tests & Commit

- Add `backend/tests/test_filing_pdf.py` testing:
  - `import_instruments_csv()` loading new companies and `resolve_company()` matching them.
  - `classify_filing_category()` returning `"financial_results"` on Q2/Q3 result headlines.
  - `fetch_and_extract_pdf_text()` with `httpx.MockTransport` (200 PDF, 403/404, oversized file) + `process_filing_report()` with `FakeProvider`.
- Commit as: `feat(filings): add full equity CSV import, financial_results, and PDF extractor`.
