from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_session
from app.main import app
from app.models import AgentRun, LlmDeadLetter, ResearchJob, ResearchTask
from app.retention_worker import run_compaction


def test_run_compaction_prunes_expired_rows_and_preserves_recent() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    old_15d = now - timedelta(days=15)
    old_31d = now - timedelta(days=31)

    with Session(engine) as session:
        job = ResearchJob(
            job_type="dependency_discovery",
            theme_slug="smart_meters",
            status="completed",
            created_at=old_15d,
            updated_at=old_15d,
        )
        session.add(job)
        session.flush()

        session.add_all(
            [
                ResearchTask(
                    job_id=job.id,
                    step_index=0,
                    step_name="old_step",
                    status="completed",
                    checkpoint_json='{"big": "scratchpad"}',
                    updated_at=old_15d,
                ),
                ResearchTask(
                    job_id=job.id,
                    step_index=1,
                    step_name="recent_step",
                    status="completed",
                    checkpoint_json='{"keep": true}',
                    updated_at=now - timedelta(days=2),
                ),
                LlmDeadLetter(
                    agent_name="demand_radar",
                    raw_output="bad",
                    error_message="err",
                    created_at=old_31d,
                ),
                LlmDeadLetter(
                    agent_name="demand_radar",
                    raw_output="recent",
                    error_message="err",
                    created_at=now - timedelta(days=5),
                ),
                AgentRun(
                    agent_name="demand_radar",
                    latency_ms=100,
                    status="ok",
                    tokens_used=50,
                    created_at=old_31d,
                ),
            ]
        )
        session.commit()

        result = run_compaction(session, now=now)
        assert result == {
            "research_tasks_compacted": 1,
            "dead_letters_deleted": 1,
            "agent_runs_deleted": 1,
        }

        tasks = list(session.scalars(select(ResearchTask).order_by(ResearchTask.step_index)))
        assert tasks[0].checkpoint_json == "{}"
        assert tasks[1].checkpoint_json == '{"keep": true}'
        assert len(list(session.scalars(select(LlmDeadLetter)))) == 1
        assert len(list(session.scalars(select(AgentRun)))) == 0


def test_admin_retention_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_token", "tok")
    headers = {"X-Admin-Token": "tok"}

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def override() -> Iterator[Session]:
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    client = TestClient(app)
    try:
        stats = client.get("/api/admin/retention/stats", headers=headers)
        assert stats.status_code == 200
        assert "articles" in stats.json()["counts"]

        compact = client.post("/api/admin/retention/compact", headers=headers)
        assert compact.status_code == 200
        assert "compacted" in compact.json()
    finally:
        app.dependency_overrides.clear()
