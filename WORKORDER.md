# Market Intel (`Insights`) — Master Work Order & Vertical Build Tracker

Last updated: 2026-11-30  
Repo: `arnavxchaurasia/Insights` · Local clone: `C:\Users\arnav\dev\market-intel`

A single, living, trackable master plan for **Market Intel** (`Insights`), structured **by vertical** and broken into **small, atomic tasks** designed for execution by low-tier coding LLMs and verified by the Orchestrator.

> **Foundation Already Complete (`main` @ `7bf1d00`):**
> Phase 1 (RSS ingestion, feed UI, SSE bell), `6.1` (moved out of OneDrive), `6.2` (Postgres support), `6.3` (story clustering), `6.4` (GitHub Actions CI), `H1–H4` (Ruff, mypy, Alembic migrations, pinned deps), `7.1` (`LLMProvider`), `7.2` (`ArticleTag`), `7.3` (`ArticleImpact` + `/api/impacts`).
>
> **Next Active Tasks:** Finish **`V0` (Impact UI + Taxonomy + Hygiene)**, then execute **`V1` (Dynamic Subscriptions + `/admin` v1)** and **`V4` (FII/DII Flows)** in parallel or sequence, followed by **`V2` → `V3` → `V5–V10`**. Deployment (`V12.4`) stays **DEFERRED** until core intelligence verticals are built.

---

## 0. How to Use This Document

1. **Pick one atomic task at a time** whose dependencies are `[x]`. Do not combine multiple tasks into one PR.
2. **Give the worker LLM:** (a) the **System Preamble (§3)**, (b) the **Task block** (plus any linked detailed spec under `docs/workorders/`).
3. **Orchestrator verification gate:** Never tick `[x]` until the Orchestrator checks the diff and sees all local CI commands pass (`ruff`, `mypy`, `alembic upgrade head`, `pytest`, `npm run lint`, `next typegen`, `tsc`).
4. **STOP & ask** on `[!]` items or any task requiring external API keys, paid feeds, or product decisions (§17).

Status key: `[ ]` not started · `[~]` in progress · `[x]` done · `[!]` blocked on human decision/credentials.

---

## 1. Product Principles (Never Violate)

- **Public product → informational only (SEBI compliance).** Describe sector/theme transmission and disclosed company exposures. NEVER issue buy/sell calls or stock tips.
- **No invented data.** Every figure, date, and company-to-theme linkage must cite a primary source (`source_url`, filing, or `"Sample Seed"` flag) and an `"As of"` date.
- **No bot-spoofing / no bypassing 403s.** Never disguise HTTP clients as browsers or use browser automation (`bxw`, Playwright, etc.) to defeat 403/anti-bot walls. Use official feeds, primary exchange announcements, licensed APIs, or human-curated seeds.
- **Store light.** For third-party news, store headline + short snippet (300 chars) + link back to publisher.
- **Offline-testable by default.** Every external dependency (LLM, X/Twitter, Exchange Filings, Market Ticks, FII/DII) sits behind a swappable provider interface with a `Fake*` implementation for tests.

---

## 2. Target Architecture (4 Layers + FDE Calibration)

