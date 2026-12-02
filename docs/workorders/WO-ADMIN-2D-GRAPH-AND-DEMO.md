# Workorder: Admin 2D Live Architecture Graph, Agentic Trace Monitor & Demo Seed (`WO-ADMIN-GRAPH`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Goal:** Make `/admin` a **recruiter-grade live 2D observability & architecture control plane**, verify `requirements.txt` pins all new packages, and add a 1-click demo seeder so every page/graph lights up immediately.
- **Do NOT touch `mx-agent/` or `.env*`.**

---

## 1. Pre-Flight Fixes (Must Check)

1. **`backend/requirements.txt` lockfile sync:**
   - Ensure `PyJWT[crypto]` and `pypdf` (plus `cryptography`) are listed in `backend/requirements.in` and pinned in `backend/requirements.txt` so CI and `backend/Dockerfile` install cleanly.
2. **Agentic Step Telemetry (`backend/app/models.py` + `backend/app/admin.py`):**
   - Add `AgenticTrace` (or extend `AgentRun` with `steps_json: Text` and `model_name: String(80)` via Alembic migration) so every `complete_with_tools` / `ResearchJob` run logs its step-by-step tool calls (`step`, `tool_name`, `args_summary`, `latency_ms`, `tokens_used`, `status`).

## 2. Backend Live Topology & Telemetry API (`backend/app/admin.py`)

Add `GET /api/admin/system-graph` (protected by `require_admin`):
- Returns live counts, health status (`healthy | degraded | idle`), latency, and error counts for every node & edge in the 4-layer architecture:
  - **Layer 0 (Sources):** `rss` (healthy/403/disabled counts), `bse_filings` (count), `fred_macro` (`MarketTick` count), `fii_dii` (`InstitutionalFlow` count).
  - **Layer 1 (Extractors & Agents):** per-agent stats from `AgentRun` (`tagger`, `impact`, `demand_radar`, `policy_agent`, `credit_trade`, `agentic_analyst`) with `runs`, `avg_latency_ms`, `tokens_used`, `dead_letter_count`.
  - **Layer 2 / 2.5 (Knowledge & Bus):** `instruments` count, `dependency_edges` (`verified` vs `pending_review`), `research_jobs` (`completed` vs `failed`), `normalized_signals` count (if present).
  - **Layer 3 & 4 (Synthesis & Calibration):** `findings` count, `contradictions` count, `finding_outcomes` hit rate, and `bell_config`.
  - **Edges:** `[{from, to, label, active}]` connecting the pipeline end to end.
- Also return recent `agent_runs` + `research_jobs` + `llm_dead_letters` in `GET /api/admin/agent-traces`.

## 3. Frontend 2D Interactive System Graph & Trace Monitor (`frontend/app/admin/page.tsx` or `frontend/app/admin/SystemGraph2D.tsx`)

Build a clean, responsive **2D SVG Architecture & Pipeline Graph** component (`"use client"`, zero external graph libraries, light/dark mode) inside `/admin`:
- Renders all 4 layers left-to-right (or top-to-bottom on mobile) as interactive nodes with live status dots (`emerald` = active/healthy, `amber` = degraded/pending, `zinc` = idle), live counts, and animated/styled directional connectors.
- **Click any node** to open an **Inspector Panel** showing:
  - Live throughput, avg latency, token usage, and failure/403 rate
  - Recent `AgentRun` tool-call trace steps (`tool_name`, `latency_ms`, `tokens`)
  - Any recent `LlmDeadLetter` errors for that node.
- Add a **"Load Demo Snapshot"** button (`POST /api/admin/demo-seed`, protected by `require_admin`) that idempotently seeds a realistic end-to-end sample scenario (`Smart Meters` + `BALRAMCHIN` + `Finding` + `AgentRun` traces + `Calibration` outcome) clearly marked `Sample Demo` so recruiters can explore live data immediately.

## 4. Verification & Commit

- Run `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head` (temp DB), `pytest -q`, and `frontend` `npm run lint`, `npx next typegen`, `npx tsc --noEmit`, `npm run build`.
- Commit cleanly: `feat(admin): add live 2D architecture graph, agentic trace monitor, and demo seeder`.
