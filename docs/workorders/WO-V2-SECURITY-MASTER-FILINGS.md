# Workorder: Security Master & Primary Exchange Filings (`WO-V2`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Maps to:** `WORKORDER.md` Vertical `V2` (`V2.1`, `V2.2`, `V2.3`)
- **Prerequisite:** `V0.2`, `V1.1–V1.4` (`[x]`), and `16747ab0783a` Alembic head
- **Rule:** Execute **one atomic task per commit** (`V2.1`, then `V2.2`, then `V2.3`). Do NOT touch `mx-agent/`.

---

## 0. System Preamble (Obey Strictly)

- **No bot-spoofing / no scraping 403 sites:** Only fetch official/permitted RSS/JSON exchange feeds with the standard `settings.user_agent`. Never spoof browser `User-Agent`s or bypass anti-bot walls.
- **No invented tickers or prices:** `resolve_company()` must only match records in the `instruments` table (`None` if no match). Never guess NSE/BSE symbols.
- **Python 3.14:** Type-hint every function (`mypy app` has `disallow_untyped_defs = true`, `no_implicit_optional = true`). Line length `<= 100` (Ruff `E,F,I,UP,B`). SQLAlchemy 2.0 (`select()`, `Mapped`, `mapped_column`). Naive UTC datetimes.
- **Tests:** 100% offline (`in-memory SQLite + StaticPool`, `FakeFilingsProvider`, `httpx.MockTransport`).
- **Verification before EACH commit:**
  - `backend/`: `.venv\Scripts\python -m ruff check .`, `.venv\Scripts\python -m ruff format --check .`, `.venv\Scripts\python -m mypy app`, `.venv\Scripts\python -m alembic upgrade head` (on temp SQLite DB), `.venv\Scripts\python -m pytest -q`
  - `frontend/` (only if touched): `npm run lint`, `npx next typegen`, `npx tsc --noEmit`

---

## Task V2.1 — Security Master (`instruments`) & Entity Resolver

### 1. Database Model (`backend/app/models.py`)
Add `Instrument`:
- `__tablename__ = "instruments"`
- Columns:
  - `id: Mapped[int] = mapped_column(primary_key=True)`
  - `isin: Mapped[str] = mapped_column(String(20), unique=True, index=True)`
  - `nse_symbol: Mapped[str | None] = mapped_column(String(30), unique=True, index=True, nullable=True)`
  - `bse_code: Mapped[str | None] = mapped_column(String(20), unique=True, index=True, nullable=True)`
  - `company_name: Mapped[str] = mapped_column(String(200), index=True)`
  - `canonical_sector: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)`
  - `mcap_tier: Mapped[str] = mapped_column(String(20), default="unknown")` — strictly `"large" | "mid" | "small" | "micro" | "unknown"`
  - `mcap_cr: Mapped[float | None] = mapped_column(Float, nullable=True)`
  - `aliases_json: Mapped[str] = mapped_column(Text, default="[]")`
  - `active: Mapped[bool] = mapped_column(Boolean, default=True)`
  - `updated_at: Mapped[datetime] = mapped_column(DateTime)`
- Add `@property def aliases(self) -> list[str]: ...` (same safe `json.loads` pattern as `ArticleTag.sectors`).

### 2. Alembic Migration
Generate/write migration chained off `16747ab0783a` creating `instruments` and its indexes (`isin`, `nse_symbol`, `bse_code`, `company_name`, `canonical_sector`).

### 3. Curated Seed (`backend/instruments_seed.json`)
Create a clean starter JSON array (25–40 major + mid/small-cap NSE/BSE listed Indian firms across key sectors in `taxonomy.json`, including e.g. `HDFCBANK`, `INFY`, `RELIANCE`, `TCS`, `TATAMOTORS`, `BALRAMCHIN` (`Balrampur Chini Mills Limited`, sector `"Sugar & Ethanol"`), `LT`, `SIEMENS`, `BEL`, `HAL`, `NTPC`, `SUNPHARMA`, `ULTRACEMCO`, etc.) with `isin`, `nse_symbol`, `bse_code`, `company_name`, `canonical_sector` (must exist in `taxonomy.json`), `mcap_tier`, `mcap_cr`, `aliases`.
- Note: clearly label `"mcap_as_of"` or treat seed `mcap_cr` as approximate reference metadata; do not invent random companies or fake ISINs — use verified real NSE symbols and valid-format ISINs (`INE...`), or keep `mcap_cr: null` where exact figure is not verified.

### 4. Entity Resolver & Seed Sync (`backend/app/entities.py`)
- `normalize_company_name(name: str) -> str`:
  - Lowercases, strips punctuation, collapses whitespace, removes trailing corporate suffixes (`limited`, `ltd`, `india`, `corp`, `inc`, `plc`, `private`, `pvt`) repeatedly until clean.
- `resolve_company(query: str, instruments: Sequence[Instrument]) -> Instrument | None`:
  - Priority order:
    1. Exact case-insensitive match on `isin`, `nse_symbol`, or `bse_code`.
    2. Exact match on `normalize_company_name(company_name)` or any `normalize_company_name(alias)`.
    3. Word-boundary / token match ONLY if unambiguous (if `0` or `> 1` matches, return `None` — never guess!).
- `sync_instruments(session: Session, seed_path: Path | None = None) -> tuple[int, int]`:
  - Idempotently upserts `instruments_seed.json` by `isin`, normalizing `canonical_sector` via `normalize_sector()`.

