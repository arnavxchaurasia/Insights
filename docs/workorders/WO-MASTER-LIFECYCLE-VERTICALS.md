# Master Workorder: Canonical Signal Bus, Transmission Engine & Full Market Lifecycle (`WO-LIFECYCLE`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Scope:** Adds the **standardized cross-vertical Signal Bus + Causal Transmission Layer (`V13`)** and the **7 remaining stock-market lifecycle verticals (`V14–V20`)**. (**X / Twitter `V3.1–V3.2` is permanently skipped.**)
- **Rule:** Execute **one atomic task per commit** in order (`V13` first, because `V14–V20` all emit into `V13`'s `NormalizedSignal` bus). Do NOT touch `mx-agent/` or `.env*`.

---

## 0. Architecture: How Isolated Verticals Connect at the Main Engine

```
[Isolated Vertical Nodes: Commodities, F&O, OHLCV, Earnings, IPO, Shareholding, Bonds, Forensics]
        │  (Each node has its own Relevance Gate — emits ONLY material changes)
        ▼
[LAYER 2.5: STANDARDIZED SIGNAL BUS (`normalized_signals`) + CAUSAL TRANSMISSION (`transmission_rules`)]
        │  Translates: COMMODITY:IRON_ORE (up) ─▶ NMDC (tailwind) / Auto & Infra (input_cost_headwind)
        ▼
[LAYER 3: MAIN SYNTHESIS ENGINE (`synthesis.py`)]
        │  Uniformly aggregates all `NormalizedSignal`s + expanded hops by (sector | instrument | theme)
        ▼
[Significance Gate → `Finding` → SSE Bell + Research DAG + Calibration]
```

**Why this industry pattern works:**
- Verticals never import or know about each other (zero $N^2$ coupling).
- Any new vertical just emits `NormalizedSignal(source_vertical, subject_kind, subject_key, polarity, magnitude, confidence, horizon, evidence, evidence_url)`.
- **Layer 2.5 (`TransmissionEngine`)** owns all commodity→sector, macro→sector, and sector→company propagation rules deterministically.

---

## 1. Vertical V13 — Standardized Signal Bus & Causal Transmission Layer (Build First)

### `[ ]` V13.1 — `NormalizedSignal` Bus & Relevance Gate (`normalized_signals`)
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/signals/bus.py` (new), `backend/tests/test_signal_bus.py`
- **Spec:**
  - Add `NormalizedSignal` (`normalized_signals`): `id`, `source_vertical` (`String(40)`, indexed), `subject_kind` (`"commodity" | "sector" | "instrument" | "macro_rate" | "theme"`), `subject_key` (`String(120)`, indexed), `polarity` (`"up" | "down" | "risk" | "neutral"`), `magnitude` (`Float`), `confidence` (`Float`), `horizon` (`String(30)`), `evidence` (`Text`), `evidence_url` (`String(1000)`), `dedup_key` (`String(160)`, unique), `occurred_at` (`DateTime`, indexed).
  - Add `emit_signal(session, ...)` (idempotent by `dedup_key`, enforces `0.0 <= confidence <= 1.0`).
- **Commit:** `feat(signals): add standardized NormalizedSignal bus and migration (V13.1)`

### `[ ]` V13.2 — Signed Causal Relation Graph (`transmission_rules` + `expand_signal`)
- **Files:** `backend/transmission_rules.json` (new), `backend/app/signals/transmission.py` (new), `backend/app/ai/synthesis.py`, `backend/tests/test_transmission.py`
- **Spec (Deterministic — zero LLM needed):**
  - Model every cross-entity relationship as a typed, signed, weighted edge:
    `(source_key, relation_type, target_key, polarity_multiplier: +1 | -1, weight: 0.0..1.0, reason)`
  - Support 4 standardized `relation_type`s in `backend/transmission_rules.json`:
    1. `PRODUCER_OF` (`+1`): `COMMODITY:IRON_ORE` up → `Metals` miners (`+1`)
    2. `INPUT_COST_OF` (`-1`): `COMMODITY:IRON_ORE` up → `Auto` / `Capital Goods` / `Infrastructure` (`-1` margin headwind); `COMMODITY:CRUDE` up → `Chemicals` / `Logistics` (`-1`)
    3. `COMPETES_WITH` (`-1`): **Company downfall → Peer uptrend** (e.g., if Company A gets a negative/risk signal — plant shutdown, SEBI ban, auditor exit, loss of share — peers in the same sub-sector receive `-1 * source_polarity = +1` market-share tailwind!)
    4. `RATE_SENSITIVE_TO` (`-1`): `MACRO:GSEC_10Y` / `MACRO:RBI_REPO` up → `Banking` / `Real Estate` / `Financial Services` (`-1`)
  - `expand_signal(signal, max_hops=2)` deterministically computes `target_polarity = source_polarity * polarity_multiplier` with decaying confidence (`signal.confidence * weight * 0.75^hop`).
  - Wire `NormalizedSignal` + `expand_signal()` into `synthesize_findings()` in `backend/app/ai/synthesis.py` so **every** vertical automatically feeds the Main Synthesis Engine & Bell without needing an agentic LLM.
- **Commit:** `feat(signals): add signed causal TransmissionEngine and wire into Synthesis (V13.2)`

---

## 2. Vertical V14 — OHLCV Price, Volume & Valuation Store

### `[ ]` V14.1 — `DailyBar` & `FundamentalSnapshot` Models + `PriceProvider`
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/market/prices.py` (new), `backend/tests/test_prices.py`
- **Spec:**
  - `DailyBar` (`daily_bars`, unique `(instrument_id, trade_date)`): `open`, `high`, `low`, `close`, `volume`, `delivery_pct` (`Float | None`), `sma_20`, `sma_50`, `sma_200`.
  - `FundamentalSnapshot` (`fundamental_snapshots`, unique `(instrument_id, as_of_date)`): `pe`, `ev_ebitda`, `roe_pct`, `debt_to_equity`, `mcap_cr`.
  - Swappable `PriceProvider` (`FakePriceProvider` + CSV/JSON importer `python -m app.market.sync_prices`).
- **Commit:** `feat(market): add DailyBar, FundamentalSnapshot, and PriceProvider (V14.1)`

### `[ ]` V14.2 — Auto-Wire `V10.1` (`priced_in_status`) & `V10.2` (`finding_outcomes`) + Price/Volume Signals
- **Files:** `backend/app/ai/velocity.py`, `backend/app/ai/calibration.py`, `backend/tests/test_prices.py`
- **Spec:**
  - Compute 20-day price return from `DailyBar` in `list_finding_velocities()` so `priced_in_status` resolves automatically (`early_narrative | in_motion | likely_priced_in`).
  - Add `auto_capture_outcomes(session)` in `calibration.py` to populate `FindingOutcome` at `T+5/20/60` from `DailyBar`s.
  - Emit `NormalizedSignal` (`source_vertical="ohlcv"`) when `delivery_pct >= 60` and volume `>= 2.0x` 20D average.
- **Commit:** `feat(market): automate priced-in velocity, outcome snapshots, and delivery signals (V14.2)`

---

## 3. Vertical V15 — Derivatives & Positioning (`F&O`)

### `[ ]` V15.1 — `DerivativesSnapshot` Model, Provider & Positioning Signals
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/fno/provider.py` (new), `backend/app/main.py` (`GET /api/fno`), `backend/tests/test_fno.py`
- **Spec:**
  - `DerivativesSnapshot` (`derivatives_snapshots`, unique `(trade_date, underlying)`): `india_vix`, `pcr` (Put-Call Ratio), `fii_idx_fut_long_pct`, `max_pain`, `in_fno_ban` (`bool`), `source_name`.
  - `FnoProvider` (`FakeFnoProvider`, CSV/JSON importer).
  - Relevance Gate emits `NormalizedSignal(source_vertical="fno")` when `india_vix >= 20`, `pcr >= 1.3` / `<= 0.7`, or `in_fno_ban == True`.
  - Expose `GET /api/fno` + add `F&O` tab/panel in `frontend/app/macro/page.tsx` (or `/fno`).
- **Commit:** `feat(fno): add DerivativesSnapshot, FnoProvider, /api/fno, and F&O signals (V15.1)`

---

## 4. Vertical V16 — Structured Quarterly Earnings & Concalls

### `[ ]` V16.1 — `QuarterlyResult` Model & Structured Extractor
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/ai/earnings_agent.py` (new), `backend/app/main.py` (`GET /api/earnings`), `backend/tests/test_earnings.py`
- **Spec:**
  - `QuarterlyResult` (`quarterly_results`, unique `(instrument_id, period_label)`): `period_label` (e.g. `"Q2FY27"`), `revenue_cr`, `yoy_rev_pct`, `ebitda_margin_pct`, `yoy_margin_bps`, `pat_cr`, `guidance_tone` (`"raised" | "maintained" | "cut" | "none"`), `capex_commentary`, `evidence_url`.
  - `EarningsExtractor` (`LLMProvider` + `FakeProvider`) extracts structured numbers from `"financial_results"` filings / PDF text; emits `NormalizedSignal(source_vertical="earnings")` on margin expansion `>= 150 bps` or guidance raise/cut.
  - Expose `GET /api/earnings?symbol=`.
- **Commit:** `feat(earnings): add QuarterlyResult extractor, /api/earnings, and earnings signals (V16.1)`

---

## 5. Vertical V17 — Full IPO Lifecycle (DRHP → Listing → Lock-in Expiry)

### `[ ]` V17.1 — `IpoTracker` Model, Lifecycle Tracker & `/ipos` UI
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/ipos.py` (new), `backend/app/main.py` (`GET /api/ipos`), `frontend/app/ipos/page.tsx` (new), `backend/tests/test_ipos.py`
- **Spec:**
  - `IpoIssue` (`ipo_issues`, unique `(company_name, issue_type)`): `company_name`, `issue_type` (`"mainboard" | "sme"`), `stage` (`"drhp" | "sebi_approved" | "open" | "listed"`), `price_band`, `qib_sub_x`, `total_sub_x`, `listing_date`, `lockin_expiry_date`, `instrument_id` (nullable FK), `source_url`.
  - Emits `NormalizedSignal(source_vertical="ipo", polarity="risk")` within `7` days before `lockin_expiry_date` (supply overhang alert).
  - Expose `GET /api/ipos` + `/ipos` UI page (wrapped in `<Suspense>`).
- **Commit:** `feat(ipos): add full IPO lifecycle tracker, lock-in alerts, and /ipos UI (V17.1)`

---

## 6. Vertical V18 — Shareholding Pattern & Mutual Fund (AMFI) Flows

### `[ ]` V18.1 — `ShareholdingQuarter` & `MfFlowMonth` Models + Signals
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/ownership.py` (new), `backend/app/main.py` (`GET /api/ownership`), `backend/tests/test_ownership.py`
- **Spec:**
  - `ShareholdingQuarter` (unique `(instrument_id, quarter_label)`): `promoter_pct`, `fii_pct`, `dii_pct`, `public_pct`, `pledged_pct`.
  - `MfFlowMonth` (unique `(month_date, category)`): `category` (`"equity" | "sip" | "hybrid" | "debt"`), `net_inflow_cr`, `source_name`.
  - Emits `NormalizedSignal(source_vertical="shareholding")` when `fii_pct + dii_pct` rises `>= +1.0%` QoQ or `pledged_pct` jumps `>= +2.0%`.
- **Commit:** `feat(ownership): add ShareholdingQuarter, MfFlowMonth, and accumulation signals (V18.1)`

---

## 7. Vertical V19 — Debt, Bond & Money Market Stress

### `[ ]` V19.1 — `BondYieldSnapshot` Model, Yield-Curve Spreads & Signals
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/bonds.py` (new), `backend/app/main.py` (`GET /api/bonds`), `backend/tests/test_bonds.py`
- **Spec:**
  - `BondYieldSnapshot` (`bond_yields`, unique `(trade_date, tenor)`): `tenor` (`"1Y" | "10Y" | "AAA_5Y" | "AA_5Y"`), `yield_pct`, `rbi_laf_net_cr`, `source_name`.
  - Computes `10Y - 1Y` term spread and `AA - AAA` credit spread; emits `NormalizedSignal(source_vertical="bonds", subject_key="Financial Services")` when credit spread widens `>= 25 bps` over 20d.
- **Commit:** `feat(bonds): add BondYieldSnapshot, spread monitor, and /api/bonds (V19.1)`

---

## 8. Vertical V20 — Governance, Litigation & Forensic Red Flags

### `[ ]` V20.1 — `ForensicFlag` Model, Extractor & High-Priority Risk Signals
- **Files:** `backend/app/models.py`, Alembic migration, `backend/app/ai/forensics.py` (new), `backend/app/main.py` (`GET /api/forensics`), `backend/tests/test_forensics.py`
- **Spec:**
  - `ForensicFlag` (`forensic_flags`): `instrument_id` (nullable FK), `article_id` / `filing_id` (nullable FKs), `flag_type` (`"auditor_exit" | "cfo_md_exit" | "sebi_order" | "nclt_ibc" | "tax_raid" | "rpt_concern"`), `severity` (`"medium" | "high" | "critical"`), `summary`, `evidence_url`, `detected_at`.
  - Deterministic keyword + optional `LLMProvider` verifier wired into `store_entries()` and `store_filings()`.
  - Immediately emits `NormalizedSignal(source_vertical="forensics", polarity="risk", confidence>=0.8)` so the Main Synthesis Engine & Bell alert on governance red flags right away.
- **Commit:** `feat(forensics): add governance/litigation red-flag detector and /api/forensics (V20.1)`
