# Market Intel (`Insights`)

An autonomous 4-layer Indian equity, macro, and policy intelligence platform built with **FastAPI + SQLAlchemy + Next.js 16 (App Router)**.

## 4-Layer Architecture

```
Layer 1 (Signal Extraction)
  RSS Feeds + NSE/BSE Filings + PDF Reports + FRED Macro CSVs
    └─► Cluster AI Cache ─► Tagger + Impact + Demand/Policy/Credit Extractors
          │
Layer 2 (Supply-Chain Knowledge Graph)
  Themes ─► Value-Chain Roles ─► Grounded DependencyEdges ─► Listed Instruments
          │
Layer 3 (Synthesis & Devil's Advocate)
  Contradiction Checker ─► Significance Gate ─► Findings ─► Findings-First SSE Bell
          │
Layer 4 (FDE Calibration & Narrative Velocity)
  7d/30d Velocity + Priced-In Detector ─► T+5/20/60 Outcome Snapshotter (/admin/calibration)
```

## Key Views

- `/` — Real-time news feed, category/sector filters, Clerk auth & Findings-first SSE bell
- `/impact` — Cross-Impact Explorer (sector net impact + second-order graph edges)
- `/digest` — Weekly Cross-Impact Digest with **Exportable Finding Evidence Briefs (`.md` / `.json`)**
- `/flows` — FII/DII institutional flow tracker
- `/macro` — Zero-key FRED macro, rates, FX & commodity regime engine
- `/actions` — Corporate actions, IPO/QIP/FPO/OFS, capex & insider activity
- `/watchlists` — Per-user sector, ticker & theme watchlists (Clerk-protected)
- `/admin` & `/admin/calibration` — Supply-chain graph curation, bell tuner & FDE calibration

## 3-Command Local Quickstart

```bash
# 1. Backend API
cd backend && python -m venv .venv && .venv\Scripts\pip install -r requirements.txt && .venv\Scripts\uvicorn app.main:app --port 8000

# 2. Background Worker (optional)
cd backend && .venv\Scripts\python -m app.worker

# 3. Frontend
cd frontend && npm install && npm run dev
```

## Verification

- Backend: `.venv\Scripts\python -m ruff check . && .venv\Scripts\python -m mypy app && .venv\Scripts\python -m pytest -q`
- Frontend: `npm run lint && npx next typegen && npx tsc --noEmit && npm run build`
