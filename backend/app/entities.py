import json
import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import BACKEND_DIR
from .models import Instrument
from .taxonomy import normalize_sector

log = logging.getLogger(__name__)

INSTRUMENTS_SEED_PATH: Path = BACKEND_DIR / "instruments_seed.json"
VALID_MCAP_TIERS = frozenset({"large", "mid", "small", "micro", "unknown"})
_CORP_SUFFIXES = frozenset(
    {"limited", "ltd", "india", "corp", "corporation", "inc", "plc", "private", "pvt"}
)
_PUNCT_RE = re.compile(r"[^\w\s]+")


def normalize_company_name(name: str) -> str:
    """Lowercase, strip punctuation, collapse spaces, and remove trailing corporate suffixes."""
    if not name:
        return ""
    cleaned = _PUNCT_RE.sub(" ", name.lower())
    tokens = cleaned.split()
    while len(tokens) > 1 and tokens[-1] in _CORP_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def _instrument_candidate_names(inst: Instrument) -> list[str]:
    names = [normalize_company_name(inst.company_name)]
    for alias in inst.aliases:
        norm = normalize_company_name(alias)
        if norm:
            names.append(norm)
    return [n for n in names if n]


def resolve_company(query: str, instruments: Sequence[Instrument]) -> Instrument | None:
    """Resolve a ticker, ISIN, BSE code, or company name against known Instruments.

    Returns None on unknown or ambiguous queries; never invents symbols.
    """
    if not query or not query.strip():
        return None

    active_instruments = [inst for inst in instruments if inst.active]
    if not active_instruments:
        return None

    q_raw = query.strip()
    q_upper = q_raw.upper()

    # 1. Exact case-insensitive match on ISIN, NSE symbol, or BSE code.
    for inst in active_instruments:
        if inst.isin.upper() == q_upper:
            return inst
        if inst.nse_symbol and inst.nse_symbol.upper() == q_upper:
            return inst
        if inst.bse_code and inst.bse_code.upper() == q_upper:
            return inst

    # 2. Exact match on normalized company_name or alias.
    q_norm = normalize_company_name(q_raw)
    if not q_norm:
        return None

    exact_matches: list[Instrument] = []
    for inst in active_instruments:
        if q_norm in _instrument_candidate_names(inst):
            exact_matches.append(inst)
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        return None

    # 3. Unambiguous word-boundary match (require >= 3 chars to avoid stray initials).
    if len(q_norm) < 3:
        return None
    pattern = re.compile(rf"\b{re.escape(q_norm)}\b")
    partial_matches: list[Instrument] = []
    for inst in active_instruments:
        if any(pattern.search(cand) for cand in _instrument_candidate_names(inst)):
            partial_matches.append(inst)

    if len(partial_matches) == 1:
        return partial_matches[0]
    return None


def sync_instruments(session: Session, seed_path: Path | None = None) -> tuple[int, int]:
    """Idempotently upsert instruments from seed JSON by ISIN."""
    path = seed_path or INSTRUMENTS_SEED_PATH
    if not path.exists():
        log.warning("Instruments seed file not found at %s; skipping", path)
        return (0, 0)

    raw_items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        log.warning("Expected JSON list in instruments seed file %s", path)
        return (0, 0)

    existing_by_isin = {inst.isin.upper(): inst for inst in session.scalars(select(Instrument))}
    now = datetime.now(UTC).replace(tzinfo=None)
    inserted = 0
    updated = 0

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        isin = str(item.get("isin") or "").strip().upper()
        company_name = str(item.get("company_name") or "").strip()
        if not isin or not company_name:
            continue

        nse_raw = item.get("nse_symbol")
        nse_symbol = str(nse_raw).strip().upper() if nse_raw and str(nse_raw).strip() else None
        bse_raw = item.get("bse_code")
        bse_code = str(bse_raw).strip() if bse_raw and str(bse_raw).strip() else None
        sector_raw = item.get("canonical_sector")
        canonical_sector = (
            normalize_sector(str(sector_raw)) if sector_raw and str(sector_raw).strip() else None
        )
        tier_raw = str(item.get("mcap_tier") or "unknown").strip().lower()
        mcap_tier = tier_raw if tier_raw in VALID_MCAP_TIERS else "unknown"
        mcap_val = item.get("mcap_cr")
        mcap_cr = float(mcap_val) if isinstance(mcap_val, (int, float)) else None
        raw_aliases = item.get("aliases") or []
        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
        aliases_json = json.dumps(aliases)
        active = bool(item.get("active", True))

        existing = existing_by_isin.get(isin)
        if existing is None:
            inst = Instrument(
                isin=isin,
                nse_symbol=nse_symbol,
                bse_code=bse_code,
                company_name=company_name,
                canonical_sector=canonical_sector,
                mcap_tier=mcap_tier,
                mcap_cr=mcap_cr,
                aliases_json=aliases_json,
                active=active,
                updated_at=now,
            )
            session.add(inst)
            existing_by_isin[isin] = inst
            inserted += 1
        elif (
            existing.nse_symbol != nse_symbol
            or existing.bse_code != bse_code
            or existing.company_name != company_name
            or existing.canonical_sector != canonical_sector
            or existing.mcap_tier != mcap_tier
            or existing.mcap_cr != mcap_cr
            or existing.aliases_json != aliases_json
            or existing.active != active
        ):
            existing.nse_symbol = nse_symbol
            existing.bse_code = bse_code
            existing.company_name = company_name
            existing.canonical_sector = canonical_sector
            existing.mcap_tier = mcap_tier
            existing.mcap_cr = mcap_cr
            existing.aliases_json = aliases_json
            existing.active = active
            existing.updated_at = now
            updated += 1

    session.commit()
    return (inserted, updated)


