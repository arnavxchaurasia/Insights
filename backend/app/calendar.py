import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import BACKEND_DIR
from .models import EconomicEvent

log = logging.getLogger(__name__)

CALENDAR_SEED_PATH: Path = BACKEND_DIR / "economic_calendar.json"
SEASONALITY_PATH: Path = BACKEND_DIR / "seasonality.json"


def sync_economic_calendar(session: Session, seed_path: Path | None = None) -> tuple[int, int]:
    """Idempotently upsert scheduled economic events by (event_date, title, country)."""
    path = seed_path or CALENDAR_SEED_PATH
    if not path.exists():
        log.warning("Economic calendar seed not found at %s; skipping", path)
        return (0, 0)

    raw_items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        log.warning("Expected JSON list in economic calendar seed %s", path)
        return (0, 0)

    existing_map = {
        (row.event_date, row.title, row.country): row
        for row in session.scalars(select(EconomicEvent))
    }
    inserted = 0
    updated = 0

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_date = str(item.get("event_date") or "").strip()
        title = str(item.get("title") or "").strip()
        country = str(item.get("country") or "IN").strip().upper()
        if not raw_date or not title:
            continue
        try:
            event_date = date.fromisoformat(raw_date)
        except ValueError:
            continue

        category = str(item.get("category") or "other").strip().lower()
        importance = str(item.get("importance") or "high").strip().lower()
        source_name = str(item.get("source_name") or "Scheduled Release").strip()
        notes = str(item.get("notes") or "").strip()

        key = (event_date, title, country)
        existing = existing_map.get(key)
        if existing is None:
            row = EconomicEvent(
                event_date=event_date,
                country=country,
                category=category,
                title=title,
                importance=importance,
                source_name=source_name,
                notes=notes,
            )
            session.add(row)
            existing_map[key] = row
            inserted += 1
        elif (
            existing.category != category
            or existing.importance != importance
            or existing.source_name != source_name
            or existing.notes != notes
        ):
            existing.category = category
            existing.importance = importance
            existing.source_name = source_name
            existing.notes = notes
            updated += 1

    session.commit()
    return (inserted, updated)


def load_seasonality(seed_path: Path | None = None) -> dict[str, Any]:
    """Load sector seasonality reference grid."""
    path = seed_path or SEASONALITY_PATH
    if not path.exists():
        return {
            "disclaimer": "Historical tendency only — not a forecast",
            "source_name": "",
            "months": [],
            "rows": [],
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {"months": [], "rows": []}
