import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_session
from .models import AgentRun, Article, DependencyEdge, LlmDeadLetter, Source, Subscription
from .retention_worker import get_table_row_counts, run_compaction
from .subscriptions import validate_subscription_candidate

SessionDep = Annotated[Session, Depends(get_session)]

SubscriptionKind = Literal["rss", "bse_filings", "nse_filings", "x_account", "market_tick"]
RoleTag = Literal["news", "regulator", "exchange", "company_ir", "analyst", "macro"]


def _iso_utc(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value else None


def require_admin(
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    """Fail-closed admin guard using MI_ADMIN_TOKEN or explicit dev opt-in."""
    expected = (settings.admin_token or "").strip()
    if expected:
        if not x_admin_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing X-Admin-Token header",
            )
        if not secrets.compare_digest(x_admin_token, expected):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid admin token",
            )
        return
    if settings.allow_insecure_admin:
        return
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Admin disabled until MI_ADMIN_TOKEN set",
    )


router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    name: str
    identifier: str
    category: str
    role_tag: str
    poll_interval_sec: int
    enabled: bool
    added_by: str
    etag: str | None
    last_modified: str | None
    last_fetched_at: datetime | None
    last_status: str | None
    last_latency_ms: int | None
    consecutive_failures: int
    items_24h: int
    created_at: datetime

    @field_serializer("last_fetched_at", "created_at")
    def _ser_dt(self, value: datetime | None) -> str | None:
        return _iso_utc(value)


class SubscriptionValidateIn(BaseModel):
    kind: SubscriptionKind = "rss"
    identifier: str = Field(min_length=1, max_length=1000)


class SubscriptionValidateOut(BaseModel):
    ok: bool
    status_code: int | None = None
    sample_titles: list[str] = Field(default_factory=list)
    error: str | None = None


class SubscriptionCreateIn(BaseModel):
    kind: SubscriptionKind = "rss"
    name: str = Field(min_length=1, max_length=200)
    identifier: str = Field(min_length=1, max_length=1000)
    category: str = Field(default="news", min_length=1, max_length=50)
    role_tag: RoleTag = "news"
    poll_interval_sec: int = Field(default=900, ge=60, le=86400)
    enabled: bool = True


class SubscriptionPatchIn(BaseModel):
    enabled: bool | None = None
    poll_interval_sec: int | None = Field(default=None, ge=60, le=86400)


@router.get("/subscriptions", response_model=list[SubscriptionOut])
def list_subscriptions(
    session: SessionDep,
    kind: str | None = None,
) -> list[Subscription]:
    stmt = select(Subscription)
    if kind:
        stmt = stmt.where(Subscription.kind == kind)
    stmt = stmt.order_by(Subscription.kind, Subscription.name, Subscription.id)
    return list(session.scalars(stmt))


@router.post("/subscriptions/validate", response_model=SubscriptionValidateOut)
def validate_subscription(payload: SubscriptionValidateIn) -> SubscriptionValidateOut:
    result = validate_subscription_candidate(payload.kind, payload.identifier)
    return SubscriptionValidateOut(**result)


@router.post(
    "/subscriptions",
    response_model=SubscriptionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_subscription(
    payload: SubscriptionCreateIn,
    session: SessionDep,
) -> Subscription:
    clean_identifier = payload.identifier.strip()
    clean_name = payload.name.strip()
    clean_category = payload.category.strip()
    if not clean_identifier or not clean_name or not clean_category:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="name, identifier, and category cannot be blank",
        )

    existing = session.scalar(
        select(Subscription).where(
            Subscription.kind == payload.kind,
            Subscription.identifier == clean_identifier,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Subscription already exists for this kind and identifier",
        )

    if payload.kind == "rss":
        validation = validate_subscription_candidate("rss", clean_identifier)
        if not validation["ok"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=validation.get("error") or "RSS feed validation failed",
            )

    now = datetime.now(UTC).replace(tzinfo=None)
    sub = Subscription(
        kind=payload.kind,
        name=clean_name,
        identifier=clean_identifier,
        category=clean_category,
        role_tag=payload.role_tag,
        poll_interval_sec=payload.poll_interval_sec,
        enabled=payload.enabled,
        added_by="admin",
        created_at=now,
    )
    session.add(sub)

    if payload.kind == "rss":
        source = session.scalar(select(Source).where(Source.url == clean_identifier))
        if source is None:
            source = Source(
                name=clean_name,
                url=clean_identifier,
                category=clean_category,
                enabled=payload.enabled,
            )
            session.add(source)
        else:
            source.name = clean_name
            source.category = clean_category
            source.enabled = payload.enabled

    session.commit()
    session.refresh(sub)
    return sub


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionOut)
def update_subscription(
    sub_id: int,
    payload: SubscriptionPatchIn,
    session: SessionDep,
) -> Subscription:
    sub = session.get(Subscription, sub_id)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")

    if payload.enabled is not None:
        sub.enabled = payload.enabled
        if sub.kind == "rss":
            source = session.scalar(select(Source).where(Source.url == sub.identifier))
            if source is not None:
                source.enabled = payload.enabled

    if payload.poll_interval_sec is not None:
        sub.poll_interval_sec = payload.poll_interval_sec

    session.commit()
    session.refresh(sub)
    return sub


