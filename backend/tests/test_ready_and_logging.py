from __future__ import annotations

import json
import logging

from fastapi.testclient import TestClient

from app.logging_config import JsonFormatter
from app.main import app


def test_ready_endpoint_and_json_logging() -> None:
    client = TestClient(app)
    res = client.get("/api/ready")
    assert res.status_code == 200
    assert res.json()["status"] == "ready"

    formatter = JsonFormatter()
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    parsed = json.loads(formatter.format(rec))
    assert parsed["level"] == "INFO"
    assert parsed["msg"] == "hello world"