### 5. Tests (`backend/tests/test_entities.py`)
- Verify `"BALRAMCHIN"`, `"balrampur chini"`, `"Balrampur Chini Mills Ltd."`, and ISIN all resolve to the same `Instrument`.
- Verify unknown / ambiguous queries return `None`.
- Verify `sync_instruments` is idempotent and migration builds `instruments` cleanly.
- Commit as: `feat(entities): add Security Master instruments table and resolver (V2.1)` and tick `[x]` for `V2.1` in `WORKORDER.md`.

---

## Task V2.2 — `FilingsProvider` & `exchange_filings` Model

### 1. Database Model (`backend/app/models.py`) + Alembic Migration
Add `ExchangeFiling`:
- `__tablename__ = "exchange_filings"`
- Columns:
  - `id: Mapped[int] = mapped_column(primary_key=True)`
  - `exchange: Mapped[str] = mapped_column(String(10), index=True)` — `"BSE" | "NSE"`
  - `external_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)`
  - `instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True)`
  - `symbol_raw: Mapped[str] = mapped_column(String(120), default="")`
  - `company_raw: Mapped[str] = mapped_column(String(250), default="")`
  - `headline: Mapped[str] = mapped_column(String(1000))`
  - `category: Mapped[str] = mapped_column(String(40), index=True, default="other")` — `"order_win" | "capex" | "dividend" | "board_meeting" | "regulatory" | "acquisition" | "other"`
  - `attachment_url: Mapped[str] = mapped_column(String(1000), default="")`
  - `filed_at: Mapped[datetime] = mapped_column(DateTime, index=True)` — naive UTC
  - `fetched_at: Mapped[datetime] = mapped_column(DateTime)` — naive UTC
  - `instrument: Mapped[Instrument | None] = relationship()`

### 2. Config (`backend/app/config.py`)
Add `MI_FILINGS_*` settings:
- `filings_provider: str = "fake"` (`"fake" | "bse_rss" | "json"`)
- `filings_bse_rss_url: str = "https://www.bseindia.com/data/xml/notices.xml"` (or configurable official feed URL)
- `filings_json_url: str | None = None`

### 3. Provider Package (`backend/app/filings/provider.py`)
- Pydantic `FilingRecord`: validates `exchange` (`BSE|NSE`), `external_id`, `symbol_raw`, `company_raw`, `headline`, `category`, `attachment_url`, `filed_at`.
- Pure deterministic `classify_filing_category(headline: str, raw_category: str = "") -> str` mapping keywords (`"order"`, `"award"`, `"contract"` → `"order_win"`; `"capex"`, `"capacity"`, `"commissioning"`, `"expansion"` → `"capex"`; `"dividend"` → `"dividend"`; `"board meeting"` → `"board_meeting"`; `"amalgamation"`, `"acquisition"`, `"demerger"` → `"acquisition"`; `"regulation 30"` → `"regulatory"`; else `"other"`).
- `FilingsProvider` ABC (`fetch_filings() -> list[FilingRecord]`):
  - `FakeFilingsProvider(records=...)`
  - `BseRssFilingsProvider(rss_url, timeout, client=None)` — parses RSS via `feedparser` + `httpx` with `settings.user_agent` (degrades gracefully on HTTP errors / 403 without spoofing!).
  - `JsonFilingsProvider(api_url, timeout, client=None)`
  - `get_filings_provider(settings_obj=None)`

### 4. Tests (`backend/tests/test_filings.py`)
- Test `classify_filing_category()`, `FakeFilingsProvider`, `BseRssFilingsProvider` (via `httpx.MockTransport` on `200`, `403`, and malformed XML), and migration uniqueness on `external_id`.
- Commit as: `feat(filings): add ExchangeFiling schema, migration, and FilingsProvider (V2.2)` and tick `[x]` for `V2.2` in `WORKORDER.md`.

---

## Task V2.3 — Filings Ingestion, Subscriptions Wiring & `/api/filings`

### 1. Ingestion (`backend/app/filings/ingest.py` + `sync.py`)
- `store_filings(session: Session, records: list[FilingRecord], now: datetime | None = None) -> int`:
  - Deduplicates by `external_id`.
  - Loads active `Instrument`s once and links `instrument_id` via `resolve_company(rec.symbol_raw or rec.company_raw, instruments)` (fallback to `company_raw` if `symbol_raw` didn't match).
- `sync_filings(session: Session, provider: FilingsProvider | None = None) -> int` + CLI `python -m app.filings.sync`.
- Wire `sync_instruments(session)` in `main.py` lifespan startup; optionally run `sync_filings` in scheduler when `settings.filings_provider != "fake"`.

### 2. Subscriptions & Admin Telemetry Integration
- Seed default `"BSE Corporate Announcements"` (`kind="bse_filings"`, `role_tag="exchange"`, `enabled=False` until live URL confirmed) in `sync_subscriptions` / `subscriptions.py`, and update `validate_subscription_candidate` so `bse_filings` / `nse_filings` returns a clear validation message or dry-runs an RSS/JSON URL cleanly.

### 3. Read API (`backend/app/main.py`)
- Add `GET /api/filings?category=&symbol=&limit=30&offset=0` returning `FilingOut` (including resolved `instrument`: `{nse_symbol, bse_code, company_name, mcap_tier}` when linked).

### 4. Tests (`backend/tests/test_filings.py`)
- Test `store_filings` deduplication + `instrument_id` resolution, `GET /api/filings` filters (`?category=order_win`, `?symbol=BALRAMCHIN`), and subscription integration.
- Commit as: `feat(filings): wire filings ingestion, CLI, and /api/filings endpoint (V2.3)` and tick `[x]` for `V2.3` in `WORKORDER.md`.