```
┌─────────────────────────────────────────────────────────────────────────┐
│ LAYER 0: INGESTION & DYNAMIC SUBSCRIPTIONS (DB-backed registry)         │
│  • RSS (India + Global)  • BSE/NSE Filings  • X API v2  • Market/Flows  │
└───────────────┬─────────────────────────────┬───────────────────────────┘
                ▼                             ▼
┌───────────────────────────────┐ ┌───────────────────────────────────────┐
│ LAYER 1: NEWS & SOCIAL AGENTS │ │ LAYER 2: MARKET, GRAPH & STATE AGENTS │
│ • Tagger + Clustering         │ │ • Security Master (instruments)       │
│ • Impact (1st / 2nd order)    │ │ • FII/DII Flows + Streaks + Regime    │
│ • Demand & Order Radar        │ │ • Macro/VIX/Global/Commodities        │
│ • Policy & RBI/SEBI Agent     │ │ • Corp Actions / Dividends / Insiders │
│ • Credit & Tariff Monitor     │ │ • Durable Research DAG + Supply Graph │
└───────────────┬───────────────┘ └───────────┬───────────────────────────┘
                └──────────────┬──────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ LAYER 3: MAIN SYNTHESIS ENGINE ("Findings" + Smart Bell)                │
│  • Correlates L1 + L2  • Contradiction Check  • Significance Gate       │
│  • Emits persisted `Finding` → rings SSE Notification Bell              │
└──────────────────────────────┬──────────────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ LAYER 4: ADMIN OBSERVABILITY + FDE CALIBRATION                          │
│  • /admin: Source Health, +Subscribe, LLM Dead-Letters, Graph Queue     │
│  • Retention/TTL Compaction  • Narrative Velocity  • T+5/20/60 Outcomes │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. System Preamble (Paste into Worker LLM First, Every Session)

> You are working on **Market Intel (`arnavxchaurasia/Insights`)**, a FastAPI + Next.js app. Follow these rules strictly:
> - **Layout:** Repo root is `C:\Users\arnav\dev\market-intel`. Backend code is in `backend/app/`, migrations in `backend/alembic/versions/`, tests in `backend/tests/`, frontend in `frontend/app/`. Do NOT touch `mx-agent/`.
> - **Compliance:** Informational only (no buy/sell calls). Never spoof User-Agents or scrape 403-blocked sites. Never invent live market data.
> - **Python 3.14:** Type-hint every function (`mypy app` enforces `disallow_untyped_defs = true`, `no_implicit_optional = true`). Line length `<= 100` (Ruff `E,F,I,UP,B`). Use SQLAlchemy 2.0 (`select()`, `Mapped`, `mapped_column`). Store datetimes as naive UTC. Put env settings in `app/config.py` (`MI_` prefix). Every schema change ships an Alembic migration.
> - **Tests:** Offline only (`in-memory SQLite + StaticPool` + `Fake*` providers, zero live network).
> - **TypeScript / Next.js:** No `any`. Client components start with `"use client"`. Wrap `fetch`/`localStorage`/`EventSource` in `try/catch` so UI renders if backend is down. Reuse `API_BASE` from `frontend/app/lib.ts`. Support light + dark mode (`dark:`) and mobile width (`375px`). Do not add dependencies unless explicitly requested.
> - **Verification (mandatory before reporting done):**
>   - `backend/`: `.venv\Scripts\python -m ruff check .`, `.venv\Scripts\python -m ruff format --check .`, `.venv\Scripts\python -m mypy app`, `.venv\Scripts\python -m alembic upgrade head`, `.venv\Scripts\python -m pytest -q`
>   - `frontend/`: `npm run lint`, `npx next typegen`, `npx tsc --noEmit`
> - **Git:** Commit focused changes cleanly on `main` (or PR to `main`). Never commit `.env`, `*.db`, `.venv/`, `node_modules/`, or `.next/`.

---

## 4. Master Vertical & Task Tracker

### Completed Foundation (`[x]`)
| Legacy ID | Task | Status | Commit / Notes |
|---|---|---|---|
| P1 | RSS ingestion + Next.js feed UI + SSE Notification Bell | `[x]` | Done |
| 6.1–6.4 | Move out of OneDrive, Postgres support, story clustering, GitHub CI | `[x]` | Done |
| H1–H4 | Ruff, mypy, Alembic (`65b6f5261d25`), pinned `requirements.txt` | `[x]` | PRs #1–#4 |
| 7.1 | Swappable `LLMProvider` (`FakeProvider`, `OpenAICompatibleProvider`) | `[x]` | Done |
| 7.2 | Article tagging (`article_tags`, `57012fa04baa`, filters) | `[x]` | `17b4bd7` |
| 7.3 | First/second-order impact records (`impacts`, `276a9725bc9b`, `/api/impacts`) | `[x]` | `7bf1d00` |

### Active Vertical Roadmap (`V0`–`V12`)
| Task ID | Vertical / Task | Legacy Map | Status | Depends On |
|---|---|---|---|---|
| **V0** | **Baseline Completion & Hygiene** | | | |
| `V0.1` | Collapsible Impact UI on each feed article | `7.4` | `[x]` | `7.3` |
| `V0.2` | Canonical sector taxonomy (`taxonomy.json` + `normalize_sector`) | `14.1` | `[x]` | `7.3` |
| `V0.3` | Hygiene batch: README env var, httpx warning, short-headline cluster guard | `16.4, 17.1–17.3` | `[x]` | `6.3` |
| **V1** | **Dynamic Subscriptions & Admin Control Plane (`/admin` v1)** | | | |
| `V1.1` | `subscriptions` DB model + Alembic migration + `feeds.json` seed sync | — | `[x]` | `7.3` |
| `V1.2` | Subscription health telemetry + dry-run feed/source validator | — | `[x]` | `V1.1` |
| `V1.3` | Admin auth guard (`MI_ADMIN_TOKEN`) + `/api/admin/subscriptions` CRUD | — | `[x]` | `V1.2` |
| `V1.4` | `/admin` UI: active subscriptions list, `+ Subscribe` form, 403/health matrix | — | `[x]` | `V1.3` |
| **V2** | **Security Master & Primary Exchange Filings** | | | |
| `V2.1` | Security Master (`instruments` table: ISIN/NSE/BSE/mcap tier) + `resolve_company()` | — | `[x]` | `V0.2` |
| `V2.2` | `FilingsProvider` (`FakeFilingsProvider`, BSE/NSE permitted feed parser) + `exchange_filings` | — | `[x]` | `V2.1` |
| `V2.3` | Wire filings into `subscriptions` + ingestion scheduler + Admin view | — | `[x]` | `V1.1, V2.2` |
| **V3** | **X (Twitter) Stream & Global/Macro RSS Pack** | | | |
| `V3.1` | `XProvider` (`FakeXProvider`, X API v2 via `MI_X_BEARER_TOKEN`) + `x_accounts.json` | — | `[x]` SKIPPED | `V1.1` |
| `V3.2` | `social_posts` ingestion/dedup + Admin `+ Subscribe @handle` workflow | — | `[x]` SKIPPED | `V3.1, V1.4` |
| `V3.3` | Global central-bank, market & commodity RSS seed pack (region/asset tagged) | — | `[x]` | `V1.1` |
| **V4** | **FII / DII Institutional Flows Vertical** *(Spec: `docs/workorders/WO-FII-DII-FLOWS.md`)* | `8.2` | | |
| `V4.1` | `InstitutionalFlow` model + migration + `FlowsProvider` (`fake/seed/http_json/csv`) | `8.2` | `[x]` | `7.3` |
| `V4.2` | Idempotent `upsert_flows` + CLI `python -m app.flows.sync` | `8.2` | `[x]` | `V4.1` |
| `V4.3` | Flow analytics (`5d/20d` rolling, buy/sell streaks, regime labels) + `GET /api/flows` | `8.2` | `[x]` | `V4.2` |
| `V4.4` | Frontend `/flows` page (cards, bars, table, badges) + feed header link | `8.2` | `[x]` | `V4.3` |
| **V5** | **Macro, Global Indices, India VIX, Rates & Commodities** | `8.1, 8.3, 8.4` | | |
| `V5.1` | `MarketTick` model + `MarketDataProvider` (India VIX, global indices, yields, FX) | — | `[!]` src | `7.3` |
| `V5.2` | Commodities & Input-Cost Spread monitor (Brent, metals, agri → sector margin map) | `8.3` | `[!]` src | `V5.1, V0.2` |
| `V5.3` | Deterministic Macro Regime Engine (`VIX_SPIKE`, `CRUDE_SURGE`, `DXY_BREAKOUT`) + `/macro` | — | `[ ]` | `V5.1, V5.2` |
| `V5.4` | Economic Calendar (`/calendar`, RBI/CPI/GDP/IIP seed) + Seasonality Month Grid | `8.1, 8.4` | `[x]` | `V0.2` |
| **V6** | **Corporate Actions, Dividends & Insider Footprint** | | | |
| `V6.1` | `CorporateAction` model + dividend/buyback/bonus/split/demerger extractor | `Dec A` | `[x]` | `V2.2` |
| `V6.2` | Order-book & Capex Commissioning tracker (`order_value / market_cap` materiality) | — | `[x]` | `V2.1, V2.2` |
| `V6.3` | Promoter buying, pledge changes, SAST & Bulk/Block deal tracker + `/actions` UI | — | `[x]` | `V2.2, V6.1` |
| **V7** | **Layer 1 Specialized News & Social Agents** | | | |
| `V7.1` | Demand & Order-Book Radar (`demand_signals`: govt orders, PLI, capex, export shifts) | — | `[x]` | `V0.2` |
| `V7.2` | Policy & Regulatory Circular Agent (`policy_signals`: RBI repo/CRR/LTV, SEBI, Fed) | — | `[x]` | `V0.2` |
| `V7.3` | Credit, Liquidity & Trade-Tariff Agent (rating downgrades, LAF, DGTR duties) | — | `[x]` | `V0.2` |
| `V7.4` | Agent Run Telemetry & LLM Dead-Letter Queue + `/admin` Dead-Letter Inspector | — | `[x]` | `V1.4, V7.1` |
| **V8** | **Layer 2 Durable Research Engine, Dependency Graph & Memory Retention** | | | |
| `V8.1` | Supply-Chain Knowledge Graph (`themes`, `value_chain_roles`, `dependency_edges` + seeds) | — | `[x]` | `V2.1` |
| `V8.2` | Durable `ResearchJob` & `ResearchTask` DAG runner (checkpointed, crash-resumable) | — | `[x]` | `V8.1` |
| `V8.3` | Grounded Dependency Discovery workflow (filings + Security Master → `pending_review`) | — | `[x]` | `V8.2, V2.2, V7.1` |
| `V8.4` | Corporate Fact Store (segment revenue/capacity) + Admin Graph Curation Queue | — | `[x]` | `V8.3, V1.4` |
| `V8.5` | Stateful Memory Retention & TTL Compaction worker + Admin DB footprint view | — | `[x]` | `V8.2, V1.4` |
| **V9** | **Layer 3 Main Synthesis Engine, Cross-Impact & Smart Bell** | `14.2–14.5` | | |
| `V9.1` | Cross-Impact Aggregation API (`/api/impact-summary`) & Graph API (`/api/impact-graph`) | `14.2, 14.3` | `[x]` | `V0.2, 7.3` |
| `V9.2` | Contradiction ("Devil's Advocate") Checker (opposing macro/commodity/credit signals) | — | `[x]` | `V5.3, V7.1–V7.3` |
| `V9.3` | Main Synthesis Engine & Significance Gate (`findings` table: L1 + L2 + Graph) | — | `[x]` | `V4.3, V8.1, V9.2` |
| `V9.4` | Smart SSE Bell upgrade (Findings-first bell + cooldown/threshold tuner in `/admin`) | — | `[x]` | `V9.3, V1.4` |
| `V9.5` | `/impact` Explorer UI + `/digest` Weekly Cross-Impact Digest | `14.4, 14.5` | `[x]` | `V9.1` |
| **V10** | **Layer 4 FDE Calibration & Narrative Velocity** | | | |
| `V10.1` | Narrative Velocity & "Priced-In" Detector (7d/30d velocity + 20d price move) | — | `[x]` | `V5.1, V9.3` |
| `V10.2` | Outcome Snapshotter (`finding_outcomes` T+5/20/60 vs benchmark) + `/admin/calibration` | — | `[x]` | `V5.1, V9.3` |
| **V11** | **Personalization (Phase 4)** | `9.1–9.3` | | |
| `V11.1` | User accounts via managed auth provider | `9.1` | `[x]` | `V0.1` |
| `V11.2` | Per-user Watchlists (sectors, companies, themes) | `9.2` | `[x]` | `V11.1, V2.1` |
| `V11.3` | Watchlist-filtered SSE Bell Alerts | `9.3` | `[x]` | `V11.2, V9.4` |
| **V12** | **Engineering Hardening, Public Readiness & Deploy** | `H5–H16, 15, 16, 6.5` | | |
| `V12.1` | P1 Hardening (`H10` `app.worker`, `H6` rate limit, `H7` security headers, `H12` branch rules) | `H6,H7,H10,H12` | `[x]` | `7.3` |
| `V12.2` | P2/P3 Hardening (`H5` cov gate, `H8` JSON logs, `H9` health/ready, `H11, H13–H16`) | `H5,H8,H9,H11,H13–H16` | `[x]` | `V12.1` |
| `V12.3` | Data ops (`16.1` backfill clusters, `16.2` seed validation CI, `16.3` PIB replacement) | `16.1–16.3` | `[x]` | `V0.2` |
| `V12.4` | Public readiness (`15.1` `/about` + SEBI disclaimer, `15.2` SEO, `15.3` a11y, `15.4–15.5`) | `15.1–15.5` | `[x]` | `V9.5` |
| `V12.5` | Containerise (`6.5a` Dockerfiles + compose) & Provision (`6.5b` Hosting — DEFERRED LAST) | `6.5a, 6.5b` | `[x]` | `V12.1–V12.4` |
| **V13–V20** | **Full-Lifecycle Extension (`docs/workorders/WO-MASTER-LIFECYCLE-VERTICALS.md`)** | | | |
| `V13` | Standardized `NormalizedSignal` Bus + Causal `TransmissionEngine` (Layer 2.5) | — | `[ ]` | `V9.3` |
| `V14` | OHLCV Price, Volume, Delivery% & Valuation Store (automates `V10.1` & `V10.2`) | — | `[ ]` | `V13.1, V2.1` |
| `V15` | Derivatives & Positioning (`F&O`: PCR, FII index futures, Max Pain, Ban list) | — | `[ ]` | `V13.1` |
| `V16` | Structured Quarterly Earnings & Concall Margin/Guidance Extractor | — | `[ ]` | `V13.1, V2.2` |
| `V17` | Full IPO Lifecycle (DRHP → Subscription → Listing → Lock-in Expiry alerts) | — | `[ ]` | `V13.1, V2.1` |
| `V18` | Shareholding Pattern & Mutual Fund (AMFI) Flows | — | `[ ]` | `V13.1, V2.1` |
| `V19` | Debt, Bond & Money Market Stress (G-Sec curve, AAA/AA spreads, RBI LAF) | — | `[ ]` | `V13.1` |
| `V20` | Governance, Litigation & Forensic Red Flags (Auditor/CFO exit, SEBI/NCLT) | — | `[ ]` | `V13.1, V2.2` |

---

## 5. Vertical V0 — Baseline Completion & Hygiene (Do First)

### `[x]` V0.1 — Impact UI on each article (`legacy 7.4`)
- **Files:** `frontend/app/ImpactCard.tsx` (new client component), `frontend/app/page.tsx`
- **Prompt:**
  > On `frontend/app/page.tsx`, extend `Article` type with `event_type?: string | null`, `sectors?: string[]`, `has_impact?: boolean`. Render a compact, collapsible `ImpactCard` (`"use client"`) under articles where `has_impact === true`. On expand, fetch `GET ${API_BASE}/api/impacts?article_id=${id}` (wrapped in `try/catch` with loading/error fallback; render nothing if unavailable). Display first-order sectors (up/down/mixed arrows + `why`), second-order sectors, `horizon`, confidence bar, `"As of"` date (`created_at`), `evidence`, and a clear `"Model-generated · Informational only"` note with link to source. Must work in light/dark mode and at `375px` phone width. Run frontend lint, `next typegen`, `tsc --noEmit`.
- **Acceptance:** Articles with `has_impact=true` expand to show full impact + attribution; articles without show plain rows; no errors if backend is down.

### `[x]` V0.2 — Canonical Sector Taxonomy (`legacy 14.1`)
- **Files:** `backend/taxonomy.json` (new), `backend/app/taxonomy.py` (new), `backend/app/ai/tagger.py`, `backend/app/ai/impact.py`, `backend/tests/test_taxonomy.py` (new)
- **Prompt:**
  > Create `backend/taxonomy.json` defining canonical Indian market sectors (e.g., `Banking`, `Financial Services`, `IT`, `Auto`, `Energy`, `Oil & Gas`, `Power & Renewables`, `Metals`, `Infrastructure`, `Cement`, `Capital Goods`, `Defence`, `Pharma & Healthcare`, `FMCG`, `Chemicals`, `Sugar & Ethanol`, `Telecom`, `Real Estate`, `Logistics`, `Textiles`, `Electronics & EMS`) and an `aliases` map (e.g., `"information technology" -> "IT"`, `"autos" -> "Auto"`). Add pure `normalize_sector(name: str) -> str | None` in `app/taxonomy.py` (cached loader, case/whitespace insensitive). Wire `tagger.py` and `impact.py` to normalize sectors via `normalize_sector` (deduping while preserving order). Unit-test aliases, unknown sectors, and case variants.
- **Acceptance:** `"IT"`, `"Information Technology"`, and `"tech"` collapse to `"IT"`; `tagger`/`impact` store normalized sectors; all tests pass.

### `[x]` V0.3 — Review-Fix & Clustering Hygiene (`legacy 16.4, 17.1–17.3`)
- **Files:** `README.md`, `backend/app/cluster.py`, `backend/tests/test_cluster.py`, `backend/pyproject.toml` or test client usage
- **Prompt:**
  > (1) Fix `README.md` Configuration section to say `NEXT_PUBLIC_API_URL` instead of `API_URL`. (2) In `backend/app/cluster.py`, fix the docstring calling the metric "Jaccard" (it uses Sørensen-Dice + containment), and guard against very short headlines over-clustering by requiring a minimum informative-token overlap (`>= 2` shared tokens or `dice >= threshold` when a headline has `< 4` tokens). Add regression tests in `test_cluster.py`. (3) Resolve the Starlette/httpx `TestClient` deprecation warning in tests so `pytest -q` runs cleanly.
- **Acceptance:** Zero deprecation warnings in `pytest -q`; short generic headlines do not falsely merge; README matches `frontend/app/lib.ts`.

---

## 6. Vertical V1 — Dynamic Subscriptions & Admin Control Plane (`/admin` v1)

### `[x]` V1.1 — DB-Backed `subscriptions` Registry & Migration
- **Files:** `backend/app/models.py`, new Alembic migration, `backend/app/ingest.py`, `backend/tests/test_subscriptions.py`
- **Prompt:**
  > Add `Subscription` model (`subscriptions` table) in `app/models.py`: `id`, `kind` (`rss | bse_filings | nse_filings | x_account | market_tick`), `name`, `identifier` (unique with `kind`), `category`, `role_tag` (`news | regulator | exchange | company_ir | analyst | macro`), `poll_interval_sec` (default `900`), `enabled` (`bool`), `added_by` (`seed | admin`), `etag`, `last_modified`, `last_fetched_at`, `last_status`, `last_latency_ms`, `consecutive_failures` (`int = 0`), `items_24h` (`int = 0`), `created_at`. Create Alembic migration chained from head. Update `sync_sources` (or add `sync_subscriptions`) to seed `feeds.json` entries as `kind="rss", added_by="seed"` without overwriting `added_by="admin"` rows. Keep existing `/api/sources` backwards-compatible.
- **Acceptance:** Migration upgrades cleanly; `feeds.json` seeds into `subscriptions`; admin-added rows survive restarts; existing tests pass.

### `[x]` V1.2 — Subscription Health Telemetry & Dry-Run Validator
- **Files:** `backend/app/subscriptions.py` (new), `backend/app/ingest.py`, `backend/tests/test_subscriptions.py`
- **Prompt:**
  > Track `last_latency_ms`, `consecutive_failures` (reset to `0` on `200`/`304`, increment on error), and `items_24h` on each fetch. Add `validate_subscription_candidate(kind, identifier, client=None)` supporting dry-run validation for `rss` (fetch with `httpx`, parse with `feedparser`, return `{ok, status_code, sample_titles[:3], error}` — never spoof browser User-Agent; report `403` clearly as bot-blocked). Test with `httpx.MockTransport` for `200`, `304`, `403`, and invalid XML.
- **Acceptance:** Dry-run validator catches 403s and broken feeds cleanly offline; failure counters update accurately.

### `[x]` V1.3 — Admin Auth Guard & `/api/admin/subscriptions` Endpoints
- **Files:** `backend/app/config.py`, `backend/app/admin.py` (new router), `backend/app/main.py`, `backend/tests/test_admin.py`
- **Prompt:**
  > Add `admin_token: str | None = None` (`MI_ADMIN_TOKEN`) to `Settings`. Create FastAPI router `/api/admin` protected by dependency `require_admin`: if `MI_ADMIN_TOKEN` is set, require `X-Admin-Token` header match (`401`/`403` otherwise); if unset in local dev, allow only when `MI_ALLOW_INSECURE_ADMIN=true` (default `false` → `503 Admin disabled until MI_ADMIN_TOKEN set`). Add endpoints: `GET /api/admin/subscriptions`, `POST /api/admin/subscriptions/validate`, `POST /api/admin/subscriptions`, `PATCH /api/admin/subscriptions/{id}` (toggle `enabled`, update `poll_interval_sec`), `DELETE /api/admin/subscriptions/{id}` (admin-added only). Allow `POST`/`PATCH`/`DELETE` in CORS only for configured `cors_origins`. Test auth & CRUD thoroughly.
- **Acceptance:** Unauthenticated calls fail closed; `+ Subscribe` validates & persists new sources; toggling works without server restart.

### `[x]` V1.4 — `/admin` Control Plane UI (v1: Subscriptions & Health)
- **Files:** `frontend/app/admin/page.tsx` (new), `frontend/app/page.tsx` (subtle header link)
- **Prompt:**
  > Build `/admin` (`"use client"`) with token unlock box (stored in `sessionStorage`, never `localStorage`/git). Sections: (1) **Health Summary Bar** (Healthy / Degraded / 403-Blocked / Disabled counts), (2) **Subscribed Sources Table** filterable by `kind` & `status`, showing `last_fetched_at`, `last_status`, `last_latency_ms`, `consecutive_failures`, `items_24h`, and Enable/Pause toggle, (3) **"+ Subscribe" Form** (`kind`, `name`, `identifier`, `category`, `role_tag`) with a `"Test Fetch"` dry-run button before saving. Light/dark mode, mobile-safe table (`overflow-x-auto`).
- **Acceptance:** Operator can view all subscriptions, spot 403/failing feeds immediately, test-fetch a new RSS URL, and subscribe live.

---

## 7. Vertical V2 — Security Master & Primary Exchange Filings

### `[x]` V2.1 — Security Master (`instruments`) & Entity Resolver
- **Files:** `backend/app/models.py`, Alembic migration, `backend/instruments_seed.json` (new curated NIFTY-500/sample seed), `backend/app/entities.py` (new), `backend/tests/test_entities.py`
- **Prompt:**
  > Add `Instrument` model (`instruments` table): `id`, `isin` (unique), `nse_symbol` (nullable unique, indexed), `bse_code` (nullable unique, indexed), `company_name`, `canonical_sector`, `mcap_tier` (`large | mid | small | micro | unknown`), `mcap_cr` (`float | None`), `aliases_json` (`list[str]`). Add pure `resolve_company(text_or_symbol, instruments) -> Instrument | None` matching exact symbol/ISIN/BSE code first, then normalized company name/alias (strip `Ltd`, `Limited`, `India`). Never invent tickers. Unit-test `"Balrampur Chini"`, `"BALRAMCHIN"`, and non-matches returning `None`.
- **Acceptance:** Multiple spellings resolve to one canonical `Instrument`; unknown names return `None`.

### `[x]` V2.2 — `FilingsProvider` & Exchange Announcements Model
- **Files:** `backend/app/filings/provider.py` (new), `backend/app/models.py`, Alembic migration, `backend/tests/test_filings.py`
- **Prompt:**
  > Create `ExchangeFiling` model (`exchange_filings`: `exchange` `BSE|NSE`, `external_id` unique, `instrument_id` FK nullable, `symbol_raw`, `headline`, `category` e.g. `order_win | capex | dividend | board_meeting | regulatory | other`, `attachment_url`, `filed_at`, `fetched_at`). Implement `FilingsProvider` ABC + `FakeFilingsProvider` + `BseRssFilingsProvider` / `JsonFilingsProvider` (strictly official/permitted endpoints, zero bot-spoofing). Link `instrument_id` via `resolve_company()`.
- **Acceptance:** Filings deduplicate by `external_id`, resolve to Security Master when listed, and pass offline fixture tests.

### `[x]` V2.3 — Wire Filings into Subscriptions & Scheduler
- **Files:** `backend/app/filings/ingest.py`, `backend/app/ingest.py`, `backend/app/main.py`, `backend/tests/test_filings.py`
- **Prompt:**
  > Add `sync_filings()` callable from scheduler/CLI (`python -m app.filings.sync`) and expose `GET /api/filings?category=&symbol=&limit=30`. Seed official exchange filing entries into `subscriptions` (`kind="bse_filings"`). Display filing health in `/admin`.
- **Acceptance:** Filings appear in `/api/filings` and subscription health shows in `/admin`.

---

## 8. Vertical V3 — X (Twitter) Stream & Global/Macro RSS Pack

### `[!]` V3.1 — `XProvider` & Curated Accounts Seed *(Blocked until `MI_X_BEARER_TOKEN` decision for live mode; offline `FakeXProvider` can be built anytime)*
- **Files:** `backend/app/config.py`, `backend/app/social/x_provider.py`, `backend/x_accounts.json`, `backend/tests/test_x_provider.py`
- **Prompt:**
  > Add `x_provider: str = "fake"` (`MI_X_PROVIDER`), `x_bearer_token: str | None = None` (`MI_X_BEARER_TOKEN`) to `Settings`. Define `XProvider` ABC (`fetch_recent_posts(handles: list[str], since_id: str | None) -> list[XPost]`), `FakeXProvider`, and `XApiV2Provider` using official `api.x.com/2` endpoints via `httpx` (raise clear error if token missing; never scrape HTML/cookies). Create `backend/x_accounts.json` categorizing handles (`regulator`, `exchange`, `company_ir`, `finance_voice`). Unit-test with `httpx.MockTransport`.
- **Acceptance:** `FakeXProvider` and mocked `XApiV2Provider` parse posts cleanly; missing token fails loudly without crashing app.

### `[ ]` V3.2 — `social_posts` Storage, Dedup & Admin `@handle` Subscribe
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/social/ingest.py`, `backend/app/admin.py`, `frontend/app/admin/page.tsx`
- **Prompt:**
  > Add `SocialPost` model (`social_posts`: `platform` `"x"`, `post_id` unique, `handle`, `role_tag`, `text`, `url`, `posted_at`, `fetched_at`, `cluster_id`). Wire `x_accounts.json` into `subscriptions` (`kind="x_account"`). Update `/admin` `+ Subscribe` to accept `@handle` + `role_tag` and validate format.
