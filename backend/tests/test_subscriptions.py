import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.provider import FakeProvider
from app.config import settings
from app.db import Base, get_session, make_engine, run_migrations
from app.ingest import fetch_feed, store_entries, sync_sources, sync_subscriptions
from app.main import app
from app.models import Article, Source, Subscription
from app.subscriptions import update_subscription_telemetry, validate_subscription_candidate


def test_migration_creates_subscriptions_table(tmp_path: Path) -> None:
    db_file = tmp_path / "subs.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "subscriptions" in set(inspector.get_table_names())
    cols = {col["name"] for col in inspector.get_columns("subscriptions")}
    expected = {
        "id",
        "kind",
        "name",
        "identifier",
        "category",
        "role_tag",
        "poll_interval_sec",
        "enabled",
        "added_by",
        "etag",
        "last_modified",
        "last_fetched_at",
        "last_status",
        "last_latency_ms",
        "consecutive_failures",
        "items_24h",
        "created_at",
    }
    assert expected.issubset(cols)


def test_subscription_unique_kind_identifier() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    with Session(engine) as session:
        s1 = Subscription(
            kind="rss",
            name="Feed A",
            identifier="https://example.com/rss",
            category="news",
            role_tag="news",
            created_at=now,
        )
        session.add(s1)
        session.commit()
        assert s1.poll_interval_sec == 900
        assert s1.consecutive_failures == 0
        assert s1.items_24h == 0
        assert s1.added_by == "seed"

        dup = Subscription(
            kind="rss",
            name="Feed A Dup",
            identifier="https://example.com/rss",
            category="news",
            role_tag="news",
            created_at=now,
        )
        session.add(dup)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        different_kind = Subscription(
            kind="bse_filings",
            name="BSE",
            identifier="https://example.com/rss",
            category="regulator",
            role_tag="exchange",
            created_at=now,
        )
        session.add(different_kind)
        session.commit()


