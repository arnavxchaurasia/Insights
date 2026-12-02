import asyncio
import json
import logging
import os
import time as _time_mod
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time
from typing import Annotated, Any

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session, joinedload

from .admin import require_admin
from .admin import router as admin_router
from .calendar import load_seasonality, sync_economic_calendar
from .config import settings
from .db import SessionLocal, get_session, run_migrations
from .entities import sync_instruments
from .filings import sync_filings
from .flows import FlowsResponse, build_flows_response, sync_flows
from .ingest import run_ingest, sync_sources
from .models import (
    Article,
    ArticleImpact,
    ArticleTag,
    CorporateAction,
    EconomicEvent,
    ExchangeFiling,
    InsiderActivity,
    InstitutionalFlow,
    Instrument,
    OrderCapexEvent,
    Source,
)
from .taxonomy import normalize_sector

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")


def _run_filings_sync() -> None:
    with SessionLocal() as session:
        sync_filings(session)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    run_migrations()
    with SessionLocal() as session:
        sync_sources(session)
        try:
            sync_instruments(session)
        except Exception as exc:
            log.warning("Startup instruments sync failed: %s", exc)
        try:
            sync_economic_calendar(session)
        except Exception as exc:
            log.warning("Startup economic calendar sync failed: %s", exc)
        if settings.flows_sync_on_startup:
            try:
                sync_flows(session)
            except Exception as exc:
                log.warning("Startup flows sync failed: %s", exc)
    scheduler = None
    if settings.run_scheduler:
        scheduler = BackgroundScheduler(timezone="UTC")
        scheduler.add_job(
            run_ingest,
            "interval",
            minutes=settings.ingest_interval_minutes,
            next_run_time=datetime.now(UTC),
            max_instances=1,
            coalesce=True,
        )
        if settings.filings_provider != "fake":
            scheduler.add_job(
                _run_filings_sync,
                "interval",
                minutes=settings.ingest_interval_minutes,
                next_run_time=datetime.now(UTC),
                max_instances=1,
                coalesce=True,
            )
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Market Intel API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
)
app.include_router(admin_router)

_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


