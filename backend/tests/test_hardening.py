from __future__ import annotations

import importlib

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.main import app


def test_security_headers_and_worker_entrypoint() -> None:
    worker = importlib.import_module("app.worker")
    assert hasattr(worker, "main")
    assert hasattr(worker, "run_once")

    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"


def test_worker_run_once_invokes_run_ingest(monkeypatch: MonkeyPatch) -> None:
    worker = importlib.import_module("app.worker")
    called = {"ingest": 0}
    monkeypatch.setattr(worker, "sync_sources", lambda _s: None)
    monkeypatch.setattr(
        worker, "run_ingest", lambda: called.__setitem__("ingest", called["ingest"] + 1)
    )
    worker.run_once()
    assert called["ingest"] == 1


def test_openai_provider_429_retry() -> None:
    import httpx

    from app.ai.provider import OpenAICompatibleProvider

    attempts = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"ok": true}'}}]},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        prov = OpenAICompatibleProvider(
            base_url="https://api.example.com/v1",
            model="test-model",
            api_key="test-key",
            client=client,
        )
        out = prov.complete("sys", "user")
        assert '"ok": true' in out
        assert attempts["n"] == 2
