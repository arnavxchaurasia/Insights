# Workorder: Production Hardening, LLM Cost-Cut & Storage Optimization (`WO-HARDEN`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Goal:** Eliminate Groq `429` bursts, Clerk JWKS per-request overhead, SQLite write-lock contention, ephemeral in-memory config, and unscheduled worker jobs.
- **Do NOT touch `mx-agent/` or `.env*`.**

---

## 1. Cached Clerk `PyJWKClient` (`backend/app/auth.py`)
- Add `@lru_cache(maxsize=4)` helper `_get_jwk_client(jwks_url: str) -> jwt.PyJWKClient` so Clerk's JWKS keys are cached in memory instead of fetching `/.well-known/jwks.json` on every API request.
- Add a unit test in `backend/tests/test_auth.py` verifying `_get_jwk_client(url)` returns the cached instance on repeated calls.

## 2. 80% LLM Cost/Rate-Limit Reduction (`backend/app/ingest.py` & `backend/app/ai/provider.py`)
1. **Cluster-level AI caching (`ingest.py`):**
   - In `store_entries()`, before calling `tag_article` / `analyze_impact` / L1 agents for a new `Article`, check if another `Article` with the same `cluster_id` already has an `ArticleTag` (via `select(Article).options(joinedload(Article.tag)).where(Article.cluster_id == article.cluster_id)`). If found, copy `event_type`, `sectors_json`, and `companies_json` into a new `ArticleTag` for this article and **skip redundant LLM calls**.
2. **Event-type routing (`ingest.py`):**
   - Only run `extract_policy_signal` when `result.event_type in {"policy", "macro"}`.
   - Only run `extract_demand_signal` when `result.event_type in {"govt_capex", "commodity", "flows", "earnings"}`.
   - Only run `extract_credit_trade_signal` when `result.event_type in {"policy", "macro", "corporate_action"}`.
3. **`429` Exponential Backoff (`ai/provider.py`):**
   - In `OpenAICompatibleProvider.complete()`, on HTTP `429` or `503`, retry up to `2` times honoring `Retry-After` (capped at `10s`, or exponential `1s, 2s`) before raising `RuntimeError`. Test with `httpx.MockTransport` (`429` → `200`).

## 3. SQLite WAL Mode (`backend/app/db.py`)
- In `make_engine(database_url)`, when `get_backend_name() == "sqlite"` and `url.database not in (None, "", ":memory:")`, register a SQLAlchemy `@event.listens_for(engine, "connect")` listener executing `PRAGMA journal_mode=WAL;` and `PRAGMA busy_timeout=5000;` so concurrent `backend` + `worker` access does not raise `database is locked`.

## 4. Persist `bell_config` in DB (`backend/app/models.py` & `backend/app/main.py`)
- Add `SystemSetting` model (`system_settings`: `key` PK `String(80)`, `value_json` `Text`, `updated_at` `DateTime`) + Alembic migration chained off current head (`c3d4e5f6a7b8` or latest).
- Replace in-memory `_BELL_CONFIG` reads/writes in `get_bell_config`, `update_bell_config`, `notifications`, and `stream` with `SystemSetting(key="bell_config")` (defaulting to `{"min_significance": 0.6, "cooldown_seconds": 300}`).

## 5. Schedule Macro, Synthesis & Retention in `backend/app/worker.py`
- Update `worker.run_once(run_maintenance: bool = False)`:
  - Always runs `sync_sources`, `run_ingest`, `sync_filings` (when `filings_provider != "fake"`), and `synthesize_findings(session)` (`V9.3`).
  - Runs `FredCsvMarketProvider` tick sync (`V5.1` when `market_provider != "fake"`) and `compact_expired_memory(session)` (`V8.5`) periodically (e.g. every `N` cycles or when `run_maintenance=True`).

## 6. Verification & Commit
- Run `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head` (temp DB), `pytest -q`, and `frontend` `npm run lint`, `npx next typegen`, `npx tsc --noEmit`, `npm run build`.
- Commit cleanly as: `perf(hardening): cache Clerk JWKS, add cluster AI cache, 429 retry, SQLite WAL, and DB bell config`.
