from __future__ import annotations

from datetime import UTC, datetime

from app.cluster import backfill_missing_clusters
from app.db import SessionLocal, engine
from app.graph import SEED_THEMES
from app.models import Article, Base, Source


def test_backfill_clusters_and_seed_validation() -> None:
    # 16.2: Seed validation
    theme_slugs = [str(item["slug"]) for item in SEED_THEMES]
    assert len(theme_slugs) > 0
    assert len(theme_slugs) == len(set(theme_slugs))
    for item in SEED_THEMES:
        assert str(item["slug"]).strip()
        assert str(item["name"]).strip()

    # 16.1: Backfill missing clusters
    Base.metadata.create_all(bind=engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    tag = str(int(now.timestamp() * 1000))
    with SessionLocal() as session:
        src = Source(
            name=f"BackfillSrc-{tag}",
            url=f"https://example.com/bf-{tag}",
            category="business",
        )
        session.add(src)
        session.flush()
        a = Article(
            url=f"https://example.com/bf-a-{tag}",
            url_hash=f"bf_a_{tag}",
            title="RBI keeps repo rate unchanged",
            source_id=src.id,
            published_at=now,
            summary="Policy",
            fetched_at=now,
            cluster_id=None,
        )
        session.add(a)
        session.commit()

        updated = backfill_missing_clusters(session)
        assert updated >= 1
        session.refresh(a)
        assert a.cluster_id is not None
