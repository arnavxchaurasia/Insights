from __future__ import annotations

import json

import httpx

from app.ai.agentic_analyst import run_agentic_theme_brief
from app.ai.provider import OpenAICompatibleProvider
from app.db import SessionLocal, engine
from app.models import Base


def test_agentic_analyst_tool_loop_and_max_steps_cap() -> None:
    Base.metadata.create_all(bind=engine)
    turn = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_recent_signals",
                                            "arguments": '{"theme": "Solar"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "theme": "Solar",
                                    "summary": "Grounded solar brief",
                                    "verified_tickers": [],
                                    "key_filings": [],
                                    "disclaimer": "Informational only — not investment advice.",
                                }
                            ),
                        }
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        prov = OpenAICompatibleProvider(
            base_url="https://api.example.com/v1",
            model="test-model",
            api_key="test-key",
            client=client,
        )
        with SessionLocal() as session:
            brief = run_agentic_theme_brief(session, prov, "Solar", max_steps=4)
            assert brief["theme"] == "Solar"
            assert brief["summary"] == "Grounded solar brief"
            assert turn["n"] == 2
