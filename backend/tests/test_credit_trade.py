import json
from pathlib import Path

from sqlalchemy import inspect

from app.ai.credit_trade import extract_credit_trade_signal, parse_credit_trade_response
from app.ai.provider import FakeProvider, LLMProvider
from app.db import make_engine, run_migrations


def test_parse_credit_trade_response_valid_and_invalid() -> None:
    raw = json.dumps(
        {
            "signal_type": "anti_dumping",
            "agency_or_authority": "DGTR",
            "entity_or_sector": "Chemicals",
            "direction": "up",
            "evidence": "DGTR recommends anti-dumping duty on imported PVC",
            "confidence": 0.9,
        }
    )
    res = parse_credit_trade_response(raw)
    assert res is not None
    assert res.signal_type == "anti_dumping"
    assert res.agency_or_authority == "DGTR"

    assert (
        parse_credit_trade_response(
            json.dumps(
                {
                    "signal_type": "unknown",
                    "evidence": "x",
                    "confidence": 0.5,
                }
            )
        )
        is None
    )
    assert (
        parse_credit_trade_response(
            json.dumps(
                {
                    "signal_type": "rating_downgrade",
                    "evidence": "",
                    "confidence": 0.8,
                }
            )
        )
        is None
    )


class _FailingProvider(LLMProvider):
    def complete(self, system: str, user: str) -> str:
        raise RuntimeError("boom")


def test_extract_credit_trade_signal_with_fake_and_failing_provider() -> None:
    canned = json.dumps(
        {
            "signal_type": "rating_upgrade",
            "agency_or_authority": "CRISIL",
            "entity_or_sector": "Tata Power",
            "direction": "up",
            "evidence": "CRISIL upgrades long-term rating to AA+",
            "confidence": 0.93,
        }
    )
    res = extract_credit_trade_signal(FakeProvider(canned), "CRISIL upgrades Tata Power")
    assert res is not None
    assert res.signal_type == "rating_upgrade"
    assert extract_credit_trade_signal(_FailingProvider(), "Any") is None


def test_credit_trade_signals_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "credit_trade.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)
    inspector = inspect(make_engine(db_url))
    assert "credit_trade_signals" in set(inspector.get_table_names())