@app.middleware("http")
async def security_and_rate_limit_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Attach security headers and enforce per-IP rate limiting (H6, H7)."""
    path = request.url.path
    if path not in ("/api/health", "/api/stream"):
        limit = int(os.environ.get("MI_RATE_LIMIT_PER_MIN", "120"))
        if limit > 0:
            ip = request.client.host if request.client else "unknown"
            now_s = _time_mod.monotonic()
            bucket = [t for t in _RATE_BUCKETS[ip] if now_s - t < 60.0]
            if len(bucket) >= limit:
                _RATE_BUCKETS[ip] = bucket
                return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})
            bucket.append(now_s)
            _RATE_BUCKETS[ip] = bucket

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response


SessionDep = Annotated[Session, Depends(get_session)]


def _iso_utc(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value else None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str
    enabled: bool
    last_fetched_at: datetime | None
    last_status: str | None

    @field_serializer("last_fetched_at")
    def _ser(self, value: datetime | None) -> str | None:
        return _iso_utc(value)


class ArticleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    summary: str
    url: str
    published_at: datetime
    source: SourceOut
    cluster_id: str | None = None
    also_covered_by: int = 0
    event_type: str | None = None
    sectors: list[str] = Field(default_factory=list)
    has_impact: bool = False

    @field_serializer("published_at")
    def _ser(self, value: datetime) -> str | None:
        return _iso_utc(value)


class SectorImpactOut(BaseModel):
    sector: str
    direction: str
    why: str


class ImpactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    article_id: int
    first_order: list[SectorImpactOut]
    second_order: list[SectorImpactOut]
    horizon: str
    confidence: float
    evidence: str
    created_at: datetime

    @field_serializer("created_at")
    def _ser(self, value: datetime) -> str | None:
        return _iso_utc(value)


class ArticlePage(BaseModel):
    items: list[ArticleOut]
    has_more: bool


def _to_article_out(article: Article, also_covered_by: int = 0) -> ArticleOut:
    out = ArticleOut.model_validate(article)
    out.also_covered_by = max(0, also_covered_by)
    if article.tag is not None:
        out.event_type = article.tag.event_type
        out.sectors = article.tag.sectors
    out.has_impact = getattr(article, "impact", None) is not None
    return out


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/sources")
def list_sources(session: SessionDep) -> list[SourceOut]:
    return list(session.scalars(select(Source).order_by(Source.category, Source.name)))


@app.get("/api/articles")
def list_articles(
    session: SessionDep,
    category: str | None = None,
    source_id: int | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    event_type: Annotated[str | None, Query(max_length=50)] = None,
    sector: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    group: bool = False,
) -> ArticlePage:
    normalized_sector = (normalize_sector(sector) or sector.strip()) if sector else ""
    if group:
        group_key = func.coalesce(Article.cluster_id, cast(Article.id, String))
        sub = select(
            Article.id.label("article_id"),
            func.count().over(partition_by=group_key).label("cnt"),
            func.row_number()
            .over(
                partition_by=group_key,
                order_by=(Article.published_at.desc(), Article.id.desc()),
            )
            .label("rn"),
        )
        if category:
            sub = sub.join(Article.source).where(Source.category == category)
        if source_id:
            sub = sub.where(Article.source_id == source_id)
        if q and q.strip():
            sub = sub.where(Article.title.icontains(q.strip(), autoescape=True))
        if event_type or normalized_sector:
            sub = sub.join(ArticleTag, ArticleTag.article_id == Article.id)
            if event_type:
                sub = sub.where(ArticleTag.event_type == event_type)
            if normalized_sector:
                sub = sub.where(ArticleTag.sectors_json.like(f'%"{normalized_sector}"%'))

        subq = sub.subquery()
        stmt = (
            select(Article, subq.c.cnt)
            .join(subq, Article.id == subq.c.article_id)
            .options(
                joinedload(Article.source),
                joinedload(Article.tag),
                joinedload(Article.impact),
            )
            .where(subq.c.rn == 1)
            .order_by(Article.published_at.desc(), Article.id.desc())
            .limit(limit + 1)
            .offset(offset)
        )
        rows = session.execute(stmt).all()
        items = [_to_article_out(art, cnt - 1) for art, cnt in rows[:limit]]
        return ArticlePage(items=items, has_more=len(rows) > limit)

    stmt = select(Article).options(
        joinedload(Article.source),
        joinedload(Article.tag),
        joinedload(Article.impact),
    )
    if category:
        stmt = stmt.join(Article.source).where(Source.category == category)
    if source_id:
        stmt = stmt.where(Article.source_id == source_id)
    if q and q.strip():
        stmt = stmt.where(Article.title.icontains(q.strip(), autoescape=True))
    if event_type or normalized_sector:
        stmt = stmt.join(ArticleTag, ArticleTag.article_id == Article.id)
        if event_type:
            stmt = stmt.where(ArticleTag.event_type == event_type)
        if normalized_sector:
            stmt = stmt.where(ArticleTag.sectors_json.like(f'%"{normalized_sector}"%'))
    stmt = (
        stmt.order_by(Article.published_at.desc(), Article.id.desc())
        .limit(limit + 1)
        .offset(offset)
    )
    article_rows = list(session.scalars(stmt))
    items = [_to_article_out(a) for a in article_rows[:limit]]
    return ArticlePage(items=items, has_more=len(article_rows) > limit)


@app.get("/api/impacts", response_model=ImpactOut)
def get_impact(
    session: SessionDep,
    article_id: Annotated[int, Query(description="ID of the article")],
) -> ImpactOut:
    impact = session.scalar(select(ArticleImpact).where(ArticleImpact.article_id == article_id))
    if not impact:
        raise HTTPException(status_code=404, detail="Impact record not found")
    return ImpactOut(
        id=impact.id,
        article_id=impact.article_id,
        first_order=[SectorImpactOut(**item) for item in impact.first_order],
        second_order=[SectorImpactOut(**item) for item in impact.second_order],
        horizon=impact.horizon,
        confidence=impact.confidence,
        evidence=impact.evidence,
        created_at=impact.created_at,
    )


@app.get("/api/flows", response_model=FlowsResponse)
def get_flows(
    session: SessionDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    segment: Annotated[str, Query(max_length=30)] = "cash",
) -> FlowsResponse:
    clean_segment = segment.strip().lower() or "cash"
    recent_dates = list(
        session.scalars(
            select(InstitutionalFlow.trade_date)
            .where(InstitutionalFlow.segment == clean_segment)
            .distinct()
            .order_by(InstitutionalFlow.trade_date.desc())
            .limit(days)
        )
    )
    if not recent_dates:
        return build_flows_response([], segment=clean_segment)

    rows = list(
        session.scalars(
            select(InstitutionalFlow)
            .where(
                InstitutionalFlow.segment == clean_segment,
                InstitutionalFlow.trade_date.in_(recent_dates),
            )
            .order_by(InstitutionalFlow.trade_date.desc(), InstitutionalFlow.investor_type)
        )
    )
    return build_flows_response(list(rows), segment=clean_segment)


class FilingInstrumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    nse_symbol: str | None
    bse_code: str | None
    company_name: str
    mcap_tier: str


class FilingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exchange: str
    external_id: str
    symbol_raw: str
    company_raw: str
    headline: str
    category: str
    attachment_url: str
    filed_at: datetime
    instrument: FilingInstrumentOut | None = None

    @field_serializer("filed_at")
    def _ser_filed_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


@app.get("/api/filings", response_model=list[FilingOut])
def list_filings(
    session: SessionDep,
    category: Annotated[str | None, Query(max_length=40)] = None,
    symbol: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ExchangeFiling]:
    stmt = select(ExchangeFiling).options(joinedload(ExchangeFiling.instrument))
    if category and category.strip():
        stmt = stmt.where(ExchangeFiling.category == category.strip().lower())
    if symbol and symbol.strip():
        clean_sym = symbol.strip().upper()
        stmt = stmt.outerjoin(ExchangeFiling.instrument).where(
            or_(
                func.upper(ExchangeFiling.symbol_raw) == clean_sym,
                func.upper(Instrument.nse_symbol) == clean_sym,
                func.upper(Instrument.bse_code) == clean_sym,
            )
        )
    stmt = (
        stmt.order_by(ExchangeFiling.filed_at.desc(), ExchangeFiling.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(stmt))


class EconomicEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_date: date
    country: str
    category: str
    title: str
    importance: str
    source_name: str
    notes: str


class EconomicEventsResponse(BaseModel):
    events: list[EconomicEventOut]
    seasonality: dict[str, Any]


@app.get("/api/economic-events", response_model=EconomicEventsResponse)
def list_economic_events(
    session: SessionDep,
    country: Annotated[str | None, Query(max_length=20)] = None,
    category: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EconomicEventsResponse:
    stmt = select(EconomicEvent)
    if country and country.strip():
        stmt = stmt.where(EconomicEvent.country == country.strip().upper())
    if category and category.strip():
        stmt = stmt.where(EconomicEvent.category == category.strip().lower())
    stmt = stmt.order_by(EconomicEvent.event_date.asc(), EconomicEvent.id.asc()).limit(limit)
    events = [EconomicEventOut.model_validate(e) for e in session.scalars(stmt)]
    return EconomicEventsResponse(events=events, seasonality=load_seasonality())


class CorporateActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action_type: str
    amount_or_ratio: str
    ex_date: date | None
    record_date: date | None
    headline: str
    source_url: str
    created_at: datetime
    instrument: FilingInstrumentOut | None = None

    @field_serializer("created_at")
    def _ser_created_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


@app.get("/api/actions", response_model=list[CorporateActionOut])
def list_corporate_actions(
    session: SessionDep,
    action_type: Annotated[str | None, Query(max_length=30)] = None,
    symbol: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CorporateAction]:
    stmt = select(CorporateAction).options(joinedload(CorporateAction.instrument))
    if action_type and action_type.strip():
        stmt = stmt.where(CorporateAction.action_type == action_type.strip().lower())
    if symbol and symbol.strip():
        clean_sym = symbol.strip().upper()
        stmt = stmt.join(CorporateAction.instrument).where(
            or_(
                func.upper(Instrument.nse_symbol) == clean_sym,
                func.upper(Instrument.bse_code) == clean_sym,
            )
        )
    stmt = stmt.order_by(CorporateAction.id.desc()).limit(limit).offset(offset)
    return list(session.scalars(stmt))


class OrderCapexOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_kind: str
    value_cr: float | None
    materiality_pct: float | None
    material_order: bool
    headline: str
    source_url: str
    created_at: datetime
    instrument: FilingInstrumentOut | None = None

    @field_serializer("created_at")
    def _ser_created_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


@app.get("/api/order-capex", response_model=list[OrderCapexOut])
def list_order_capex(
    session: SessionDep,
    material_only: bool = False,
    symbol: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderCapexEvent]:
    stmt = select(OrderCapexEvent).options(joinedload(OrderCapexEvent.instrument))
    if material_only:
        stmt = stmt.where(OrderCapexEvent.material_order.is_(True))
    if symbol and symbol.strip():
        clean_sym = symbol.strip().upper()
        stmt = stmt.join(OrderCapexEvent.instrument).where(
            or_(
                func.upper(Instrument.nse_symbol) == clean_sym,
                func.upper(Instrument.bse_code) == clean_sym,
            )
        )
    stmt = stmt.order_by(OrderCapexEvent.id.desc()).limit(limit).offset(offset)
    return list(session.scalars(stmt))


class InsiderActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    activity_type: str
    party_name: str
    value_cr: float | None
    disclosed_at: datetime
    headline: str
    source_url: str
    instrument: FilingInstrumentOut | None = None

    @field_serializer("disclosed_at")
    def _ser_disclosed_at(self, value: datetime) -> str | None:
        return _iso_utc(value)


@app.get("/api/insider-activity", response_model=list[InsiderActivityOut])
def list_insider_activity(
    session: SessionDep,
    activity_type: Annotated[str | None, Query(max_length=30)] = None,
    symbol: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[InsiderActivity]:
    stmt = select(InsiderActivity).options(joinedload(InsiderActivity.instrument))
    if activity_type and activity_type.strip():
        stmt = stmt.where(InsiderActivity.activity_type == activity_type.strip().lower())
    if symbol and symbol.strip():
        clean_sym = symbol.strip().upper()
        stmt = stmt.join(InsiderActivity.instrument).where(
            or_(
                func.upper(Instrument.nse_symbol) == clean_sym,
                func.upper(Instrument.bse_code) == clean_sym,
            )
        )
    stmt = stmt.order_by(InsiderActivity.disclosed_at.desc(), InsiderActivity.id.desc())
    stmt = stmt.limit(limit).offset(offset)
    return list(session.scalars(stmt))


def _load_impacts_in_range(
    session: Session,
    from_date: date | None,
    to_date: date | None,
) -> list[ArticleImpact]:
    stmt = select(ArticleImpact).options(
        joinedload(ArticleImpact.article).joinedload(Article.source)
    )
    if from_date is not None:
        stmt = stmt.where(ArticleImpact.created_at >= datetime.combine(from_date, time.min))
    if to_date is not None:
        stmt = stmt.where(ArticleImpact.created_at <= datetime.combine(to_date, time.max))
    return list(session.scalars(stmt.order_by(ArticleImpact.created_at.desc())))


@app.get("/api/impact-summary")
def get_impact_summary(
    session: SessionDep,
    from_date: Annotated[date | None, Query(alias="from")] = None,
    to_date: Annotated[date | None, Query(alias="to")] = None,
    sector: Annotated[str | None, Query(max_length=80)] = None,
) -> dict[str, Any]:
    target_sector = (normalize_sector(sector) or sector.strip()) if sector else ""
    impacts = _load_impacts_in_range(session, from_date, to_date)

    buckets: dict[str, dict[str, Any]] = {}
    for imp in impacts:
        art_url = imp.article.url if imp.article is not None else ""
        for order_num, items in ((1, imp.first_order), (2, imp.second_order)):
            for item in items:
                sec = str(item.get("sector") or "").strip()
                if not sec:
                    continue
                if target_sector and sec != target_sector:
                    continue
                b = buckets.setdefault(
                    sec,
                    {
                        "sector": sec,
                        "up_count": 0,
                        "down_count": 0,
                        "mixed_count": 0,
                        "first_order_count": 0,
                        "second_order_count": 0,
                        "conf_sum": 0.0,
                        "total_mentions": 0,
                        "source_urls": [],
                    },
                )
                direction = str(item.get("direction") or "mixed").lower()
                if direction == "up":
                    b["up_count"] += 1
                elif direction == "down":
                    b["down_count"] += 1
                else:
                    b["mixed_count"] += 1
                if order_num == 1:
                    b["first_order_count"] += 1
                else:
                    b["second_order_count"] += 1
                b["conf_sum"] += float(imp.confidence)
                b["total_mentions"] += 1
                if art_url and art_url not in b["source_urls"]:
                    b["source_urls"].append(art_url)

    sectors_out: list[dict[str, Any]] = []
    for b in buckets.values():
        total = b["total_mentions"]
        sectors_out.append(
            {
                "sector": b["sector"],
                "up_count": b["up_count"],
                "down_count": b["down_count"],
                "mixed_count": b["mixed_count"],
                "first_order_count": b["first_order_count"],
                "second_order_count": b["second_order_count"],
                "total_mentions": total,
                "avg_confidence": round(b["conf_sum"] / total, 2) if total else 0.0,
                "source_urls": b["source_urls"][:10],
            }
        )
    sectors_out.sort(key=lambda x: (-x["total_mentions"], x["sector"]))
    return {"sectors": sectors_out}


@app.get("/api/impact-graph")
def get_impact_graph(
    session: SessionDep,
    from_date: Annotated[date | None, Query(alias="from")] = None,
    to_date: Annotated[date | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    impacts = _load_impacts_in_range(session, from_date, to_date)
    nodes_map: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for imp in impacts:
        art = imp.article
        art_id = imp.article_id
        art_title = art.title if art is not None else f"Article #{art_id}"
        art_url = art.url if art is not None else ""
        ev_node_id = f"article:{art_id}"
        nodes_map.setdefault(
            ev_node_id,
            {"id": ev_node_id, "label": art_title[:120], "kind": "event", "url": art_url},
        )
        for order_num, items in ((1, imp.first_order), (2, imp.second_order)):
            for item in items:
                sec = str(item.get("sector") or "").strip()
                if not sec:
                    continue
                sec_node_id = f"sector:{sec}"
                nodes_map.setdefault(
                    sec_node_id,
                    {"id": sec_node_id, "label": sec, "kind": "sector"},
                )
                edges.append(
                    {
                        "source": ev_node_id,
                        "target": sec_node_id,
                        "order": order_num,
                        "direction": str(item.get("direction") or "mixed"),
                        "why": str(item.get("why") or ""),
                        "confidence": imp.confidence,
                        "source_url": art_url,
                        "article_id": art_id,
                    }
                )
    return {"nodes": list(nodes_map.values()), "edges": edges}


def _to_notification(article: Article) -> dict:
    return {
        "id": article.id,
        "title": article.title,
        "source": article.source.name,
        "category": article.source.category,
        "url": article.url,
        "published_at": _iso_utc(article.published_at),
    }


def _fetch_notifications(
    session: Session, since_id: int, limit: int, newest_first: bool
) -> list[dict]:
    order = Article.id.desc() if newest_first else Article.id.asc()
    stmt = (
        select(Article)
        .options(joinedload(Article.source))
        .where(Article.id > since_id)
        .order_by(order)
        .limit(limit)
    )
    return [_to_notification(a) for a in session.scalars(stmt)]


def _current_max_id() -> int:
    with SessionLocal() as session:
        return session.scalar(select(func.max(Article.id))) or 0


def _fetch_new(since_id: int) -> list[dict]:
    with SessionLocal() as session:
        return _fetch_notifications(session, since_id, 50, newest_first=False)


_DEFAULT_BELL_CONFIG: dict[str, Any] = {
    "min_significance": 0.6,
    "cooldown_seconds": 300,
}


def _load_bell_config(session: Session) -> dict[str, Any]:
    from app.models import SystemSetting

    row = session.get(SystemSetting, "bell_config")
    if row is None:
        return dict(_DEFAULT_BELL_CONFIG)
    try:
        data = json.loads(row.value_json or "{}")
        return {
            "min_significance": float(data.get("min_significance", 0.6)),
            "cooldown_seconds": int(data.get("cooldown_seconds", 300)),
        }
    except Exception:
        return dict(_DEFAULT_BELL_CONFIG)


def _save_bell_config(session: Session, cfg: dict[str, Any]) -> dict[str, Any]:
    from app.models import SystemSetting

    now = datetime.now(UTC).replace(tzinfo=None)
    row = session.get(SystemSetting, "bell_config")
    if row is None:
        row = SystemSetting(key="bell_config", value_json=json.dumps(cfg), updated_at=now)
        session.add(row)
    else:
        row.value_json = json.dumps(cfg)
        row.updated_at = now
    session.commit()
    return cfg


def _fetch_finding_notifications(
    session: Session, since_finding_id: int, limit: int, min_sig: float
) -> list[dict[str, Any]]:
    from app.models import Finding

    stmt = (
        select(Finding)
        .where(
            Finding.status == "active",
            Finding.id > since_finding_id,
            Finding.significance_score >= min_sig,
        )
        .order_by(Finding.id.desc())
        .limit(limit)
    )
    return [
        {
            "id": f.id,
            "kind": "finding",
            "theme": f.theme,
            "sector": f.sector,
            "direction": f.direction,
            "title": f.title,
            "significance_score": f.significance_score,
            "confidence": f.confidence,
            "created_at": f.created_at.isoformat(),
        }
        for f in session.scalars(stmt)
    ]


@app.get("/api/ready")
def ready() -> dict[str, str]:
    """Readiness probe: verifies database connectivity (H9)."""
    try:
        with SessionLocal() as session:
            session.execute(select(1))
        return {"status": "ready"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database not ready: {exc}") from exc


@app.get("/api/macro")
def get_macro(session: SessionDep) -> dict[str, Any]:
    """Return deterministic macro regime flags, latest FRED ticks, and commodity margin notes."""
    from app.macro.regime import compute_macro_regime

    return compute_macro_regime(session)


@app.get("/api/admin/bell-config", dependencies=[Depends(require_admin)])
def get_bell_config(session: SessionDep) -> dict[str, Any]:
    """Return current Smart SSE Bell threshold and cooldown settings."""
    return _load_bell_config(session)


@app.post("/api/admin/bell-config", dependencies=[Depends(require_admin)])
def update_bell_config(
    session: SessionDep,
    min_significance: float = Query(default=0.6, ge=0.0, le=1.0),
    cooldown_seconds: int = Query(default=300, ge=0, le=86400),
) -> dict[str, Any]:
    """Update Smart SSE Bell threshold and cooldown settings."""
    return _save_bell_config(
        session,
        {"min_significance": min_significance, "cooldown_seconds": cooldown_seconds},
    )


@app.get("/api/notifications")
def notifications(
    request: Request,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    watchlist_only: bool = Query(default=False),
) -> dict:
    """Findings-first notification items for the bell panel, plus the current max id."""
    items = _fetch_notifications(session, 0, limit, newest_first=True)
    min_sig = float(_load_bell_config(session)["min_significance"])
    findings = _fetch_finding_notifications(session, 0, limit, min_sig)
    if watchlist_only:
        from app.auth import resolve_user_from_request
        from app.models import Watchlist

        user = resolve_user_from_request(request, session, required=False)
        wl = session.scalar(select(Watchlist).where(Watchlist.user_id == user.id)) if user else None
        if wl is not None:
            sectors = {s.lower() for s in json.loads(wl.sectors_json or "[]")}
            themes = {t.lower() for t in json.loads(wl.themes_json or "[]")}
            findings = [
                f
                for f in findings
                if f["sector"].lower() in sectors or f["theme"].lower() in themes
            ]
    return {
        "findings": findings,
        "items": items,
        "latest_id": items[0]["id"] if items else 0,
        "latest_finding_id": findings[0]["id"] if findings else 0,
    }


class WatchlistPayload(BaseModel):
    sectors: list[str] = Field(default_factory=list)
    tickers: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)


def _get_or_create_user(session: Session, external_id: str) -> Any:
    from app.models import UserAccount

    user = session.scalar(select(UserAccount).where(UserAccount.external_id == external_id))
    if user is None:
        user = UserAccount(
            external_id=external_id,
            email="",
            display_name=external_id,
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
        session.add(user)
        session.flush()
    return user


@app.get("/api/watchlist")
def get_watchlist(request: Request, session: SessionDep) -> dict[str, Any]:
    """Return the current user's watchlist (sectors, tickers, themes)."""
    from app.auth import resolve_user_from_request
    from app.models import Watchlist

    user = resolve_user_from_request(request, session, required=True)
    assert user is not None
    ext_id = user.external_id
    wl = session.scalar(select(Watchlist).where(Watchlist.user_id == user.id))
    if wl is None:
        return {"user": ext_id, "sectors": [], "tickers": [], "themes": []}
    return {
        "user": ext_id,
        "sectors": json.loads(wl.sectors_json or "[]"),
        "tickers": json.loads(wl.tickers_json or "[]"),
        "themes": json.loads(wl.themes_json or "[]"),
    }


