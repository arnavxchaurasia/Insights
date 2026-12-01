from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .entities import resolve_company
from .models import DependencyEdge, Instrument, Theme, ValueChainRole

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