def import_instruments_csv(session: Session, csv_text: str) -> tuple[int, int]:
    """Import NSE/BSE equity-list CSV into instruments idempotently by ISIN."""
    import csv
    import io
    from datetime import UTC, datetime

    from sqlalchemy import select

    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    now = datetime.now(UTC).replace(tzinfo=None)
    inserted = 0
    updated = 0

    for raw_row in reader:
        row = {str(k).strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
        isin = row.get("isin number") or row.get("isin") or ""
        company_name = (
            row.get("name of company") or row.get("company name") or row.get("company_name") or ""
        )
        if not isin or not company_name:
            continue
        nse_symbol = row.get("symbol") or row.get("nse symbol") or row.get("nse_symbol") or None
        bse_code = row.get("bse code") or row.get("bse_code") or None
        sector = row.get("sector") or row.get("canonical_sector") or None
        mcap_raw = row.get("mcap cr") or row.get("mcap_cr") or ""
        mcap_cr: float | None = None
        if mcap_raw:
            try:
                mcap_cr = float(mcap_raw.replace(",", ""))
            except ValueError:
                mcap_cr = None
        mcap_tier = "unknown"
        if mcap_cr is not None:
            if mcap_cr >= 20000:
                mcap_tier = "large"
            elif mcap_cr >= 5000:
                mcap_tier = "mid"
            elif mcap_cr >= 1000:
                mcap_tier = "small"
            else:
                mcap_tier = "micro"

        existing = session.scalar(select(Instrument).where(Instrument.isin == isin))
        if existing is None:
            session.add(
                Instrument(
                    isin=isin,
                    nse_symbol=nse_symbol,
                    bse_code=bse_code,
                    company_name=company_name,
                    canonical_sector=sector,
                    mcap_tier=mcap_tier,
                    mcap_cr=mcap_cr,
                    aliases_json=json.dumps([company_name]),
                    active=True,
                    updated_at=now,
                )
            )
            inserted += 1
        else:
            existing.nse_symbol = nse_symbol or existing.nse_symbol
            existing.bse_code = bse_code or existing.bse_code
            existing.company_name = company_name
            if sector:
                existing.canonical_sector = sector
            if mcap_cr is not None:
                existing.mcap_cr = mcap_cr
                existing.mcap_tier = mcap_tier
            existing.updated_at = now
            updated += 1

    session.commit()
    return (inserted, updated)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    from app.db import SessionLocal

    parser = argparse.ArgumentParser(description="Import NSE/BSE equity-list CSV")
    parser.add_argument("--csv", required=True, help="Path to equity-list CSV file")
    args = parser.parse_args()
    text = Path(args.csv).read_text(encoding="utf-8-sig")
    with SessionLocal() as sess:
        ins, upd = import_instruments_csv(sess, text)
        print(f"Imported instruments: inserted={ins}, updated={upd}")
