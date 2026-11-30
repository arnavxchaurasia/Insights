# Workorder: FII / DII Institutional Flows Tracker (`WO-FII-DII-FLOWS`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Maps to:** `WORKORDER.md` Task `8.2` + Layer 2 Macro/Flow Intelligence
- **Target executor:** Low-tier coding LLM (follow every file path, schema, and check verbatim)
- **Verification:** Orchestrator / CI checks at bottom must all pass with zero warnings/errors

---

## 0. System Preamble (READ & OBEY FIRST)

1. **Repo layout:** Everything lives at the repo root (`backend/app/`, `backend/tests/`, `frontend/app/`). There is NO `market-intel/` wrapper folder.
2. **Product & Compliance Rules (NON-NEGOTIABLE):**
   - **No bot-spoofing / no bypassing 403s:** NEVER scrape NSE/BSE/websites with spoofed `User-Agent` headers, cookies, or browser automation. All ingestion runs through a swappable `FlowsProvider` interface (`fake`, `seed`, `csv`, or configured `http_json` API).
   - **No invented data:** Never invent live FII/DII figures in production code. Sample seed rows MUST be explicitly marked with `source_name` (e.g. `"Sample Seed (Demo)"`) and `"is_sample": true` in seed metadata, OR represent user-supplied CSV/JSON data.
   - **Informational only (SEBI compliance):** Regime labels describe observed flows (`"DII absorbing FII outflows"`), NEVER buy/sell advice. Always display `"As of"` date and source attribution in the UI.
3. **Python conventions:**
   - Python `3.14`. Type-hint **every** function and method (`mypy app` runs with `disallow_untyped_defs = true`, `no_implicit_optional = true`).
   - Line length `<= 100`. Ruff lint rules: `E, F, I, UP, B`.
   - SQLAlchemy 2.0 style (`select()`, `Mapped`, `mapped_column`). Naive UTC datetimes for `fetched_at`; `datetime.date` for `trade_date`.
   - Every schema change **must** ship an Alembic migration chained cleanly off the current head (`276a9725bc9b`).
   - Settings go in `backend/app/config.py` (`MI_` prefix). Never hardcode secrets or API keys.
   - Tests in `backend/tests/` must pass completely offline using in-memory SQLite + `StaticPool` + `FakeFlowsProvider` / fixture files (zero network calls).
4. **TypeScript / Frontend conventions:**
   - No `any`. Client components start with `"use client"` (if needed).
   - Reuse `API_BASE` from `frontend/app/lib.ts`. Wrap `fetch` in `try/catch`; UI must render cleanly when the backend is down or returns 0 rows.
   - Support both light and dark mode (`dark:` Tailwind classes) and phone width (`375px`).
   - Do **not** add new `npm` or `pip` packages. Use existing dependencies only.

---

## 1. Goal & Scope

Build an end-to-end **FII/DII Institutional Flows** vertical:
1. **Database model + Alembic migration** (`institutional_flows` table, idempotent upsert by `(trade_date, investor_type, segment)`).
2. **Swappable `FlowsProvider` + Sync CLI** (`fake`, `seed`, `http_json` + local CSV/JSON import via `python -m app.flows.sync`).
3. **Deterministic Flow Analytics** (latest day, `5d` & `20d` rolling net flows, consecutive buying/selling streaks, FII-vs-DII regime classification).
4. **Read API** (`GET /api/flows?days=30&segment=cash`).
5. **Frontend UI** (`/flows` page + compact header navigation link & summary strip on `/` linking to `/flows`).
6. **Comprehensive offline unit & API tests** (`backend/tests/test_flows.py`).

**Out of scope for this workorder:**
- Live NSE scraping (forbidden).
- Authentication / write endpoints (`CORS` in `main.py` stays `allow_methods=["GET"]`).
- Adding any new third-party dependencies.

---

## 2. Backend Specification

### 2.1 Configuration (`backend/app/config.py`)

Add the following settings to `Settings` (env prefix remains `MI_`):

