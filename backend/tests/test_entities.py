from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.db import Base, make_engine, run_migrations
from app.entities import normalize_company_name, resolve_company, sync_instruments
from app.models import Instrument
from app.taxonomy import normalize_sector


def test_normalize_company_name_strips_suffixes_and_punctuation() -> None:
    assert normalize_company_name("Balrampur Chini Mills Ltd.") == "balrampur chini mills"
    assert normalize_company_name("Dixon Technologies (India) Limited") == "dixon technologies"
    assert normalize_company_name("  HDFC   Bank  Pvt. Ltd. ") == "hdfc bank"


def test_resolve_company_exact_and_aliases() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    balram = Instrument(
        id=1,
        isin="INE119A01028",
        nse_symbol="BALRAMCHIN",
        bse_code="500038",
        company_name="Balrampur Chini Mills Limited",
        canonical_sector="Sugar & Ethanol",
        mcap_tier="small",
        aliases_json='["Balrampur Chini", "BCML"]',
        active=True,
        updated_at=now,
    )
    tata_motors = Instrument(
        id=2,
        isin="INE155A01022",
        nse_symbol="TATAMOTORS",
        bse_code="500570",
        company_name="Tata Motors Limited",
        canonical_sector="Auto",
        mcap_tier="large",
        aliases_json='["Tata Motors"]',
        active=True,
        updated_at=now,
    )
    tata_steel = Instrument(
        id=3,
        isin="INE081A01020",
        nse_symbol="TATASTEEL",
        bse_code="500470",
        company_name="Tata Steel Limited",
        canonical_sector="Metals",
        mcap_tier="large",
        aliases_json='["Tata Steel"]',
        active=True,
        updated_at=now,
    )
    instruments = [balram, tata_motors, tata_steel]

    # Exact symbol, BSE code, ISIN, normalized company name, and alias all resolve identically
    assert resolve_company("BALRAMCHIN", instruments) is balram
    assert resolve_company("balramchin", instruments) is balram
    assert resolve_company("500038", instruments) is balram
    assert resolve_company("ine119a01028", instruments) is balram
    assert resolve_company("balrampur chini", instruments) is balram
    assert resolve_company("Balrampur Chini Mills Ltd.", instruments) is balram
    assert resolve_company("Balrampur Chini Mills", instruments) is balram
    assert resolve_company("BCML", instruments) is balram

    # Ambiguous prefix ("Tata") matches multiple instruments -> must return None
    assert resolve_company("Tata", instruments) is None
    # Unknown company -> must return None (never guess)
    assert resolve_company("Totally Fake Corp", instruments) is None
    assert resolve_company("", instruments) is None


def test_resolve_company_skips_inactive_instruments() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    inactive = Instrument(
        id=1,
        isin="INE000A00001",
        nse_symbol="OLDCO",
        bse_code=None,
        company_name="Old Co Limited",
        canonical_sector="IT",
        mcap_tier="small",
        aliases_json="[]",
        active=False,
        updated_at=now,
    )
    assert resolve_company("OLDCO", [inactive]) is None


def test_sync_instruments_idempotent_and_validates_seed(tmp_path: Path) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        inserted, updated = sync_instruments(session)
        assert inserted >= 25
        assert updated == 0

        # Repeating sync is a no-op
        assert sync_instruments(session) == (0, 0)

        rows = list(session.scalars(select(Instrument)))
        for row in rows:
            if row.canonical_sector is not None:
                assert normalize_sector(row.canonical_sector) == row.canonical_sector

        balram = resolve_company("BALRAMCHIN", rows)
        assert balram is not None
        assert balram.canonical_sector == "Sugar & Ethanol"
        assert resolve_company("Balrampur Chini", rows) is balram

        # Missing custom path degrades gracefully
        assert sync_instruments(session, seed_path=tmp_path / "missing.json") == (0, 0)


def test_instruments_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "instruments.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "instruments" in set(inspector.get_table_names())
    cols = {c["name"] for c in inspector.get_columns("instruments")}
    assert {
        "id",
        "isin",
        "nse_symbol",
        "bse_code",
        "company_name",
        "canonical_sector",
        "mcap_tier",
        "mcap_cr",
        "aliases_json",
        "active",
        "updated_at",
    }.issubset(cols)
