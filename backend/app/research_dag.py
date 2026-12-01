import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ResearchJob, ResearchTask

StepHandler = Callable[[Session, ResearchJob, ResearchTask], dict[str, Any]]


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def create_research_job(
    session: Session,
    *,
    job_type: str,
    theme_slug: str,
    step_names: list[str],
) -> ResearchJob:
    """Create a durable ResearchJob and its ordered ResearchTask subtasks."""
    now = _utcnow()
    job = ResearchJob(
        job_type=job_type,
        theme_slug=theme_slug,
        status="pending",
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    session.flush()

    for idx, name in enumerate(step_names):
        session.add(
            ResearchTask(
                job_id=job.id,
                step_index=idx,
                step_name=name,
                status="pending",
                cursor="",
                checkpoint_json="{}",
                retry_count=0,
                error_message="",
                updated_at=now,
            )
        )
    session.commit()
    session.refresh(job)
    return job


def run_research_job(
    session: Session,
    job_id: int,
    handlers: dict[str, StepHandler],
) -> ResearchJob:
    """Execute or resume a ResearchJob from its first incomplete ResearchTask."""
    job = session.get(ResearchJob, job_id)
    if job is None:
        raise ValueError(f"ResearchJob {job_id} not found")

    tasks = list(
        session.scalars(
            select(ResearchTask)
            .where(ResearchTask.job_id == job.id)
            .order_by(ResearchTask.step_index.asc())
        )
    )

    job.status = "running"
    job.updated_at = _utcnow()
    session.commit()

    for task in tasks:
        if task.status == "completed":
            continue

        handler = handlers.get(task.step_name)
        if handler is None:
            task.status = "failed"
            task.error_message = f"No handler registered for step '{task.step_name}'"
            task.retry_count += 1
            task.updated_at = _utcnow()
            job.status = "failed"
            job.updated_at = _utcnow()
            session.commit()
            return job

        task.status = "running"
        task.updated_at = _utcnow()
        session.commit()

        try:
            checkpoint = handler(session, job, task)
            task.checkpoint_json = json.dumps(checkpoint)
            task.status = "completed"
            task.error_message = ""
            task.updated_at = _utcnow()
            session.commit()
        except Exception as exc:
            session.rollback()
            task_reloaded = session.get(ResearchTask, task.id)
            job_reloaded = session.get(ResearchJob, job.id)
            if task_reloaded is not None:
                task_reloaded.status = "failed"
                task_reloaded.retry_count += 1
                task_reloaded.error_message = str(exc)
                task_reloaded.updated_at = _utcnow()
            if job_reloaded is not None:
                job_reloaded.status = "failed"
                job_reloaded.updated_at = _utcnow()
            session.commit()
            return job_reloaded or job

    job.status = "completed"
    job.updated_at = _utcnow()
    session.commit()
    return job
