import calendar
import hashlib
import html
import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .ai import (
    IMPACT_EVENT_TYPES,
    analyze_impact,
    extract_credit_trade_signal,
    extract_demand_signal,
    extract_policy_signal,
    get_llm_provider,
    tag_article,
)
from .ai.provider import LLMProvider
from .cluster import assign_cluster_id
from .config import settings
from .db import SessionLocal
from .models import (
    AgentRun,
    Article,
    ArticleImpact,
    ArticleTag,
    CreditTradeSignal,
    DemandSignal,
    LlmDeadLetter,
    PolicySignal,
    Source,
    Subscription,
)
from .subscriptions import update_subscription_telemetry

log = logging.getLogger(__name__)

SUMMARY_MAX_CHARS = 300
_TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$)")
_TAGS = re.compile(r"<[^>]+>")
_WHITESPACE = re.compile(r"\s+")
IST = timezone(timedelta(hours=5, minutes=30))
# RBI omits the zone (times are IST); SEBI sends date-only values. feedparser rejects both.
_FALLBACK_DATE_FORMATS = ("%a, %d %b %Y %H:%M:%S", "%d %b, %Y %z")


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAMS.match(k.lower())]
    )
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, "")
    )


def url_hash(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()


def clean_text(raw: str, max_chars: int | None = None) -> str:
    text = _WHITESPACE.sub(" ", html.unescape(_TAGS.sub(" ", raw or ""))).strip()
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + "…"
    return text


def parse_published(entry: Any, now: datetime) -> datetime:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime.fromtimestamp(calendar.timegm(parsed), UTC).replace(tzinfo=None)
    raw = (entry.get("published") or entry.get("updated") or "").strip()
    for fmt in _FALLBACK_DATE_FORMATS:
        try:
            value = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        return value.astimezone(UTC).replace(tzinfo=None)
    return now


@dataclass
class FetchResult:
    status: str
    entries: list = field(default_factory=list)
    etag: str | None = None
    last_modified: str | None = None
    latency_ms: int | None = None
    ok: bool = False


def fetch_feed(
    client: httpx.Client, url: str, etag: str | None, last_modified: str | None
) -> FetchResult:
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    started = time.perf_counter()
    try:
        response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        latency_ms = max(0, round((time.perf_counter() - started) * 1000))
        return FetchResult(
            status=f"error: {type(exc).__name__}",
            etag=etag,
            last_modified=last_modified,
            latency_ms=latency_ms,
            ok=False,
        )
    latency_ms = max(0, round((time.perf_counter() - started) * 1000))
    if response.status_code == 304:
        return FetchResult(
            status="not modified",
            etag=etag,
            last_modified=last_modified,
            latency_ms=latency_ms,
            ok=True,
        )
    if response.status_code != 200:
        return FetchResult(
            status=f"error: HTTP {response.status_code}",
            etag=etag,
            last_modified=last_modified,
            latency_ms=latency_ms,
            ok=False,
        )
    parsed = feedparser.parse(response.content)
    if not parsed.entries:
        return FetchResult(
            status="error: no entries parsed",
            etag=etag,
            last_modified=last_modified,
            latency_ms=latency_ms,
            ok=False,
        )
    return FetchResult(
        status="ok",
        entries=parsed.entries,
        etag=response.headers.get("ETag"),
        last_modified=response.headers.get("Last-Modified"),
        latency_ms=latency_ms,
        ok=True,
    )


def store_entries(
    session: Session, source: Source, entries: list, provider: LLMProvider | None = None
) -> int:
    now = utcnow()
    candidates: dict[str, Article] = {}
    for entry in entries:
        link = entry.get("link")
        title = clean_text(entry.get("title", ""))
        if not link or not title:
            continue
        published = parse_published(entry, now)
        summary = clean_text(entry.get("summary", ""), SUMMARY_MAX_CHARS)
        candidates.setdefault(
            url_hash(link),
            Article(
                source_id=source.id,
                url=link.strip(),
                url_hash=url_hash(link),
                title=title[:1000],
                summary="" if summary == title else summary,
                published_at=min(published, now),
                fetched_at=now,
            ),
        )
    if not candidates:
        return 0
    existing = set(
        session.scalars(select(Article.url_hash).where(Article.url_hash.in_(candidates)))
    )
    new = [article for key, article in candidates.items() if key not in existing]
    if not new:
        return 0

    three_days_ago = now - timedelta(days=3)
    recent = list(
        session.scalars(
            select(Article).where(
                Article.published_at >= three_days_ago,
            )
        )
    )
    recent_clusters: list[tuple[str, str]] = []
    for art in recent:
        if not art.cluster_id:
            art.cluster_id = uuid.uuid4().hex
        recent_clusters.append((art.cluster_id, art.title))

    for article in new:
        cid = assign_cluster_id(article.title, recent_clusters)
        article.cluster_id = cid
        recent_clusters.append((cid, article.title))

    # AI enrichment:
    # 1. Tag each new article (sector / event_type / companies).
    # 2. For policy/govt_capex/commodity/flows articles, infer transmission channels & impact.
    # Uses the configured provider (defaults to the offline FakeProvider); never
    # crashes ingestion — tag_article degrades to "other", impact failures are dropped.
    tag_provider = provider or get_llm_provider()
    skipped_cluster_ids: set[int] = set()
    for article in new:
        cached_art = (
            session.scalars(
                select(Article)
                .options(joinedload(Article.tag))
                .where(Article.cluster_id == article.cluster_id, Article.tag.has())
                .limit(1)
            ).first()
            if article.cluster_id
            else None
        )
        if cached_art is not None and cached_art.tag is not None:
            article.tag = ArticleTag(
                event_type=cached_art.tag.event_type,
                sectors_json=cached_art.tag.sectors_json,
                companies_json=cached_art.tag.companies_json,
                created_at=now,
            )
            skipped_cluster_ids.add(id(article))
            continue

        result = tag_article(tag_provider, article.title, article.summary)
        article.tag = ArticleTag(
            event_type=result.event_type,
            sectors_json=json.dumps(result.sector),
            companies_json=json.dumps(result.companies),
            created_at=now,
        )
        if result.event_type in IMPACT_EVENT_TYPES:
            impact_res = analyze_impact(
                tag_provider,
                article.title,
                article.summary,
                event_type=result.event_type,
                sectors=result.sector,
            )
            if impact_res is not None:
                article.impact = ArticleImpact(
                    first_order_json=json.dumps(
                        [item.model_dump() for item in impact_res.first_order]
                    ),
                    second_order_json=json.dumps(
                        [item.model_dump() for item in impact_res.second_order]
                    ),
                    horizon=impact_res.horizon,
                    confidence=impact_res.confidence,
                    evidence=impact_res.evidence,
                    created_at=now,
                )

    session.add_all(new)
    session.flush()

    # 3. Layer 1 specialized signal extractors + telemetry (AgentRun / LlmDeadLetter).
    for article in new:
        if id(article) in skipped_cluster_ids:
            continue
        ev_type = article.tag.event_type if article.tag is not None else "other"
        routed: list[tuple[str, Any, Any]] = []
        if ev_type in {"policy", "macro"}:
            routed.append(("policy_agent", extract_policy_signal, PolicySignal))
        if ev_type in {"govt_capex", "commodity", "flows", "earnings"}:
            routed.append(("demand_radar", extract_demand_signal, DemandSignal))
        if ev_type in {"policy", "macro", "corporate_action"}:
            routed.append(("credit_trade", extract_credit_trade_signal, CreditTradeSignal))

        for agent_name, extractor, model_cls in routed:
            try:
                sig = extractor(tag_provider, article.title, article.summary)
                status = "ok" if sig is not None else "empty"
                session.add(
                    AgentRun(
                        agent_name=agent_name,
                        latency_ms=0,
                        status=status,
                        tokens_used=0,
                        created_at=now,
                    )
                )
                if sig is not None:
                    data = sig.model_dump()
                    if model_cls is PolicySignal:
                        data["sectors_json"] = json.dumps(data.pop("sectors", []))
                    session.add(
                        model_cls(
                            article_id=article.id,
                            created_at=now,
                            **data,
                        )
                    )
            except Exception as exc:
                session.add(
                    AgentRun(
                        agent_name=agent_name,
                        latency_ms=0,
                        status="error",
                        tokens_used=0,
                        created_at=now,
                    )
                )
                session.add(
                    LlmDeadLetter(
                        agent_name=agent_name,
                        ref_type="article",
                        ref_id=article.id,
                        prompt_summary=article.title[:500],
                        raw_output="",
                        error_message=str(exc)[:300],
                        created_at=now,
                    )
                )

    return len(new)


def _default_role_tag(feed: dict[str, Any]) -> str:
    if feed.get("role_tag"):
        return str(feed["role_tag"])
    if feed.get("category") in ("regulator", "government"):
        return "regulator"
    return "news"


def sync_subscriptions(session: Session, *, commit: bool = True) -> None:
    feeds = json.loads(settings.feeds_file.read_text(encoding="utf-8"))
    by_identifier = {
        sub.identifier: sub
        for sub in session.scalars(select(Subscription).where(Subscription.kind == "rss"))
    }
    now = utcnow()
    for feed in feeds:
        url = feed["url"]
        sub = by_identifier.get(url)
        if sub is None:
            sub = Subscription(
                kind="rss",
                identifier=url,
                name=feed["name"],
                category=feed["category"],
                role_tag=_default_role_tag(feed),
                enabled=feed.get("enabled", True),
                added_by="seed",
                created_at=now,
            )
            session.add(sub)
        elif sub.added_by == "admin":
            continue
        else:
            sub.name = feed["name"]
            sub.category = feed["category"]
            sub.role_tag = _default_role_tag(feed)
            sub.enabled = feed.get("enabled", True)

    listed = {feed["url"] for feed in feeds}
    for identifier, sub in by_identifier.items():
        if sub.added_by == "seed" and identifier not in listed:
            sub.enabled = False

    bse_existing = session.scalar(
        select(Subscription).where(
            Subscription.kind == "bse_filings",
            Subscription.identifier == settings.filings_bse_rss_url,
        )
    )
    if bse_existing is None:
        session.add(
            Subscription(
                kind="bse_filings",
                name="BSE Corporate Announcements",
                identifier=settings.filings_bse_rss_url,
                category="regulator",
                role_tag="exchange",
                enabled=False,
                added_by="seed",
                created_at=now,
            )
        )
    if commit:
        session.commit()


def sync_sources(session: Session) -> None:
    sync_subscriptions(session, commit=False)
    feeds = json.loads(settings.feeds_file.read_text(encoding="utf-8"))
    admin_rss_urls = set(
        session.scalars(
            select(Subscription.identifier).where(
                Subscription.kind == "rss", Subscription.added_by == "admin"
            )
        )
    )
    by_url = {s.url: s for s in session.scalars(select(Source))}
    for feed in feeds:
        url = feed["url"]
        if url in admin_rss_urls:
            continue
        source = by_url.get(url)
        if source is None:
            source = Source(url=url)
            session.add(source)
        source.name = feed["name"]
        source.category = feed["category"]
        source.enabled = feed.get("enabled", True)
    listed = {feed["url"] for feed in feeds}
    for url, source in by_url.items():
        if url not in listed and url not in admin_rss_urls:
            source.enabled = False
    session.commit()


def run_ingest() -> dict[str, int]:
    """Fetch every enabled source once. Returns new-article counts by source name."""
    counts: dict[str, int] = {}
    with SessionLocal() as session:
        sources = list(session.scalars(select(Source).where(Source.enabled)))
        with (
            httpx.Client(
                timeout=settings.http_timeout_seconds,
                follow_redirects=True,
                headers={"User-Agent": settings.user_agent},
            ) as client,
            ThreadPoolExecutor(max_workers=8) as pool,
        ):
            results = list(
                pool.map(lambda s: fetch_feed(client, s.url, s.etag, s.last_modified), sources)
            )
        provider = get_llm_provider()
        subs_by_url = {
            sub.identifier: sub
            for sub in session.scalars(select(Subscription).where(Subscription.kind == "rss"))
        }
        for source, result in zip(sources, results, strict=True):
            added = store_entries(session, source, result.entries, provider)
            now = utcnow()
            source.etag = result.etag
            source.last_modified = result.last_modified
            source.last_fetched_at = now
            source.last_status = result.status
            sub = subs_by_url.get(source.url)
            if sub is not None:
                update_subscription_telemetry(
                    session,
                    sub,
                    ok=result.ok,
                    status=result.status,
                    latency_ms=result.latency_ms,
                    now=now,
                    etag=result.etag,
                    last_modified=result.last_modified,
                    source_id=source.id,
                )
            session.commit()
            counts[source.name] = added
            log.info("%s: %s, %d new", source.name, result.status, added)
    return counts


if __name__ == "__main__":
    from .db import Base, engine

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        sync_sources(s)
    run_ingest()
