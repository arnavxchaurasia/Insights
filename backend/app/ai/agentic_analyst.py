from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import LLMProvider
from app.entities import resolve_company
from app.models import (
    AgentRun,
    CompanyFact,
    DemandSignal,
    ExchangeFiling,
    Instrument,
    LlmDeadLetter,
    PolicySignal,
)

AGENTIC_ANALYST_SYSTEM_PROMPT = (
    "You are an Indian equity research analyst. Use the provided read-only tools to verify "
    "listed companies, recent exchange filings, company facts, and L1 signals before answering. "
    "Never invent tickers. Output valid JSON with keys: theme, summary, verified_tickers, "
    "key_filings, and disclaimer ('Informational only — not investment advice.')."
)

ANALYST_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_instruments",
            "description": "Search active NSE/BSE listed instruments by name or symbol.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_filings",
            "description": "Search recent exchange filings by symbol or keyword.",
            "parameters": {
                "type": "object",
                "properties": {"symbol_or_keyword": {"type": "string"}},
                "required": ["symbol_or_keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_company_facts",
            "description": "Get CompanyFact segment/capacity rows for a symbol.",
            "parameters": {
                "type": "object",
                "properties": {"symbol": {"type": "string"}},
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_signals",
            "description": "Get recent DemandSignal and PolicySignal rows for a theme.",
            "parameters": {
                "type": "object",
                "properties": {"theme": {"type": "string"}},
                "required": ["theme"],
            },
        },
    },
]


def run_agentic_theme_brief(
    session: Session,
    provider: LLMProvider,
    theme: str,
    *,
    max_steps: int = 4,
) -> dict[str, Any]:
    """Run a bounded tool-calling loop grounded in local SQLAlchemy data."""
    now = datetime.now(UTC).replace(tzinfo=None)

    def _exec(name: str, args: dict[str, Any]) -> str:
        if name == "search_instruments":
            q = str(args.get("query") or "").strip()
            insts = list(session.scalars(select(Instrument).where(Instrument.active)).all())
            m = resolve_company(q, insts)
            if m:
                return json.dumps(
                    [{"nse_symbol": m.nse_symbol, "company_name": m.company_name, "isin": m.isin}]
                )
            ql = q.lower()
            hits = [
                {"nse_symbol": i.nse_symbol, "company_name": i.company_name}
                for i in insts
                if ql in (i.company_name or "").lower() or ql in (i.nse_symbol or "").lower()
            ][:5]
            return json.dumps(hits)

        if name == "search_filings":
            kw = str(args.get("symbol_or_keyword") or "").strip().lower()
            rows = list(
                session.scalars(
                    select(ExchangeFiling).order_by(ExchangeFiling.id.desc()).limit(50)
                ).all()
            )
            filing_hits = [
                {
                    "symbol": r.symbol_raw,
                    "category": r.category,
                    "headline": r.headline[:160],
                }
                for r in rows
                if kw in (r.symbol_raw or "").lower() or kw in (r.headline or "").lower()
            ][:5]
            return json.dumps(filing_hits)

        if name == "get_company_facts":
            sym = str(args.get("symbol") or "").strip().upper()
            inst = session.scalar(select(Instrument).where(Instrument.nse_symbol == sym))
            if inst is None:
                return "[]"
            facts = list(
                session.scalars(
                    select(CompanyFact).where(CompanyFact.instrument_id == inst.id).limit(10)
                ).all()
            )
            return json.dumps(
                [
                    {
                        "fact_type": f.fact_type,
                        "segment": f.segment_or_unit,
                        "value": f.value_text,
                    }
                    for f in facts
                ]
            )

        if name == "get_recent_signals":
            th = str(args.get("theme") or "").strip().lower()
            dem = [
                {"theme": d.theme, "direction": d.direction, "evidence": d.evidence[:120]}
                for d in session.scalars(
                    select(DemandSignal).order_by(DemandSignal.id.desc()).limit(30)
                ).all()
                if th in (d.theme or "").lower()
            ][:5]
            pol = [
                {"authority": p.authority, "action_type": p.action_type, "summary": p.summary[:120]}
                for p in session.scalars(
                    select(PolicySignal).order_by(PolicySignal.id.desc()).limit(20)
                ).all()
                if th in (p.sectors_json or "").lower() or th in (p.summary or "").lower()
            ][:5]
            return json.dumps({"demand_signals": dem, "policy_signals": pol})

        return json.dumps({"error": f"Unknown tool: {name}"})

    try:
        raw = provider.complete_with_tools(
            AGENTIC_ANALYST_SYSTEM_PROMPT,
            f"Produce a grounded research brief for theme: {theme}",
            ANALYST_TOOLS,
            _exec,
            max_steps=max_steps,
        )
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Expected JSON object")
        session.add(
            AgentRun(
                agent_name="agentic_analyst",
                latency_ms=0,
                status="ok",
                tokens_used=0,
                created_at=now,
            )
        )
        session.commit()
        return parsed
    except Exception as exc:
        session.add(
            AgentRun(
                agent_name="agentic_analyst",
                latency_ms=0,
                status="error",
                tokens_used=0,
                created_at=now,
            )
        )
        session.add(
            LlmDeadLetter(
                agent_name="agentic_analyst",
                ref_type="theme",
                ref_id=None,
                prompt_summary=theme[:500],
                raw_output="",
                error_message=str(exc)[:300],
                created_at=now,
            )
        )
        session.commit()
        return {
            "theme": theme,
            "summary": "",
            "verified_tickers": [],
            "key_filings": [],
            "disclaimer": "Informational only — not investment advice.",
        }