```python
# Institutional flows configuration (env prefix MI_FLOWS_*)
flows_provider: str = "seed"  # "fake" | "seed" | "http_json"
flows_seed_file: Path = BACKEND_DIR / "fii_dii_seed.json"
flows_api_url: str | None = None
flows_api_key: str | None = None
flows_timeout_seconds: float = 20.0
flows_sync_on_startup: bool = False
```

### 2.2 Database Model (`backend/app/models.py`)

Add `InstitutionalFlow` to `backend/app/models.py` (import `Date`, `UniqueConstraint` from `sqlalchemy`, `date` from `datetime`):

- Table name: `"institutional_flows"`
- `__table_args__ = (UniqueConstraint("trade_date", "investor_type", "segment", name="uq_flow_date_investor_segment"),)`
- Columns:
  - `id: Mapped[int] = mapped_column(primary_key=True)`
  - `trade_date: Mapped[date] = mapped_column(Date, index=True)`
  - `investor_type: Mapped[str] = mapped_column(String(10), index=True)` — strictly `"FII"` or `"DII"`
  - `segment: Mapped[str] = mapped_column(String(30), index=True, default="cash")` — e.g. `"cash"`, `"index_futures"`, `"index_options"`, `"debt"`
  - `gross_buy_cr: Mapped[float] = mapped_column(Float)` — non-negative INR Crores
  - `gross_sell_cr: Mapped[float] = mapped_column(Float)` — non-negative INR Crores
  - `net_cr: Mapped[float] = mapped_column(Float)` — `gross_buy_cr - gross_sell_cr`
  - `source_name: Mapped[str] = mapped_column(String(120))`
  - `source_url: Mapped[str] = mapped_column(String(500), default="")`
  - `is_sample: Mapped[bool] = mapped_column(Boolean, default=False)`
  - `fetched_at: Mapped[datetime] = mapped_column(DateTime)` — naive UTC

### 2.3 Alembic Migration (`backend/alembic/versions/`)

Generate or write a clean migration whose `down_revision` is `"276a9725bc9b"` (`add_impacts_table`):
- Creates table `institutional_flows` with all columns, `UniqueConstraint("trade_date", "investor_type", "segment", name="uq_flow_date_investor_segment")`, and indexes on `trade_date`, `investor_type`, and `segment`.
- `downgrade()` drops the indexes and `op.drop_table("institutional_flows")`.
- Verify both `alembic upgrade head` on a fresh DB and `alembic upgrade head` on an existing DB at `276a9725bc9b`.

### 2.4 Flows Package (`backend/app/flows/`)

Create `backend/app/flows/__init__.py` exporting key types/functions cleanly, plus these 4 modules:

#### A. `backend/app/flows/provider.py`
Mirror the design pattern of `backend/app/ai/provider.py`:

1. Pydantic schema `FlowRecord`:
   - `trade_date: date`
   - `investor_type: Literal["FII", "DII"]` (normalise `"FPI"` → `"FII"`, case-insensitive strip in `field_validator(..., mode="before")`; reject anything else)
   - `segment: str = "cash"` (lowercase stripped, non-empty, allowed initially: `{"cash", "index_futures", "index_options", "stock_futures", "debt"}`)
   - `gross_buy_cr: float` (`>= 0`, rounded to 2 decimals)
   - `gross_sell_cr: float` (`>= 0`, rounded to 2 decimals)
   - `net_cr: float | None = None` (if omitted, compute `round(gross_buy_cr - gross_sell_cr, 2)`; if provided, verify `abs(net_cr - (gross_buy_cr - gross_sell_cr)) <= 1.0` to catch corrupt inputs, else raise `ValueError`)
   - `source_name: str` (non-empty)
   - `source_url: str = ""`
   - `is_sample: bool = False`

2. Abstract base class `FlowsProvider(ABC)`:
   - `@abstractmethod def fetch_flows(self) -> list[FlowRecord]: ...`

