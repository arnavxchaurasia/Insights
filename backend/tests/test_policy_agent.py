import json
from datetime import date
from pathlib import Path

from sqlalchemy import inspect

from app.ai.policy_agent import extract_policy_signal, parse_policy_response
from app.ai.provider import FakeProvider, LLMProvider
from app.db import make_engine, run_migrations


def test_parse_policy_response_valid_and_invalid() -> None:
    raw = json.dumps(
        {
            "authority": "RBI",
            "action_type": "risk_weight",
            "sectors": ["Banking", "nbfcs", "Unknown"],
            "effective_date": "2026-12-01",
            "summary": "RBI raises risk weights on unsecured retail loans",
            "evidence": "Circular increases risk weight by 25 percentage points",
            "confidence": 0.92,
        }
    )
    res = parse_policy_response(raw)
    assert res is not None
    assert res.authority == "RBI"
    assert res.action_type == "risk_weight"
    assert res.sectors == ["Banking", "Financial Services"]
    assert res.effective_date == date(2026, 12, 1)

    assert (
        parse_policy_response(
            json.dumps(
                {
                    "authority": "RBI",
                    "action_type": "invalid_type",
                    "evidence": "x",
                    "confidence": 0.5,
                }
            )
        )
        is None
    )
    assert (
        parse_policy_response(
            json.dumps(
                {
                    "authority": "SEBI",
                    "action_type": "regulation",
                    "evidence": "",
                    "confidence": 0.5,
                }
            )
        )
        is None
    )


class _FailingProvider(LLMProvider):
    def complete(self, system: str, user: str) -> str:
        raise RuntimeError("boom")


def test_extract_policy_signal_with_fake_and_failing_provider() -> None:
    canned = json.dumps(
        {
            "authority": "Fed",
            "action_type": "rate_decision",
            "sectors": ["IT", "Banking"],
            "effective_date": None,
            "summary": "Fed holds policy rate steady",
            "evidence": "FOMC maintains target range",
            "confidence": 0.95,
        }
    )
    res = extract_policy_signal(FakeProvider(canned), "Fed holds rates steady")
    assert res is not None
    assert res.authority == "Fed"
    assert extract_policy_signal(_FailingProvider(), "Any") is None


def test_policy_signals_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "policy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)
    inspector = inspect(make_engine(db_url))
    assert "policy_signals" in set(inspector.get_table_names())