@app.put("/api/watchlist")
def put_watchlist(
    payload: WatchlistPayload, request: Request, session: SessionDep
) -> dict[str, Any]:
    """Create or update the current user's watchlist."""
    from app.auth import resolve_user_from_request
    from app.models import Watchlist

    user = resolve_user_from_request(request, session, required=True)
    assert user is not None
    ext_id = user.external_id
    wl = session.scalar(select(Watchlist).where(Watchlist.user_id == user.id))
    now = datetime.now(UTC).replace(tzinfo=None)
    if wl is None:
        wl = Watchlist(
            user_id=user.id,
            sectors_json=json.dumps(payload.sectors),
            tickers_json=json.dumps(payload.tickers),
            themes_json=json.dumps(payload.themes),
            updated_at=now,
        )
        session.add(wl)
    else:
        wl.sectors_json = json.dumps(payload.sectors)
        wl.tickers_json = json.dumps(payload.tickers)
        wl.themes_json = json.dumps(payload.themes)
        wl.updated_at = now
    session.commit()
    return {
        "user": ext_id,
        "sectors": payload.sectors,
        "tickers": payload.tickers,
        "themes": payload.themes,
    }


@app.get("/api/stream")
async def stream(request: Request, since_id: Annotated[int, Query(ge=0)] = 0) -> StreamingResponse:
    """Server-Sent Events: pushes each new article (id > since_id) as it is ingested."""

    async def event_generator() -> AsyncIterator[str]:
        last_id = since_id or await asyncio.to_thread(_current_max_id)
        last_finding_id = 0
        last_finding_ts = 0.0
        while not await request.is_disconnected():
            for row in await asyncio.to_thread(_fetch_new, last_id):
                last_id = row["id"]
                yield f"event: article\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
            now_ts = asyncio.get_running_loop().time()
            with SessionLocal() as s:
                cfg = _load_bell_config(s)
                cooldown = int(cfg["cooldown_seconds"])
                if now_ts - last_finding_ts >= cooldown:
                    min_sig = float(cfg["min_significance"])
                    new_findings = _fetch_finding_notifications(s, last_finding_id, 5, min_sig)
                else:
                    new_findings = []
            if new_findings:
                last_finding_id = max(f["id"] for f in new_findings)
                last_finding_ts = now_ts
                for f_row in reversed(new_findings):
                    yield f"event: finding\ndata: {json.dumps(f_row, ensure_ascii=False)}\n\n"
            yield ": keepalive\n\n"
            await asyncio.sleep(settings.sse_poll_seconds)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/contradictions")