3. Concrete providers:
   - `FakeFlowsProvider(FlowsProvider)`: accepts `records: list[FlowRecord] | None = None` for deterministic offline unit tests.
   - `SeedFlowsProvider(FlowsProvider)`: reads a JSON file (`seed_path: Path`) with shape `{"source_name": ..., "source_url": ..., "is_sample": bool, "records": [...]}` (or list of records), validates each item via `FlowRecord.model_validate`, logs and skips malformed entries (or returns `[]` if file missing? Wait: raise `FileNotFoundError` if explicitly configured seed path is missing in CLI, or log warning and return `[]` safely? Define it cleanly: if file does not exist, log warning and return `[]` so app startup never crashes; unit-test both valid file and missing file).
   - `HttpJsonFlowsProvider(FlowsProvider)`: calls `api_url` via `httpx.Client` (no spoofed browser headers; optional `Authorization: Bearer {api_key}` if `api_key` is set). Raises clear `ValueError` if `api_url` is missing/blank. Parses JSON list (or `{"records": [...]}`) into `list[FlowRecord]`, dropping invalid rows with a warning log.
   - `parse_flows_csv(csv_text: str, source_name: str, source_url: str = "", segment: str = "cash", is_sample: bool = False) -> list[FlowRecord]`: pure helper using stdlib `csv.DictReader` accepting columns `trade_date,investor_type,gross_buy_cr,gross_sell_cr` (and optional `net_cr`, `segment`), skipping malformed rows with a warning log.

4. Factory `get_flows_provider(settings_obj: Settings | None = None) -> FlowsProvider`:
   - `"fake"` / `"mock"` / `"test"` → `FakeFlowsProvider()`
   - `"seed"` → `SeedFlowsProvider(cfg.flows_seed_file)`
   - `"http_json"` / `"http"` → `HttpJsonFlowsProvider(cfg.flows_api_url, cfg.flows_api_key, cfg.flows_timeout_seconds)`
   - Otherwise raise `ValueError`.

#### B. `backend/app/flows/ingest.py`
- `upsert_flows(session: Session, records: list[FlowRecord], now: datetime | None = None) -> tuple[int, int]`:
  - Upserts records idempotently by `(trade_date, investor_type, segment)` without relying on dialect-specific `ON CONFLICT` (works identically on SQLite and Postgres):
    - Query existing rows matching the `(trade_date, investor_type, segment)` tuples (or by `trade_date` in the batch).
    - Insert new rows, update existing rows if values/source changed.
    - Commit once.
    - Return `(inserted_count, updated_count)`.
- `sync_flows(session: Session, provider: FlowsProvider | None = None) -> tuple[int, int]`:
  - Resolves `provider or get_flows_provider()`, fetches `records = prov.fetch_flows()`, calls `upsert_flows(session, records)`.

#### C. `backend/app/flows/sync.py` (CLI entrypoint)
Runnable via `python -m app.flows.sync`:
- Uses `argparse`:
  - `--file <path>` (optional): import from a local `.json` or `.csv` file.
  - `--source-name <str>` (default `"Manual CSV Import"` for CSV).
  - `--source-url <str>` (default `""`).
  - `--segment <str>` (default `"cash"`).
  - `--sample` (flag, default `False`).
- Without `--file`, runs `sync_flows(session)` using the configured `get_flows_provider()`.
- Runs `run_migrations()` first if needed, prints a clean summary (`inserted=X updated=Y`).

#### D. `backend/app/flows/analytics.py` (Pure computation — zero DB/network)
Input: `list[FlowRow]` (or `list[InstitutionalFlow]`) for a single `segment`.

Define clean Pydantic / dataclass output structures:
1. Group rows by `trade_date` (ascending for streak calculation, descending for API response). Each daily bucket (`DailyFlowDay`) contains:
   - `trade_date: date`
   - `fii_buy_cr: float | None`
   - `fii_sell_cr: float | None`
   - `fii_net_cr: float | None`
   - `dii_buy_cr: float | None`
   - `dii_sell_cr: float | None`
   - `dii_net_cr: float | None`
   - `combined_net_cr: float | None` (sum of present FII + DII net, rounded to 2 decimals; `None` if neither present)
   - `source_name: str`
   - `source_url: str`
   - `is_sample: bool`
