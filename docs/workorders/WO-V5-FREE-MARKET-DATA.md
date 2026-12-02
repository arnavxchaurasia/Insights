# Workorder: Free Zero-Key Macro, Rates, FX & Commodities Engine (`WO-V5`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Maps to:** `WORKORDER.md` Vertical `V5` (`V5.1`, `V5.2`, `V5.3`)
- **Cost:** **₹0 / Zero API keys** (uses official St. Louis Fed `fredgraph.csv` public endpoints + `FakeMarketProvider` for offline tests)
- **Prerequisite:** Check current Alembic head (`b2c3d4e5f6a7` or latest) before generating migration.
- **Do NOT touch `mx-agent/`.**

---

## 0. Rules & Verification

- **No bot-spoofing / no paid-API bypass.** Only fetch permitted public CSVs (`https://fred.stlouisfed.org/graph/fredgraph.csv?id=...`) with `settings.user_agent`.
- **Offline tests:** Tests MUST NEVER hit the network; use `FakeMarketProvider` and `httpx.MockTransport`.
- **Next.js 16:** Do NOT use `export const dynamic = "force-dynamic"`. Wrap async dynamic UI in `<Suspense>` (`next.config.ts` has `cacheComponents: true`).
- **Verification before EACH commit:**
  - `backend/`: `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head` (temp DB), `pytest -q`
  - `frontend/` (when touched): `npm run lint`, `npx next typegen`, `npx tsc --noEmit`, `npm run build`

---

## Task V5.1 — `MarketTick` Model & Free FRED `MarketDataProvider`

1. **Model (`backend/app/models.py`) + Alembic migration:**
   - `MarketTick` (`market_ticks` table, unique `(symbol, trade_date)`):
     - `id`, `symbol` (`String(30)`, indexed), `name` (`String(120)`), `asset_class` (`"index" | "volatility" | "rate" | "fx" | "commodity"`), `region` (`"IN" | "US" | "GLOBAL"`), `trade_date` (`Date`, indexed), `close` (`Float`), `change_pct` (`Float | None`), `source_name` (`String(120)`), `fetched_at` (`DateTime`).
2. **Config (`backend/app/config.py`):**
   - `market_provider: str = "fake"` (`"fake" | "fred"`)
   - `market_timeout_seconds: float = 20.0`
3. **Provider (`backend/app/macro/provider.py`):**
   - `MarketTickRecord` (Pydantic).
   - `MarketDataProvider` ABC (`fetch_ticks() -> list[MarketTickRecord]`), `FakeMarketProvider`, and `FredCsvMarketProvider` fetching free official FRED CSVs (`DGS10` US 10Y, `DCOILBRENTEU` Brent Crude, `DEXINUS` USD/INR, `DTWEXBGS` Broad Dollar Index, `VIXCLS` CBOE VIX, `GOLDAMGBD228NLBM` Gold, `PCOPPUSDM` Copper) and computing `change_pct` from the last two valid observations (ignoring `.` missing values!).
   - `upsert_ticks(session, records)` idempotent by `(symbol, trade_date)`.
4. **Tests (`backend/tests/test_macro.py`):** Test `FakeMarketProvider`, `FredCsvMarketProvider` via `httpx.MockTransport` (including `.` missing rows), idempotent upserts, and migration.
5. Commit: `feat(macro): add MarketTick model and free FRED CSV MarketDataProvider (V5.1)`.

---

## Task V5.2 — Commodity & Input-Cost Margin Map

1. Create `backend/commodity_sector_map.json` mapping tracked commodities (`DCOILBRENTEU`, `PCOPPUSDM`, `GOLDAMGBD228NLBM`, etc.) to canonical sectors in `taxonomy.json`:
   - `beneficiary_sectors` (e.g. Brent up → `["Oil & Gas"]`)
   - `margin_headwind_sectors` (e.g. Brent up → `["Chemicals", "Logistics", "Auto"]`)
2. Add `load_commodity_sector_map()` and `evaluate_commodity_impacts(ticks)` in `backend/app/macro/regime.py`.
3. Unit-test that every sector in `commodity_sector_map.json` is valid in `taxonomy.json`.
4. Commit: `feat(macro): add commodity input-cost margin map (V5.2)`.

---

## Task V5.3 — Deterministic Macro Regime Engine & `/macro` UI

1. In `backend/app/macro/regime.py`, compute deterministic regime flags from recent `MarketTick` history:
   - `VIX_ELEVATED` (`VIXCLS >= 20` or 5d jump `>= +20%`)
   - `CRUDE_SURGE` (`DCOILBRENTEU` 5d move `>= +5%`) / `CRUDE_DROP` (`<= -5%`)
   - `INR_WEAKENING` (`DEXINUS` 5d move `>= +1%`)
   - `US10Y_HIGH` (`DGS10 >= 4.5`)
2. Expose `GET /api/macro` returning `as_of`, latest ticks per symbol, active regime flags, and commodity margin notes (informational only).
3. Build `frontend/app/macro/page.tsx` (wrapped in `<Suspense>`, light/dark, mobile-safe, `"As of"` + `"Source: FRED"` + informational-only disclaimer) and add a `Macro` nav pill in `frontend/app/page.tsx`.
4. Run all backend & frontend checks (including `npm run build`), tick `V5.1–V5.3` `[x]` in `WORKORDER.md`, and commit: `feat(macro): add deterministic regime engine, /api/macro, and /macro UI (V5.3)`.
