import json
import logging
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.impact import IMPACT_SYSTEM_PROMPT, parse_impact_response
from app.ai.tagger import TAG_SYSTEM_PROMPT, parse_tag_response
from app.db import Base, get_session
from app.main import app
from app.models import Article, ArticleTag, Source
from app.taxonomy import canonical_sectors, normalize_sector, normalize_sectors


def test_normalize_sector_canonical_and_case_whitespace() -> None:
    assert normalize_sector("IT") == "IT"
    assert normalize_sector("  it  ") == "IT"
    assert normalize_sector("banking") == "Banking"
    assert normalize_sector("OIL   &   GAS") == "Oil & Gas"
    assert normalize_sector("pharma & healthcare") == "Pharma & Healthcare"


def test_normalize_sector_aliases() -> None:
    assert normalize_sector("Information Technology") == "IT"
    assert normalize_sector("tech") == "IT"
    assert normalize_sector("  Tech  ") == "IT"
    assert normalize_sector("autos") == "Auto"
    assert normalize_sector("AUTOMOTIVE") == "Auto"
    assert normalize_sector("pharma") == "Pharma & Healthcare"
    assert normalize_sector("electronics") == "Electronics & EMS"
    assert normalize_sector("nbfcs") == "Financial Services"


def test_normalize_sector_unknown_returns_none() -> None:
    assert normalize_sector("") is None
    assert normalize_sector("   ") is None
    assert normalize_sector("Cryptocurrency") is None
    assert normalize_sector("Space Tourism") is None


def test_canonical_sectors_contains_core_indian_sectors() -> None:
    sectors = canonical_sectors()
    assert "Banking" in sectors
    assert "IT" in sectors
    assert "Electronics & EMS" in sectors


def test_prompts_include_canonical_sectors() -> None:
    for sector in ("Banking", "Electronics & EMS", "Power & Renewables"):
        assert sector in TAG_SYSTEM_PROMPT
        assert sector in IMPACT_SYSTEM_PROMPT


def test_normalize_sectors_dedupes_preserving_order() -> None:
    result = normalize_sectors(
        ["IT", "Information Technology", "autos", "Unknown", "tech", "Auto", "Banking"]
    )
    assert result == ["IT", "Auto", "Banking"]


def test_tagger_normalizes_dedupes_and_logs_unknown(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logging.getLogger("app.ai.tagger"), "disabled", False)
    raw = json.dumps(
        {
            "sector": ["Information Technology", "tech", "IT", "autos", "UnknownSector", "Banking"],
            "event_type": "policy",
            "companies": ["Infosys"],
        }
    )
    with caplog.at_level(logging.WARNING, logger="app.ai.tagger"):
        result = parse_tag_response(raw)
    assert result.sector == ["IT", "Auto", "Banking"]
    assert any("UnknownSector" in rec.message for rec in caplog.records)


def test_impact_normalizes_dedupes_and_logs_unknown(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logging.getLogger("app.ai.impact"), "disabled", False)
    raw = json.dumps(
        {
            "first_order": [
                {"sector": "Information Technology", "direction": "up", "why": "First reason"},
                {"sector": "tech", "direction": "up", "why": "Duplicate IT alias"},
                {"sector": "UnknownSector", "direction": "up", "why": "Should be dropped"},
                {"sector": "autos", "direction": "mixed", "why": "Second distinct sector"},
            ],
            "second_order": [
                {"sector": "electronics", "direction": "up", "why": "EMS demand"},
                {"sector": "Electronics & EMS", "direction": "up", "why": "Duplicate EMS"},
            ],
            "horizon": "1-4q",
            "confidence": 0.85,
            "evidence": "Ministry issues new incentive guidelines",
        }
    )
    with caplog.at_level(logging.WARNING, logger="app.ai.impact"):
        result = parse_impact_response(raw)
    assert result is not None
    assert [item.sector for item in result.first_order] == ["IT", "Auto"]
    assert result.first_order[0].why == "First reason"
    assert [item.sector for item in result.second_order] == ["Electronics & EMS"]
    assert any("UnknownSector" in rec.message for rec in caplog.records)


def test_impact_rejects_when_all_first_order_sectors_unknown() -> None:
    raw = json.dumps(
        {
            "first_order": [
                {"sector": "AlienTech", "direction": "up", "why": "Invalid sector"},
            ],
            "second_order": [],
            "horizon": "immediate",
            "confidence": 0.7,
            "evidence": "Some evidence",
        }
    )
    assert parse_impact_response(raw) is None


def test_articles_sector_filter_normalizes_aliases() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC).replace(tzinfo=None)
    with session_factory() as session:
        src = Source(id=1, name="ET", url="https://et.test/rss", category="news")
        session.add(src)
        session.flush()

        it_art = Article(
            id=1,
            source_id=1,
            url="https://et.test/1",
            url_hash="h1",
            title="Infosys wins cloud deal",
            summary="",
            published_at=now,
            fetched_at=now,
        )
        it_art.tag = ArticleTag(
            event_type="earnings",
            sectors_json=json.dumps(["IT"]),
            companies_json="[]",
            created_at=now,
        )
        bank_art = Article(
            id=2,
            source_id=1,
            url="https://et.test/2",
            url_hash="h2",
            title="HDFC Bank Q3 update",
            summary="",
            published_at=now,
            fetched_at=now,
        )
        bank_art.tag = ArticleTag(
            event_type="earnings",
            sectors_json=json.dumps(["Banking"]),
            companies_json="[]",
            created_at=now,
        )
        session.add_all([it_art, bank_art])
        session.commit()

    def override() -> object:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        for query in ("tech", "information technology"):
            res = client.get("/api/articles", params={"sector": query})
            assert res.status_code == 200
            assert [item["id"] for item in res.json()["items"]] == [1]

            grouped = client.get("/api/articles", params={"sector": query, "group": "true"})
            assert grouped.status_code == 200
            assert [item["id"] for item in grouped.json()["items"]] == [1]
    finally:
        app.dependency_overrides.clear()
