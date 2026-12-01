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