def get_contradictions(
    days: int = Query(default=30, ge=1, le=365),
    sector: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return opposing macro, demand, credit, and impact signals ("Devil's Advocate")."""
    from app.ai.contradiction import find_contradictions

    with SessionLocal() as session:
        items = find_contradictions(session, window_days=days, sector=sector)
        return {"days": days, "count": len(items), "items": [c.to_dict() for c in items]}


@app.get("/api/findings")
def get_findings(
    limit: int = Query(default=50, ge=1, le=200),
    min_significance: float = Query(default=0.0, ge=0.0, le=1.0),
    sector: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return active synthesized findings from the Main Synthesis Engine."""
    from app.ai.synthesis import list_findings

    with SessionLocal() as session:
        rows = list_findings(session, limit=limit, min_significance=min_significance, sector=sector)
        return {
            "count": len(rows),
            "items": [
                {
                    "id": r.id,
                    "theme": r.theme,
                    "sector": r.sector,
                    "direction": r.direction,
                    "title": r.title,
                    "summary": r.summary,
                    "significance_score": r.significance_score,
                    "confidence": r.confidence,
                    "contradiction_count": r.contradiction_count,
                    "contradictions": json.loads(r.contradictions_json or "[]"),
                    "evidence": json.loads(r.evidence_json or "[]"),
                    "affected_tickers": json.loads(r.affected_tickers_json or "[]"),
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
        }


@app.post("/api/findings/synthesize", dependencies=[Depends(require_admin)])
def run_findings_synthesis(
    days: int = Query(default=30, ge=1, le=365),
    min_significance: float = Query(default=0.55, ge=0.0, le=1.0),
) -> dict[str, Any]:
    """Run the Main Synthesis Engine & Significance Gate on recent signals."""
    from app.ai.synthesis import synthesize_findings

    with SessionLocal() as session:
        created = synthesize_findings(session, window_days=days, min_significance=min_significance)
        return {"created": len(created), "ids": [f.id for f in created]}


@app.get("/api/findings/velocity")
def get_findings_velocity(
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """Return active findings enriched with 7d/30d narrative velocity."""
    from app.ai.velocity import list_finding_velocities

    with SessionLocal() as session:
        items = list_finding_velocities(session, limit=limit)
        return {"count": len(items), "items": items}


@app.get("/api/admin/calibration", dependencies=[Depends(require_admin)])
def get_admin_calibration() -> dict[str, Any]:
    """Return FDE calibration summary (T+5/20/60 hit rate and avg alpha)."""
    from app.ai.calibration import calibration_summary

    with SessionLocal() as session:
        return calibration_summary(session)


@app.post("/api/admin/calibration/outcomes", dependencies=[Depends(require_admin)])
def post_calibration_outcome(
    finding_id: int = Query(..., ge=1),
    horizon_days: int = Query(..., ge=1, le=365),
    ticker: str = Query(..., min_length=1, max_length=30),
    return_pct: float = Query(...),
    benchmark_return_pct: float = Query(...),
) -> dict[str, Any]:
    """Record a T+5/20/60 outcome snapshot for a Finding."""
    from app.ai.calibration import record_finding_outcome

    with SessionLocal() as session:
        row = record_finding_outcome(
            session,
            finding_id=finding_id,
            horizon_days=horizon_days,
            ticker=ticker,
            return_pct=return_pct,
            benchmark_return_pct=benchmark_return_pct,
        )
        return {
            "id": row.id,
            "finding_id": row.finding_id,
            "horizon_days": row.horizon_days,
            "ticker": row.ticker,
            "alpha_pct": row.alpha_pct,
            "hit": row.hit,
        }