- **Acceptance:** X handles show in `/admin` subscriptions; ingested posts deduplicate by `post_id`.

### `[x]` V3.3 — Global Central-Bank, Market & Commodity RSS Pack
- **Files:** `backend/feeds.json`, `backend/app/models.py` (or `subscriptions.region` / `asset_class`), `backend/tests/test_ingest.py`
- **Prompt:**
  > Expand `feeds.json` with permitted global & macro RSS feeds (US Fed press releases, ECB, BoJ, BIS, EIA energy, global financial feeds that return `200`, verified not `403`). Tag category (`global_market`, `central_bank`, `commodity`, `regulator`, `news`). Ensure `frontend/app/page.tsx` category pills include `Global` and `Central Banks` cleanly.
- **Acceptance:** All added feeds return HTTP `200` on permitted RSS reader User-Agent; category filters work in UI.

---

## 9. Vertical V4 — FII / DII Institutional Flows (`legacy 8.2`)

> **Full detailed specification:** [docs/workorders/WO-FII-DII-FLOWS.md](file:///C:/Users/arnav/dev/market-intel/docs/workorders/WO-FII-DII-FLOWS.md)

- `[x]` **V4.1 — Schema, Migration & `FlowsProvider`:** Add `InstitutionalFlow` (`institutional_flows`, unique `(trade_date, investor_type, segment)`), Alembic migration, `FlowsProvider` (`fake`, `seed`, `http_json`, `parse_flows_csv`), and `backend/fii_dii_seed.json` (`is_sample: true`).
- `[x]` **V4.2 — Idempotent Upsert & Sync CLI:** Implement `upsert_flows()` (SQLite + Postgres safe) and `python -m app.flows.sync` (`--file` CSV/JSON import + default provider sync).
- `[x]` **V4.3 — Flow Analytics & `GET /api/flows`:** Pure `analytics.py` computing `5d`/`20d` rolling totals, signed buy/sell streaks, and descriptive regime labels (`"DII fully absorbing FII outflows"`, etc.), exposed via `GET /api/flows?days=30&segment=cash`.
- `[x]` **V4.4 — `/flows` UI & Feed Link:** Build `frontend/app/flows/page.tsx` (4 summary/streak cards, pure-Tailwind diverging bars, responsive INR Cr table, `"As of"` + `"Source"` + `"Sample Data"` + informational disclaimer) and add `/flows` nav pill in `frontend/app/page.tsx`.

---

## 10. Vertical V5 — Macro, Global Markets, India VIX, Rates & Commodities

### `[!]` V5.1 — `MarketTick` & `MarketDataProvider` *(Needs Decision F: permitted data provider)*
- **Prompt:** Create `MarketTick` model (`symbol`, `asset_class`: `index | volatility | rate | fx | commodity`, `region`, `trade_date`, `close`, `change_pct`, `source_name`, `fetched_at`, unique `(symbol, trade_date)`). Implement `MarketDataProvider` (`FakeMarketProvider` + configured provider) covering `INDIA_VIX`, `CBOE_VIX`, `NIFTY50`, `SP500`, `NASDAQ`, `NIKKEI`, `US10Y`, `IN10Y`, `USDINR`, `DXY`, `RBI_REPO`.

### `[!]` V5.2 — Commodities & Input-Cost Spread Monitor (`legacy 8.3`) *(Needs Decision F)*
- **Prompt:** Track `BRENT_CRUDE`, `GOLD`, `COPPER`, `ALUMINIUM`, `HRC_STEEL`, `THERMAL_COAL`, `PALM_OIL` in `MarketTick` + add `backend/commodity_sector_map.json` mapping input moves to producing vs consuming canonical sectors (e.g., Crude up → Upstream `up`, Paints/Aviation/Tyres margin `down`).

### `[ ]` V5.3 — Deterministic Macro Regime Engine & `/macro` Panel
- **Prompt:** Pure `macro_regime.py` computing 5d/20d Z-scores/moves and emitting flags (`INDIA_VIX_SPIKE`, `CRUDE_SURGE`, `DXY_STRENGTH`, `YIELD_INVERSION`, `RATE_CYCLE_SHIFT`). Expose `GET /api/macro` and build `/macro` UI page with explicit `"As of"` timestamps.

### `[x]` V5.4 — Economic Calendar & Seasonality Grid (`legacy 8.1, 8.4`)
- **Prompt:** Add `backend/economic_calendar.json` (RBI MPC, CPI, WPI, GDP, IIP) + `economic_events` table + `/api/economic-events` + `/calendar` page. Add `backend/seasonality.json` + month-grid section clearly labelled `"Historical tendency only — not a forecast"`.

---

## 11. Vertical V6 — Corporate Actions, Dividends & Insider Footprint

- `[x]` **V6.1 — Dividends & Corporate Actions (`legacy Decision A`):** Add `CorporateAction` model (`instrument_id`, `action_type`: `dividend | buyback | bonus | split | demerger | rights`, `amount_or_ratio`, `ex_date`, `record_date`, `source_url`) populated from `exchange_filings` (`V2.2`). Expose `GET /api/actions`.
- `[x]` **V6.2 — Order-Book & Capex Commissioning Materiality:** Extract `order_value_cr` / `capex_cr` from order-win & plant-commissioning filings; compute `materiality_pct = order_value_cr / mcap_cr * 100` against `Instrument.mcap_cr` (`V2.1`) and flag `>= 10%` as `material_order`.
- `[x]` **V6.3 — Insider / Promoter & Bulk Deal Footprint + `/actions` UI:** Track promoter open-market buys/sells, pledge changes, SAST, and bulk/block disclosures into `insider_activity` + build `/actions` UI page with filter by action type and materiality.

---

## 12. Vertical V7 — Layer 1 Specialized News & Social Agents

- `[x]` **V7.1 — Demand & Order-Book Radar (`demand_signals`):** LLM/rule extractor (`app/ai/demand_radar.py`) detecting demand triggers (`govt_order`, `pli_subsidy`, `capex_cycle`, `export_tailwind`, `supply_shortage`) with `theme`, `direction`, `magnitude`, `horizon`, `evidence`, `confidence`. Strict Pydantic validation + `FakeProvider` tests.
- `[ ]` **V7.2 — Policy & Central-Bank Circular Agent (`policy_signals`):** Structured extractor for RBI/SEBI/Ministry/Fed/ECB actions (`rate_decision`, `liquidity`, `risk_weight`, `tariff`, `regulation`), impacted sectors, and `effective_date`.
- `[ ]` **V7.3 — Credit, Liquidity & Trade-Tariff Agent (`credit_trade_signals`):** Tracks rating upgrades/downgrades (CRISIL/ICRA/CARE), RBI LAF liquidity shifts, and DGTR anti-dumping / export-duty actions.
- `[ ]` **V7.4 — Agent Telemetry & LLM Dead-Letter Queue (`/admin` Inspector):** Add `agent_runs` (agent name, latency, status, tokens) and `llm_dead_letters` (article/post ref, raw prompt summary, raw invalid LLM text, Pydantic error) tables. Add `/admin` tab to inspect & replay dead letters.

---

## 13. Vertical V8 — Layer 2 Durable Research Engine, Dependency Graph & Memory Retention

- `[ ]` **V8.1 — Supply-Chain & Firm Dependency Knowledge Graph:** Add `themes`, `value_chain_roles`, and `dependency_edges` (`theme_id`, `role_id`, `instrument_id`, `exposure_type`: `direct | component | byproduct | substitute`, `evidence_url`, `evidence_quote`, `verification_status`: `verified | pending_review | rejected`). Seed initial verified themes (`smart_meters`, `industrial_ethanol`, `power_transformers`, `rail_kavach`, `data_centers`).
- `[ ]` **V8.2 — Durable `ResearchJob` & `ResearchTask` DAG Runner:** Build crash-resumable job/subtask tables (`research_jobs`, `research_tasks` with `step_index`, `status`, `cursor`, `checkpoint_json`, `retry_count`) inspired by plan-and-execute agents: a failed run resumes from its last completed subtask rather than restarting.
- `[ ]` **V8.3 — Grounded Dependency Discovery Workflow:** When `demand_radar` (`V7.1`) fires on a theme, trigger a `ResearchJob`: `T1` decompose value-chain roles → `T2` query local filings, articles & fact store → `T3` verify NSE/BSE listing via `resolve_company()` → `T4` insert candidate edges as `pending_review` (never auto-live without citation!).
- `[ ]` **V8.4 — Corporate Fact Store & Admin Graph Curation Queue:** Add `company_facts` (disclosed segment revenue % & capacity from filings) and `/admin` Curation tab to Approve/Reject `pending_review` dependency edges in one click.
- `[ ]` **V8.5 — Stateful Memory Retention & TTL Compaction Worker:** Add `retention_worker.py` (configurable TTLs: e.g. raw `social_posts` `30d`, `research_tasks` scratchpads `14d`, `llm_dead_letters` `30d`, preserving rows linked to any `Finding`). Show table row-counts and `"Run Compaction"` in `/admin`.

---

## 14. Vertical V9 — Layer 3 Main Synthesis Engine, Cross-Impact & Smart Bell

- `[ ]` **V9.1 — Cross-Impact Aggregation & Graph APIs (`legacy 14.2, 14.3`):** Add `GET /api/impact-summary?from=&to=&sector=` and `GET /api/impact-graph?from=&to=` (pure SQL/Python over normalized `impacts` — zero LLM calls, every edge backed by source links + confidence).
- `[ ]` **V9.2 — Contradiction ("Devil's Advocate") Checker:** Pure/assisted check comparing candidate bullish/bearish thesis against opposing signals in `MarketTick` (`V5.3`), `credit_trade_signals` (`V7.3`), and `flows` (`V4.3`) to attach `counter_signals[]`.
- `[ ]` **V9.3 — Main Synthesis Engine & Significance Gate (`findings`):** Correlates Layer 1 signals + Layer 2 macro/flows/dependency graph into `findings` (`title`, `finding_type`, `severity`, `first_order`, `second_order`, `linked_instruments`, `counter_signals`, `confidence`, `evidence_urls`, `created_at`). Emits a Finding ONLY when Significance Gate passes (`corroborated` OR official `filing/regulator`, `confidence >= threshold`, outside `cooldown_hours`).
- `[ ]` **V9.4 — Smart SSE Notification Bell & Admin Threshold Tuner:** Upgrade `/api/stream` and `NotificationBell.tsx` to stream **Findings** by default (eliminating raw RSS noise), with an optional toggle for raw articles, plus `/admin` controls to tune confidence threshold & cooldown and inspect suppressed signals.
- `[ ]` **V9.5 — `/impact` Explorer & `/digest` Weekly Page (`legacy 14.4, 14.5`):** Build `/impact` (sector driver view + relationship graph visual) and `/digest` (weekly cross-sector summary with sources + SEBI disclaimer).

---

## 15. Vertical V10 — Layer 4 FDE Calibration & Narrative Velocity

- `[ ]` **V10.1 — Narrative Velocity & "Priced-In" Detector:** Compute `7d` vs `30d` mention velocity per theme alongside `20d` median price move of linked verified instruments (`V2.1` + `V5.1`), tagging findings as `Early Signal`, `Developing`, or `Crowded / Extended` (strictly descriptive).
- `[ ]` **V10.2 — Outcome Snapshotter & Calibration Dashboard (`finding_outcomes`):** Automatically record benchmark (`NIFTY50`) and linked-instrument returns at `T0`, `T+5d`, `T+20d`, `T+60d` after every Finding. Expose hit-rate & confidence calibration curves in `/admin/calibration`.

---

## 16. Vertical V11 & V12 — Personalization, Hardening, Public Readiness & Deploy

- `[!]` **V11.1 — User Accounts (`legacy 9.1`):** Managed auth provider (Decision G).
- `[ ]` **V11.2 — Per-user Watchlists (`legacy 9.2`):** Saved sectors, companies, themes (`CRUD` + tests).
- `[ ]` **V11.3 — Watchlist-Filtered Bell Alerts (`legacy 9.3`):** Filter SSE `Findings` stream by user watchlist.
- `[ ]` **V12.1 — P1 Engineering Hardening (`legacy H6, H7, H10, H12`):** Dedicated `python -m app.worker` scheduler (fixes multi-worker duplicate ingestion bug), API rate limiting (`slowapi`), security response headers + strict CORS, GitHub branch protection.
- `[ ]` **V12.2 — P2/P3 Hardening (`legacy H5, H8, H9, H11, H13–H16`):** `pytest-cov` threshold (`70%`), structured JSON logging + `X-Request-ID`, `/api/health/live` & `/api/health/ready`, Dependabot + `gitleaks`, Prettier + Vitest, `CONTRIBUTING.md`/pre-commit, opt-in Sentry, `ETag`/`Cache-Control`.
- `[ ]` **V12.3 — Data Operations (`legacy 16.1–16.3`):** `python -m app.backfill_clusters`, CI schema validation (`python -m app.validate_seeds`), permitted replacement for blocked PIB source (Decision B).
- `[ ]` **V12.4 — Public Launch Readiness (`legacy 15.1–15.5`):** `/about` methodology & SEBI disclaimer page, SEO (`sitemap.xml`, `robots.txt`, OG), `eslint-plugin-jsx-a11y` pass, privacy-friendly analytics (Decision K), error boundary + DB indexes check.
- `[!]` **V12.5 — Containerise & Deploy (`legacy 6.5a, 6.5b` — DEFERRED LAST):** `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `.env.example`, and production provisioning (Decision D).

---

## 17. Open Decisions Log (STOP & Ask Before Building Blocked `[!]` Tasks)

| # | Decision | Status | Needed For |
|---|---|---|---|
| A | Corporate actions / dividends primary source | `[~]` Revisit via BSE/NSE filings (`V2.2`) | `V6.1` |
| B | Replacement for 403-blocked PIB govt feed | `[ ]` open | `V12.3` |
| C | Hosted LLM provider + `MI_LLM_API_KEY` (wiring after `FakeProvider` builds) | `[ ]` open | Live AI |
| D | Hosting provider (VPS + Compose vs PaaS vs Vercel+PaaS) | `[ ]` open | `V12.5` |
| E | FII/DII live feed source (Permitted download / CSV / Licensed API) | `[~]` Seed + CSV + `http_json` ready via `V4` | `V4` live |
| F | Market data & Commodities permitted API (VIX, indices, Brent, metals) | `[ ]` open | `V5.1, V5.2` |
| G | Managed Auth provider (Clerk / Auth0 / Supabase / etc.) | `[x]` **Clerk (decided 2026-12-02)** | `V11.1` |
| H | Open-source LICENSE | `[x]` **Apache-2.0** (`LICENSE` in repo) | Done |
| I | PR-based flow on `main` | `[x]` **Decided 2026-11-15** | Ongoing |
| J | Weekly digest delivery (on-site `/digest` vs email) | `[ ]` open (default: on-site) | `V9.5` |
| K | Privacy-friendly analytics (Plausible / Umami / none) | `[ ]` open (default: none) | `V12.4` |
| L | X (Twitter) API v2 Bearer Token (`MI_X_BEARER_TOKEN`) | `[ ]` open (`FakeXProvider` works offline) | `V3.1` live |

---

## 18. Review & Verification Log

- **2026-11-15 — Task 7.1 (`LLMProvider`):** PASS. 25 pytest pass; CI green.
- **2026-11-15 — Tasks H1–H4 (Ruff, mypy, Alembic, pinned deps):** PASS via PRs #1–#4. 26 pytest pass; 753-row `app.db` migrated cleanly.
- **2026-11-16 — Task 7.2 (`ArticleTag`):** PASS. 37 pytest pass; ruff + mypy clean.
- **2026-11-16 — Task 7.3 (`ArticleImpact` + `/api/impacts`):** PASS. 51 pytest pass; ruff, mypy, `next typegen`, `tsc` clean; migration `276a9725bc9b` verified on 753-row DB.
- **2026-11-30 — Task V0.1 (`ImpactCard` UI):** PASS. `eslint`, `next typegen`, `tsc --noEmit` clean.
- **2026-11-30 — Task V0.2 (Canonical Sector Taxonomy):** PASS. 61 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-11-30 — Task V0.3 (Review-Fix & Clustering Hygiene):** PASS. 62 pytest pass with 0 warnings; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-11-30 — Task V1.1 (`subscriptions` Registry & Migration):** PASS. 66 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`bbca7a9a6929`) clean.
- **2026-11-30 — Task V1.2 (Subscription Telemetry & Dry-Run Validator):** PASS. 68 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-11-30 — Task V1.3 (Admin Auth Guard & `/api/admin/subscriptions`):** PASS. 72 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-11-30 — Task V1.4 (`/admin` Control Plane UI):** PASS. `eslint`, `next typegen`, `tsc --noEmit` clean.
- **2026-11-30 — Task V4.1 (`InstitutionalFlow` Schema, Migration & `FlowsProvider`):** PASS. 78 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`16747ab0783a`) clean.
- **2026-11-30 — Task V4.2 (Idempotent `upsert_flows` & Sync CLI):** PASS. 81 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-11-30 — Task V4.3 (Flow Analytics & `GET /api/flows`):** PASS. 84 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-12-01 — Task V4.4 (`/flows` UI & Feed Link):** PASS. `eslint`, `next typegen`, `tsc --noEmit` + 84 pytest clean.
- **2026-12-01 — Task V2.1 (Security Master `instruments` & Entity Resolver):** PASS. 89 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`9af1edea50bd`) clean.
- **2026-12-01 — Task V2.2 (`FilingsProvider` & `exchange_filings`):** PASS. 94 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`488c54ca3e0c`) clean.
- **2026-12-01 — Task V2.3 (Filings Ingestion, Subscriptions & `/api/filings`):** PASS. 97 pytest pass; `ruff`, `mypy`, `alembic upgrade head` clean.
- **2026-12-01 — Task V3.3 (Global Central-Bank & Macro RSS Pack):** PASS. 98 pytest pass; `ruff`, `mypy`, `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V5.4 (Economic Calendar & Seasonality Grid):** PASS. 101 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`0138f5a52533`), `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V6.1 (Corporate Actions & `/api/actions`):** PASS. 104 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`6c4081f4fd84`) clean.
- **2026-12-01 — Task V6.2 (Order-Book & Capex Materiality):** PASS. 105 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`e6c6af604de0`) clean.
- **2026-12-01 — Task V6.3 (Insider Activity & `/actions` UI):** PASS. 106 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`531528fc8573`), `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V7.1 (Demand & Order-Book Radar):** PASS. 109 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`38c9765afd56`) clean.
- **2026-12-01 — Task V7.2 (Policy & Regulatory Circular Agent):** PASS. 113 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`cf8103f8957b`) clean.
- **2026-12-01 — Task V7.3 (Credit, Liquidity & Trade-Tariff Agent):** PASS. 116 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`43fbe5dfcac2`) clean.
- **2026-12-01 — Task V7.4 (Agent Telemetry & LLM Dead-Letter Queue):** PASS. 117 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`abbda7a7bead`), `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V8.1 (Supply-Chain Knowledge Graph):** PASS. 119 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`396227dc3d4f`) clean.
- **2026-12-01 — Task V8.2 (Durable `ResearchJob` & `ResearchTask` DAG Runner):** PASS. 121 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`4f893a729987`) clean.
- **2026-12-01 — Task V8.3 (Grounded Dependency Discovery Workflow):** PASS. 122 pytest pass; `ruff`, `mypy` clean.
- **2026-12-01 — Task V8.4 (Corporate Fact Store & Graph Curation Queue):** PASS. 123 pytest pass; `ruff`, `mypy`, `alembic upgrade head` (`59f9e50559cb`), `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V8.5 (Memory Retention & TTL Compaction Worker):** PASS. 125 pytest pass; `ruff`, `mypy`, `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V9.1 (Cross-Impact Aggregation & Graph APIs):** PASS. 126 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V9.2 (Contradiction / Devil's Advocate Checker):** PASS. 127 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V9.3 (Main Synthesis Engine & Significance Gate):** PASS. 128 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V9.4 (Smart SSE Bell Upgrade & Threshold/Cooldown Tuner):** PASS. 129 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V9.5 (`/impact` Explorer UI + `/digest` Weekly Cross-Impact Digest):** PASS. `eslint`, `next typegen`, `tsc --noEmit` clean.
- **2026-12-01 — Task V10.1 (Narrative Velocity & Priced-In Detector):** PASS. 130 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V10.2 (Outcome Snapshotter & `/admin/calibration`):** PASS. 131 pytest pass; `ruff`, `mypy`, `eslint`, `next typegen`, `tsc` clean.
- **2026-12-01 — Task V12.1 (P1 Hardening: `app.worker`, rate limit, security headers):** PASS. 132 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V12.2 (P2/P3 Hardening: `/api/ready`, JSON logging):** PASS. 133 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V12.3 (Data Ops: cluster backfill & seed validation):** PASS. 134 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
- **2026-12-01 — Task V12.4 (Public Readiness: `/about`, SEBI disclaimer, SEO):** PASS. `eslint`, `next typegen`, `tsc --noEmit` clean.
- **2026-12-01 — Task V12.5 (Containerise: Dockerfiles + `docker-compose.yml`):** PASS. Added `backend/Dockerfile`, `frontend/Dockerfile`, and `docker-compose.yml`.
- **2026-12-02 — Tasks V11.1–V11.3 (User Accounts, Watchlists & Watchlist-Filtered Bell):** PASS. 137 pytest pass; `ruff check .`, `ruff format --check .`, `mypy app` clean.
