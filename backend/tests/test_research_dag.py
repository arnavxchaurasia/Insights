import json
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.db import Base, make_engine, run_migrations
from app.models import ResearchJob, ResearchTask
from app.research_dag import create_research_job, run_research_job


def test_research_dag_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "dag.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    tables = set(inspect(make_engine(db_url)).get_table_names())
    assert {"research_jobs", "research_tasks"}.issubset(tables)


def test_research_dag_resumes_from_last_completed_step() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    executed: list[str] = []
    should_fail = True

    def step_decompose(session: Session, job: ResearchJob, task: ResearchTask) -> dict[str, Any]:
        executed.append("decompose")
        return {"roles": ["OEM", "EPC"]}

    def step_query(session: Session, job: ResearchJob, task: ResearchTask) -> dict[str, Any]:
        executed.append("query")
        if should_fail:
            raise RuntimeError("transient db timeout")
        return {"candidates": ["SIEMENS"]}

    def step_persist(session: Session, job: ResearchJob, task: ResearchTask) -> dict[str, Any]:
        executed.append("persist")
        return {"edges_created": 1}

    handlers = {
        "decompose": step_decompose,
        "query": step_query,
        "persist": step_persist,
    }

    with Session(engine) as session:
        job = create_research_job(
            session,
            job_type="dependency_discovery",
            theme_slug="smart_meters",
            step_names=["decompose", "query", "persist"],
        )

        # First run: decompose succeeds, query fails
        failed_job = run_research_job(session, job.id, handlers)
        assert failed_job.status == "failed"
        assert executed == ["decompose", "query"]

        tasks = list(
            session.scalars(
                select(ResearchTask)
                .where(ResearchTask.job_id == job.id)
                .order_by(ResearchTask.step_index)
            )
        )
        assert tasks[0].status == "completed"
        assert json.loads(tasks[0].checkpoint_json) == {"roles": ["OEM", "EPC"]}
        assert tasks[1].status == "failed"
        assert tasks[1].retry_count == 1
        assert tasks[2].status == "pending"

        # Second run: resumes at 'query' without re-running 'decompose'
        should_fail = False
        resumed_job = run_research_job(session, job.id, handlers)
        assert resumed_job.status == "completed"
        assert executed == ["decompose", "query", "query", "persist"]
