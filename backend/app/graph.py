import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .entities import resolve_company
from .models import (
    Article,
    DependencyEdge,
    ExchangeFiling,
    Instrument,
    ResearchJob,
    ResearchTask,
    Theme,
    ValueChainRole,
)
from .research_dag import create_research_job, run_research_job

SEED_THEMES: list[dict[str, Any]] = [
    {
        "slug": "smart_meters",
        "name": "Smart Meters (RDSS)",
        "description": "AMISP smart metering rollout under Revamped Distribution Sector Scheme.",
        "roles": [
            {
                "role_name": "Grid & Metering Systems",
                "symbol": "SIEMENS",
                "exposure_type": "direct",
                "evidence_quote": "Smart metering and grid automation solutions.",
            },
            {
                "role_name": "EMS / Electronics Assembly",
                "symbol": "KAYNES",
                "exposure_type": "component",
                "evidence_quote": "PCBA and electronics manufacturing for smart meters.",
            },
        ],
    },
    {
        "slug": "industrial_ethanol",
        "name": "Industrial Ethanol Blending",
        "description": "E20 ethanol blending program and grain/cane distillery capacity.",
        "roles": [
            {
                "role_name": "Ethanol Producer",
                "symbol": "BALRAMCHIN",
                "exposure_type": "direct",
                "evidence_quote": "Integrated sugar and industrial ethanol distillery capacity.",
            },
        ],
    },
    {
        "slug": "power_transformers",
        "name": "Power Transformers & Transmission",
        "description": "High-voltage transmission grid expansion and renewable integration.",
        "roles": [
            {
                "role_name": "Transmission Utility",
                "symbol": "POWERGRID",
                "exposure_type": "direct",
                "evidence_quote": "Inter-state transmission network and substation capex.",
            },
            {
                "role_name": "Transformer & Switchgear OEM",
                "symbol": "SIEMENS",
                "exposure_type": "component",
                "evidence_quote": "Power transformers and high-voltage switchgear.",
            },
        ],
    },
    {
        "slug": "rail_kavach",
        "name": "Railways Kavach & Signalling",
        "description": "Indian Railways automatic train protection and signalling modernization.",
        "roles": [
            {
                "role_name": "Defence & Rail Electronics",
                "symbol": "BEL",
                "exposure_type": "direct",
                "evidence_quote": "Electronic signalling and safety systems.",
            },
        ],
    },
    {
        "slug": "data_centers",
        "name": "Data Centers & AI Infrastructure",
        "description": "Hyperscale data center EPC, power, and server electronics.",
        "roles": [
            {
                "role_name": "Data Center EPC",
                "symbol": "LT",
                "exposure_type": "direct",
                "evidence_quote": "Turnkey data center engineering and construction.",
            },
            {
                "role_name": "Server / Electronics EMS",
                "symbol": "DIXON",
                "exposure_type": "component",
                "evidence_quote": "Domestic IT hardware and electronics manufacturing.",
            },
        ],
    },
]


def seed_supply_chain_graph(session: Session) -> tuple[int, int]:
    """Idempotently seed initial verified themes, roles, and dependency edges."""
    now = datetime.now(UTC).replace(tzinfo=None)
    instruments = list(session.scalars(select(Instrument).where(Instrument.active)))
    existing_themes = {t.slug: t for t in session.scalars(select(Theme))}
    themes_added = 0
    edges_added = 0

    for item in SEED_THEMES:
        slug = str(item["slug"])
        theme = existing_themes.get(slug)
        if theme is None:
            theme = Theme(
                slug=slug,
                name=str(item["name"]),
                description=str(item["description"]),
                created_at=now,
            )
            session.add(theme)
            session.flush()
            existing_themes[slug] = theme
            themes_added += 1

        existing_roles = {
            r.role_name: r
            for r in session.scalars(
                select(ValueChainRole).where(ValueChainRole.theme_id == theme.id)
            )
        }
        for role_spec in item["roles"]:
            role_name = str(role_spec["role_name"])
            role = existing_roles.get(role_name)
            if role is None:
                role = ValueChainRole(
                    theme_id=theme.id,
                    role_name=role_name,
                    description="",
                )
                session.add(role)
                session.flush()
                existing_roles[role_name] = role

            inst = resolve_company(str(role_spec["symbol"]), instruments)
            inst_id = inst.id if inst is not None else None
            existing_edge = session.scalar(
                select(DependencyEdge).where(
                    DependencyEdge.theme_id == theme.id,
                    DependencyEdge.role_id == role.id,
                    DependencyEdge.instrument_id == inst_id,
                )
            )
            if existing_edge is None:
                session.add(
                    DependencyEdge(
                        theme_id=theme.id,
                        role_id=role.id,
                        instrument_id=inst_id,
                        exposure_type=str(role_spec["exposure_type"]),
                        evidence_url="",
                        evidence_quote=str(role_spec["evidence_quote"]),
                        verification_status="verified",
                        created_at=now,
                    )
                )
                edges_added += 1

    session.commit()
    return (themes_added, edges_added)