2. Compute `FlowSummary`:
   - `as_of: date | None` (latest `trade_date`)
   - `latest_fii_net_cr: float | None`
   - `latest_dii_net_cr: float | None`
   - `latest_combined_net_cr: float | None`
   - `rolling_5d_fii_cr: float | None` (sum over up to last 5 trading days present; `None` if no data)
   - `rolling_5d_dii_cr: float | None`
   - `rolling_20d_fii_cr: float | None` (sum over up to last 20 trading days present; `None` if no data)
   - `rolling_20d_dii_cr: float | None`
   - `fii_streak_days: int` (signed int: `+4` = 4 consecutive net-buying days ending at `as_of`; `-5` = 5 consecutive net-selling days; `0` if flat/zero or no data)
   - `dii_streak_days: int` (same signed convention)
   - `regime_label: str` — deterministic, strictly descriptive classification of the latest day (or 5-day window when latest exists):
     - If no latest FII and no latest DII → `"Insufficient data"`
     - If `fii_net > 0` and `dii_net > 0` → `"Synchronized institutional inflows"`
     - If `fii_net < 0` and `dii_net < 0` → `"Synchronized institutional outflows"`
     - If `fii_net < 0` and `dii_net > 0`:
       - if `dii_net >= abs(fii_net)` → `"DII fully absorbing FII outflows"`
       - else → `"FII selling partially offset by DII buying"`
     - If `fii_net > 0` and `dii_net < 0`:
       - if `fii_net >= abs(dii_net)` → `"FII inflows outpacing DII selling"`
       - else → `"DII selling outpacing FII inflows"`
     - Otherwise → `"Balanced / mixed flows"`

#### E. Seed File (`backend/fii_dii_seed.json`)
Create a small, clean 10-trading-day sample seed JSON (`"source_name": "Sample Seed (Demo — replace via CSV or licensed feed)"`, `"source_url": ""`, `"is_sample": true`) covering both `FII` and `DII` rows for `"cash"` segment so local dev renders an immediate realistic panel while clearly disclosing `"Sample Seed"` to the user.

### 2.5 FastAPI Endpoint & Startup Wiring (`backend/app/main.py`)

1. In `lifespan`: if `settings.flows_sync_on_startup` is `True`, call `sync_flows(session)` inside `with SessionLocal() as session:` (wrap in `try/except` logging a warning so a seed/feed issue never prevents the API from booting).
2. Add `GET /api/flows`:
   - Query params:
     - `days: Annotated[int, Query(ge=1, le=365)] = 30`
     - `segment: Annotated[str, Query(max_length=30)] = "cash"`
   - Queries `InstitutionalFlow` for `segment`, taking the latest `days` distinct `trade_date` values (ordered `trade_date DESC`).
   - Uses `analytics.build_flows_response(...)` to return `FlowsResponse`:
     - `segment: str`
     - `as_of: date | None`
     - `is_sample: bool` (True if any returned row has `is_sample=True`)
     - `source_name: str | None`
     - `source_url: str | None`
     - `summary: FlowSummaryOut`
     - `items: list[DailyFlowOut]` (ordered newest-first)

---

## 3. Frontend Specification

### 3.1 Dedicated Flows Page (`frontend/app/flows/page.tsx`)
Create `/flows` as a clean server/client-safe Next.js App Router page (matching the styling and `max-w-3xl` / `max-w-4xl` design language of `frontend/app/page.tsx`):
- Header with title `"FII / DII Flows"`, back link `← Feed` (`href="/"`), and `NotificationBell`.
- **Disclaimer & Attribution Banner** (always visible when data exists):
  - Displays `"As of <date>"`, `"Source: <source_name>"` (linked if `source_url` is non-empty), a clear amber `"Sample Data"` badge when `is_sample === true`, and `"Informational only — not investment advice."`
