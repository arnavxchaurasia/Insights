from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import AgentRun, Article, ExchangeFiling, LlmDeadLetter, ResearchTask


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def get_table_row_counts(session: Session) -> dict[str, int]:
    """Return row counts for key operational and retention-managed tables."""
    return {
        "articles": int(session.scalar(select(func.count(Article.id))) or 0),
        "exchange_filings": int(session.scalar(select(func.count(ExchangeFiling.id))) or 0),
        "research_tasks": int(session.scalar(select(func.count(ResearchTask.id))) or 0),
        "llm_dead_letters": int(session.scalar(select(func.count(LlmDeadLetter.id))) or 0),
        "agent_runs": int(session.scalar(select(func.count(AgentRun.id))) or 0),
    }


def run_compaction(
    session: Session,
    *,
    research_task_ttl_days: int = 14,
    dead_letter_ttl_days: int = 30,
    agent_run_ttl_days: int = 30,
    now: datetime | None = None,
) -> dict[str, int]:
    """Compact expired scratchpads and prune old telemetry rows by TTL."""
    ts = now or _utcnow()

    task_cutoff = ts - timedelta(days=research_task_ttl_days)
    old_tasks = list(
        session.scalars(
            select(ResearchTask).where(
                ResearchTask.status == "completed",
                ResearchTask.updated_at < task_cutoff,
                ResearchTask.checkpoint_json != "{}",
            )
        )
    )
    for task in old_tasks:
        task.checkpoint_json = "{}"

    dl_cutoff = ts - timedelta(days=dead_letter_ttl_days)
    dl_res = session.execute(delete(LlmDeadLetter).where(LlmDeadLetter.created_at < dl_cutoff))

    run_cutoff = ts - timedelta(days=agent_run_ttl_days)
    run_res = session.execute(delete(AgentRun).where(AgentRun.created_at < run_cutoff))

    session.commit()
    return {
        "research_tasks_compacted": len(old_tasks),
        "dead_letters_deleted": int(getattr(dl_res, "rowcount", 0) or 0),
        "agent_runs_deleted": int(getattr(run_res, "rowcount", 0) or 0),
    }