def run_dependency_discovery(
    session: Session,
    *,
    theme_slug: str,
    theme_name: str = "",
) -> ResearchJob:
    """Run grounded 4-step dependency discovery for a theme, inserting pending_review edges."""
    clean_slug = theme_slug.strip().lower().replace(" ", "_")
    now = datetime.now(UTC).replace(tzinfo=None)

    theme = session.scalar(select(Theme).where(Theme.slug == clean_slug))
    if theme is None:
        theme = Theme(
            slug=clean_slug,
            name=theme_name or clean_slug.replace("_", " ").title(),
            description="",
            created_at=now,
        )
        session.add(theme)
        session.commit()

    def _get_checkpoint(job_id: int, step_name: str) -> dict[str, Any]:
        task = session.scalar(
            select(ResearchTask).where(
                ResearchTask.job_id == job_id, ResearchTask.step_name == step_name
            )
        )
        if task is None:
            return {}
        val = json.loads(task.checkpoint_json or "{}")
        return val if isinstance(val, dict) else {}

    def t1_decompose_roles(sess: Session, job: ResearchJob, task: ResearchTask) -> dict[str, Any]:
        t = sess.scalar(select(Theme).where(Theme.slug == clean_slug))
        assert t is not None
        role = sess.scalar(
            select(ValueChainRole).where(
                ValueChainRole.theme_id == t.id,
                ValueChainRole.role_name == "Theme Beneficiary",
            )
        )
        if role is None:
            role = ValueChainRole(theme_id=t.id, role_name="Theme Beneficiary", description="")
            sess.add(role)
            sess.flush()
        return {"theme_id": t.id, "role_id": role.id}

    def t2_query_local_sources(
        sess: Session, job: ResearchJob, task: ResearchTask
    ) -> dict[str, Any]:
        term = clean_slug.replace("_", " ")
        candidates: list[dict[str, str]] = []
        for filing in sess.scalars(select(ExchangeFiling)):
            if term in filing.headline.lower():
                candidates.append(
                    {
                        "query": filing.symbol_raw or filing.company_raw,
                        "evidence_url": filing.attachment_url,
                        "evidence_quote": filing.headline,
                    }
                )
        active_instruments = list(sess.scalars(select(Instrument).where(Instrument.active)))
        for art in sess.scalars(select(Article)):
            if term in art.title.lower():
                companies: list[str] = []
                if art.tag is not None and getattr(art.tag, "companies", None):
                    companies = [str(c) for c in art.tag.companies if str(c).strip()]
                if not companies:
                    title_l = art.title.lower()
                    for inst in active_instruments:
                        if inst.nse_symbol and inst.nse_symbol.lower() in title_l:
                            companies.append(inst.nse_symbol)
                        elif inst.company_name and inst.company_name.lower() in title_l:
                            companies.append(inst.company_name)
                for comp in companies:
                    candidates.append(
                        {
                            "query": comp,
                            "evidence_url": art.url,
                            "evidence_quote": art.title,
                        }
                    )
        return {"candidates": candidates}

    def t3_verify_listings(sess: Session, job: ResearchJob, task: ResearchTask) -> dict[str, Any]:
        prev = _get_checkpoint(job.id, "T2_query_local_sources")
        instruments = list(sess.scalars(select(Instrument).where(Instrument.active)))
        verified: list[dict[str, Any]] = []
        for cand in prev.get("candidates", []):
            query = str(cand.get("query") or "").strip()
            quote = str(cand.get("evidence_quote") or "").strip()
            if not query or not quote:
                continue
            inst = resolve_company(query, instruments)
            if inst is not None:
                verified.append(
                    {
                        "instrument_id": inst.id,
                        "evidence_url": str(cand.get("evidence_url") or ""),
                        "evidence_quote": quote,
                    }
                )
        return {"verified": verified}

    def t4_insert_pending_edges(
        sess: Session, job: ResearchJob, task: ResearchTask
    ) -> dict[str, Any]:
        t1 = _get_checkpoint(job.id, "T1_decompose_roles")
        t3 = _get_checkpoint(job.id, "T3_verify_listings")
        theme_id = int(t1["theme_id"])
        role_id = int(t1["role_id"])
        inserted = 0
        for item in t3.get("verified", []):
            inst_id = int(item["instrument_id"])
            exists = sess.scalar(
                select(DependencyEdge).where(
                    DependencyEdge.theme_id == theme_id,
                    DependencyEdge.role_id == role_id,
                    DependencyEdge.instrument_id == inst_id,
                )
            )
            if exists is not None:
                continue
            sess.add(
                DependencyEdge(
                    theme_id=theme_id,
                    role_id=role_id,
                    instrument_id=inst_id,
                    exposure_type="direct",
                    evidence_url=str(item.get("evidence_url") or "")[:1000],
                    evidence_quote=str(item.get("evidence_quote") or ""),
                    verification_status="pending_review",
                    created_at=datetime.now(UTC).replace(tzinfo=None),
                )
            )
            inserted += 1
        return {"inserted": inserted}

    job = create_research_job(
        session,
        job_type="dependency_discovery",
        theme_slug=clean_slug,
        step_names=[
            "T1_decompose_roles",
            "T2_query_local_sources",
            "T3_verify_listings",
            "T4_insert_pending_edges",
        ],
    )
    return run_research_job(
        session,
        job.id,
        {
            "T1_decompose_roles": t1_decompose_roles,
            "T2_query_local_sources": t2_query_local_sources,
            "T3_verify_listings": t3_verify_listings,
            "T4_insert_pending_edges": t4_insert_pending_edges,
        },
    )