- **Summary Strip (4 cards):**
  1. `Latest FII Net` (`₹ X Cr`, green if `>= 0`, red if `< 0`) + streak pill (e.g. `4d buy streak` / `3d sell streak`)
  2. `Latest DII Net` (`₹ X Cr`) + streak pill
  3. `5D Rolling (FII / DII)`
  4. `20D Rolling (FII / DII)` + `Regime` badge (`regime_label`)
- **Diverging Flow Bar Visualization (Pure Tailwind/HTML, zero new libraries):**
  - Compact horizontal bar pair per recent day (last 10 days) showing FII vs DII net magnitude scaled relative to max absolute net in the window, with accessible `aria-label`s.
- **Daily Breakdown Table (`overflow-x-auto` for phone width):**
  - Columns: `Date`, `FII Buy`, `FII Sell`, `FII Net`, `DII Buy`, `DII Sell`, `DII Net`, `Combined Net`.
  - Numbers formatted in Indian locale (`en-IN`, e.g. `+1,420.50 Cr` / `-890.25 Cr`).
- **Resilient states:**
  - Backend unreachable (`null`): clean red error alert matching `page.tsx` wording.
  - Empty DB (`items.length === 0`): clean empty state explaining how to load data (`python -m app.flows.sync`).
  - Full `dark:` mode support and mobile responsiveness (`375px` width).

### 3.2 Navigation Link on Home Feed (`frontend/app/page.tsx`)
In the header of `frontend/app/page.tsx`, add a clean pill/nav link to `/flows` (`"FII / DII Flows"`) next to the header title/actions so users can jump between the News Feed and Flows seamlessly. (Keep existing feed behavior, filters, grouping, search, and pagination 100% unchanged.)

---

## 4. Required Tests (`backend/tests/test_flows.py`)

Write comprehensive offline tests covering:
1. **`FlowRecord` validation:**
   - `"FPI"` normalizes to `"FII"`.
   - `net_cr` auto-computes when omitted; rejects inconsistent `net_cr` beyond tolerance.
   - Negative `gross_buy_cr`/`gross_sell_cr` rejected; invalid `investor_type` rejected.
2. **Providers & CSV parsing:**
   - `FakeFlowsProvider` returns records.
   - `SeedFlowsProvider` loads valid JSON, skips malformed items without crashing, returns `[]` on missing file.
   - `HttpJsonFlowsProvider` raises `ValueError` on missing URL; parses mocked `httpx` JSON response using `httpx.MockTransport` (no live network!).
   - `parse_flows_csv` parses valid CSV and skips bad rows safely.
3. **Idempotent Upsert (`upsert_flows`):**
   - Inserting twice with the same `(trade_date, investor_type, segment)` does NOT create duplicate rows; updating a value updates the existing row cleanly.
4. **Analytics (`analytics.py`):**
   - Empty list → `"Insufficient data"`, `None` rolling totals, `0` streaks.
   - Multi-day sequence verifies `5d` and `20d` rolling sums, positive/negative consecutive streaks (`+3`, `-4`), and all regime labels (`DII fully absorbing FII outflows`, `Synchronized institutional inflows`, etc.).
5. **API (`GET /api/flows`):**
   - Empty DB returns `200` with `as_of: null`, `items: []`, `regime_label: "Insufficient data"`.
   - Populated DB returns newest-first `DailyFlowOut` items, respects `?days=` and `?segment=`, and computes `summary` accurately.
6. **Alembic migration check:**
   - Running `run_migrations` on a fresh SQLite DB creates `institutional_flows` with the unique constraint.

---

## 5. Acceptance Criteria & Verification Commands

Before reporting done, run **all** of the exact CI checks locally and report their actual output:

From `backend/`:
```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m mypy app
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m pytest -q
```

From `frontend/`:
```powershell
npm run lint
npx next typegen
npx tsc --noEmit
```

**Strict rules:**
- Commit on a focused branch or PR (or clean commit on `main` per repo workflow — do NOT leave untracked DBs, `.env`, or `.next` artifacts).
- Do NOT modify `mx-agent/` or any unrelated files.
- Report exact command outputs, test counts, and the new Alembic revision ID.
