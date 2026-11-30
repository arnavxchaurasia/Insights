import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_session, make_engine, run_migrations
from app.ingest import sync_sources, sync_subscriptions
from app.main import app
from app.models import Subscription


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

        subs = {s.identifier: s for s in session.scalars(select(Subscription))}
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
        subs = list(session.scalars(select(Subscription)))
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