def test_sync_subscriptions_seeds_and_preserves_admin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feeds_path = tmp_path / "feeds.json"
    feeds_path.write_text(
        json.dumps(
            [
                {"name": "ET Markets", "category": "news", "url": "https://et.test/rss"},
                {
                    "name": "RBI Releases",
                    "category": "regulator",
                    "url": "https://rbi.test/rss",
                },
                {
                    "name": "Blocked Feed",
                    "category": "news",
                    "enabled": False,
                    "url": "https://blocked.test/rss",
                },
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "feeds_file", feeds_path)

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)

    with Session(engine) as session:
        # Pre-existing admin rows: one custom URL, one overriding a feed URL
        session.add_all(
            [
                Subscription(
                    kind="rss",
                    name="Custom Admin Feed",
                    identifier="https://custom.admin.test/rss",
                    category="news",
                    role_tag="analyst",
                    poll_interval_sec=300,
                    enabled=True,
                    added_by="admin",
                    created_at=now,
                ),
                Subscription(
                    kind="rss",
                    name="Admin Override Blocked",
                    identifier="https://blocked.test/rss",
                    category="news",
                    role_tag="company_ir",
                    poll_interval_sec=600,
                    enabled=True,
                    added_by="admin",
                    created_at=now,
                ),
                Subscription(
                    kind="rss",
                    name="Old Removed Seed",
                    identifier="https://removed-seed.test/rss",
                    category="news",
                    role_tag="news",
                    enabled=True,
                    added_by="seed",
                    created_at=now,
                ),
            ]
        )
        session.commit()

        sync_subscriptions(session)
        sync_subscriptions(session)  # idempotent on repeat

        subs = {
            s.identifier: s
            for s in session.scalars(select(Subscription).where(Subscription.kind == "rss"))
        }
        assert len(subs) == 5

        et = subs["https://et.test/rss"]
        assert et.added_by == "seed"
        assert et.role_tag == "news"
        assert et.enabled is True

        rbi = subs["https://rbi.test/rss"]
        assert rbi.role_tag == "regulator"

        # Admin rows were NOT overwritten or disabled
        custom = subs["https://custom.admin.test/rss"]
        assert custom.added_by == "admin"
        assert custom.enabled is True
        assert custom.poll_interval_sec == 300

        override = subs["https://blocked.test/rss"]
        assert override.added_by == "admin"
        assert override.name == "Admin Override Blocked"
        assert override.enabled is True
        assert override.role_tag == "company_ir"

        # Removed seed row was disabled
        removed = subs["https://removed-seed.test/rss"]
        assert removed.enabled is False


def test_sync_sources_seeds_subscriptions_and_api_sources_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feeds_path = tmp_path / "feeds.json"
    feeds_path.write_text(
        json.dumps([{"name": "Mint", "category": "news", "url": "https://mint.test/rss"}]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "feeds_file", feeds_path)

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine, expire_on_commit=False)

    with session_factory() as session:
        sync_sources(session)
        subs = list(session.scalars(select(Subscription).where(Subscription.kind == "rss")))
        assert len(subs) == 1
        assert subs[0].identifier == "https://mint.test/rss"

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        res = TestClient(app).get("/api/sources")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        assert data[0]["name"] == "Mint"
        assert data[0]["enabled"] is True
    finally:
        app.dependency_overrides.clear()


_VALID_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item><title>First &amp; Important Headline</title><link>https://x.test/1</link></item>
    <item><title>Second Headline</title><link>https://x.test/2</link></item>
    <item><title>Third Headline</title><link>https://x.test/3</link></item>
    <item><title>Fourth Headline</title><link>https://x.test/4</link></item>
  </channel>
</rss>"""


def test_validate_subscription_candidate_mock_transport() -> None:
    seen_user_agents: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_user_agents.append(request.headers.get("User-Agent", ""))
        url = str(request.url)
        if url.endswith("/ok.xml"):
            return httpx.Response(200, content=_VALID_RSS_XML)
        if url.endswith("/not-modified.xml"):
            return httpx.Response(304)
        if url.endswith("/blocked.xml"):
            return httpx.Response(403, text="Forbidden")
        if url.endswith("/bad.xml"):
            return httpx.Response(200, content=b"not valid xml at all")
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport, headers={"User-Agent": settings.user_agent}) as client:
        res_200 = validate_subscription_candidate("rss", "https://feed.test/ok.xml", client=client)
        assert res_200["ok"] is True
        assert res_200["status_code"] == 200
        assert res_200["sample_titles"] == [
            "First & Important Headline",
            "Second Headline",
            "Third Headline",
        ]
        assert res_200["error"] is None

        res_304 = validate_subscription_candidate(
            "rss", "https://feed.test/not-modified.xml", client=client
        )
        assert res_304 == {"ok": True, "status_code": 304, "sample_titles": [], "error": None}

        res_403 = validate_subscription_candidate(
            "rss", "https://feed.test/blocked.xml", client=client
        )
        assert res_403["ok"] is False
        assert res_403["status_code"] == 403
        assert "403" in str(res_403["error"])
        assert "bot-blocked" in str(res_403["error"]).lower()

        res_bad = validate_subscription_candidate("rss", "https://feed.test/bad.xml", client=client)
        assert res_bad["ok"] is False
        assert res_bad["status_code"] == 200
        assert res_bad["sample_titles"] == []
        assert res_bad["error"] is not None

    assert all(ua == settings.user_agent for ua in seen_user_agents)
    assert validate_subscription_candidate("rss", "ftp://bad.test/feed")["ok"] is False
    assert validate_subscription_candidate("unknown", "https://x.test")["ok"] is False


def test_fetch_telemetry_updates_latency_failures_and_items_24h() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/fail"):
            return httpx.Response(503)
        if url.endswith("/304"):
            return httpx.Response(304)
        return httpx.Response(200, content=_VALID_RSS_XML, headers={"ETag": '"v1"'})

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC).replace(tzinfo=None)

    with (
        Session(engine) as session,
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
    ):
        src = Source(name="Feed", url="https://feed.test/ok", category="news", enabled=True)
        sub = Subscription(
            kind="rss",
            name="Feed",
            identifier="https://feed.test/ok",
            category="news",
            role_tag="news",
            created_at=now,
        )
        session.add_all([src, sub])
        session.flush()

        # Stale article (25h ago) should NOT count toward items_24h
        session.add(
            Article(
                source_id=src.id,
                url="https://x.test/old",
                url_hash="old_hash",
                title="Old Story",
                summary="",
                published_at=now - timedelta(hours=25),
                fetched_at=now - timedelta(hours=25),
            )
        )
        session.commit()

        # 1. Error fetch increments consecutive_failures
        err_res = fetch_feed(client, "https://feed.test/fail", None, None)
        assert err_res.ok is False
        assert err_res.latency_ms is not None and err_res.latency_ms >= 0
        update_subscription_telemetry(
            session,
            sub,
            ok=err_res.ok,
            status=err_res.status,
            latency_ms=err_res.latency_ms,
            now=now,
            source_id=src.id,
        )
        assert sub.consecutive_failures == 1
        assert sub.items_24h == 0

        # Second consecutive failure
        update_subscription_telemetry(
            session,
            sub,
            ok=False,
            status="error: HTTP 403",
            latency_ms=12,
            now=now,
            source_id=src.id,
        )
        assert sub.consecutive_failures == 2

        # 2. Successful 200 fetch resets consecutive_failures and counts recent items
        ok_res = fetch_feed(client, "https://feed.test/ok", None, None)
        assert ok_res.ok is True
        added = store_entries(session, src, ok_res.entries, provider=FakeProvider("{}"))
        assert added == 4
        fetched_now = datetime.now(UTC).replace(tzinfo=None)
        update_subscription_telemetry(
            session,
            sub,
            ok=ok_res.ok,
            status=ok_res.status,
            latency_ms=ok_res.latency_ms,
            now=fetched_now,
            etag=ok_res.etag,
            last_modified=ok_res.last_modified,
            source_id=src.id,
        )
        assert sub.consecutive_failures == 0
        assert sub.etag == '"v1"'
        assert sub.last_fetched_at == fetched_now
        assert sub.items_24h == 4

        # 3. Subsequent error increments, then 304 resets consecutive_failures to 0
        update_subscription_telemetry(
            session, sub, ok=False, status="error: Timeout", latency_ms=500, now=fetched_now
        )
        assert sub.consecutive_failures == 1

        res_304 = fetch_feed(client, "https://feed.test/304", '"v1"', None)
        assert res_304.ok is True
        update_subscription_telemetry(
            session,
            sub,
            ok=res_304.ok,
            status=res_304.status,
            latency_ms=res_304.latency_ms,
            now=fetched_now,
            etag=res_304.etag,
            source_id=src.id,
        )
        assert sub.consecutive_failures == 0
        assert sub.last_status == "not modified"
        assert sub.items_24h == 4