@router.delete("/subscriptions/{sub_id}")
def delete_subscription(sub_id: int, session: SessionDep) -> dict[str, object]:
    sub = session.get(Subscription, sub_id)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")
    if sub.added_by != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete seeded subscription; disable it instead",
        )

    if sub.kind == "rss":
        source = session.scalar(select(Source).where(Source.url == sub.identifier))
        if source is not None:
            article_count = (
                session.scalar(select(func.count(Article.id)).where(Article.source_id == source.id))
                or 0
            )
            if article_count == 0:
                session.delete(source)
            else:
                source.enabled = False

    session.delete(sub)
    session.commit()
    return {"deleted": True, "id": sub_id}


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_name: str
    latency_ms: int
    status: str
    tokens_used: int
    created_at: datetime

    @field_serializer("created_at")
    def _ser_created_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


class DeadLetterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_name: str
    ref_type: str
    ref_id: int | None
    prompt_summary: str
    raw_output: str
    error_message: str
    replayed: bool
    created_at: datetime

    @field_serializer("created_at")
    def _ser_created_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


@router.get("/agent-runs", response_model=list[AgentRunOut])
def list_agent_runs(session: SessionDep, limit: int = 50) -> list[AgentRun]:
    stmt = select(AgentRun).order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(limit)
    return list(session.scalars(stmt))


@router.get("/dead-letters", response_model=list[DeadLetterOut])
def list_dead_letters(
    session: SessionDep,
    replayed: bool | None = None,
    limit: int = 50,
) -> list[LlmDeadLetter]:
    stmt = select(LlmDeadLetter)
    if replayed is not None:
        stmt = stmt.where(LlmDeadLetter.replayed.is_(replayed))
    stmt = stmt.order_by(LlmDeadLetter.created_at.desc(), LlmDeadLetter.id.desc()).limit(limit)
    return list(session.scalars(stmt))


@router.post("/dead-letters/{dead_letter_id}/replay", response_model=DeadLetterOut)
def replay_dead_letter(dead_letter_id: int, session: SessionDep) -> LlmDeadLetter:
    row = session.get(LlmDeadLetter, dead_letter_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dead-letter record not found",
        )
    row.replayed = True
    session.commit()
    session.refresh(row)
    return row


class GraphEdgeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    theme_id: int
    role_id: int
    instrument_id: int | None
    exposure_type: str
    evidence_url: str
    evidence_quote: str
    verification_status: str
    created_at: datetime

    @field_serializer("created_at")
    def _ser_created_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


class GraphEdgePatchIn(BaseModel):
    verification_status: Literal["verified", "rejected", "pending_review"]


@router.get("/graph/edges", response_model=list[GraphEdgeOut])
def list_graph_edges(
    session: SessionDep,
    verification_status: str | None = "pending_review",
    limit: int = 50,
) -> list[DependencyEdge]:
    stmt = select(DependencyEdge)
    if verification_status:
        stmt = stmt.where(DependencyEdge.verification_status == verification_status)
    stmt = stmt.order_by(DependencyEdge.created_at.desc(), DependencyEdge.id.desc()).limit(limit)
    return list(session.scalars(stmt))


@router.patch("/graph/edges/{edge_id}", response_model=GraphEdgeOut)
def update_graph_edge(
    edge_id: int,
    payload: GraphEdgePatchIn,
    session: SessionDep,
) -> DependencyEdge:
    edge = session.get(DependencyEdge, edge_id)
    if edge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dependency edge not found",
        )
    edge.verification_status = payload.verification_status
    session.commit()
    session.refresh(edge)
    return edge


@router.get("/retention/stats")
def retention_stats(session: SessionDep) -> dict[str, dict[str, int]]:
    return {"counts": get_table_row_counts(session)}


@router.post("/retention/compact")
def retention_compact(session: SessionDep) -> dict[str, dict[str, int]]:
    compacted = run_compaction(session)
    return {"compacted": compacted, "counts": get_table_row_counts(session)}
