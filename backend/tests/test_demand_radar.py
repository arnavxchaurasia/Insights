import json
from pathlib import Path

from sqlalchemy import inspect

from app.ai.demand_radar import extract_demand_signal, parse_demand_response
from app.ai.provider import FakeProvider, LLMProvider
from app.db import make_engine, run_migrations


def test_parse_demand_response_valid_and_invalid() -> None:
    raw = json.dumps(
        {
            "trigger_type": "pli_subsidy",
            "theme": "electronics_ems",
            "direction": "up",
            "magnitude": "Rs 5,000 cr",
            "horizon": "1-4q",
            "evidence": "Cabinet approves additional PLI outlay",
            "confidence": 0.88,
        }
    )
    res = parse_demand_response(f"```json\n{raw}\n```")
    assert res is not None
    assert res.trigger_type == "pli_subsidy"
    assert res.theme == "electronics_ems"
    assert res.confidence == 0.88

    assert parse_demand_response("not json") is None
    assert (
        parse_demand_response(
            json.dumps(
                {
                    "trigger_type": "invalid_trigger",
                    "theme": "x",
                    "evidence": "y",
                    "confidence": 0.5,
                }
            )
        )
        is None
    )
    assert (
        parse_demand_response(
            json.dumps(
                {
                    "trigger_type": "govt_order",
                    "theme": "rail_kavach",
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


def test_extract_demand_signal_with_fake_and_failing_provider() -> None:
    canned = json.dumps(
        {
            "trigger_type": "govt_order",
            "theme": "smart_meters",
            "direction": "up",
            "magnitude": "10 lakh meters",
            "horizon": "multi-year",
            "evidence": "State utility awards smart meter tender",
            "confidence": 0.9,
        }
    )
    res = extract_demand_signal(FakeProvider(canned), "Utility awards smart meter order")
    assert res is not None
    assert res.theme == "smart_meters"

    assert extract_demand_signal(_FailingProvider(), "Any title") is None


def test_demand_signals_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "demand.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)
    inspector = inspect(make_engine(db_url))
    assert "demand_signals" in set(inspector.get_table_names())
