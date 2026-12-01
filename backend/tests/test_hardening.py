from __future__ import annotations

import importlib

from fastapi.testclient import TestClient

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
