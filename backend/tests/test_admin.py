from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_session
from app.main import app
from app.models import AgentRun, Article, LlmDeadLetter, Source, Subscription

_VALID_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Admin Test Feed</title>
    <item><title>Headline One</title><link>https://admin.test/1</link></item>
    <item><title>Headline Two</title><link>https://admin.test/2</link></item>
  </channel>
</rss>"""


@pytest.fixture
def admin_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC).replace(tzinfo=None)
    with factory() as session:
        session.add(
            Subscription(
                kind="rss",
                name="Seeded Feed",
                identifier="https://seed.test/rss",
                category="news",
                role_tag="news",
                added_by="seed",
                enabled=True,
                created_at=now,
            )
        )
        session.commit()
    return factory


@pytest.fixture
def admin_client(admin_session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with admin_session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_admin_auth_fail_closed_and_token_checks(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "admin_token", None)
    monkeypatch.setattr(settings, "allow_insecure_admin", False)
    res_503 = admin_client.get("/api/admin/subscriptions")
    assert res_503.status_code == 503
    assert "MI_ADMIN_TOKEN" in res_503.json()["detail"]

    monkeypatch.setattr(settings, "allow_insecure_admin", True)
    res_dev = admin_client.get("/api/admin/subscriptions")
    assert res_dev.status_code == 200

    monkeypatch.setattr(settings, "admin_token", "super-secret-token")
    monkeypatch.setattr(settings, "allow_insecure_admin", False)

    assert admin_client.get("/api/admin/subscriptions").status_code == 401
    assert (
        admin_client.get(
            "/api/admin/subscriptions", headers={"X-Admin-Token": "wrong-token"}
        ).status_code
        == 403
    )
    assert (
        admin_client.post(
            "/api/admin/subscriptions/validate",
            json={"kind": "rss", "identifier": "https://x.test/rss"},
        ).status_code
        == 401
    )

    res_ok = admin_client.get(
        "/api/admin/subscriptions", headers={"X-Admin-Token": "super-secret-token"}
    )
    assert res_ok.status_code == 200
    assert len(res_ok.json()) == 1


def test_admin_validate_endpoint(admin_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_token", "tok")

    def fake_validate(kind: str, identifier: str) -> dict[str, object]:
        if "403" in identifier:
            return {
                "ok": False,
                "status_code": 403,
                "sample_titles": [],
                "error": "HTTP 403 Forbidden (bot-blocked)",
            }
        return {
            "ok": True,
            "status_code": 200,
            "sample_titles": ["Headline One", "Headline Two"],
            "error": None,
        }

    monkeypatch.setattr("app.admin.validate_subscription_candidate", fake_validate)

    res_ok = admin_client.post(
        "/api/admin/subscriptions/validate",
        headers={"X-Admin-Token": "tok"},
        json={"kind": "rss", "identifier": "https://valid.test/rss"},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["ok"] is True
    assert res_ok.json()["sample_titles"] == ["Headline One", "Headline Two"]

    res_403 = admin_client.post(
        "/api/admin/subscriptions/validate",
        headers={"X-Admin-Token": "tok"},
        json={"kind": "rss", "identifier": "https://403.test/rss"},
    )
    assert res_403.status_code == 200
    assert res_403.json()["ok"] is False
    assert res_403.json()["status_code"] == 403


def test_admin_crud_lifecycle(
    admin_client: TestClient,
    admin_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "admin_token", "tok")
    headers = {"X-Admin-Token": "tok"}

    def handler(request: httpx.Request) -> httpx.Response:
        if "blocked" in str(request.url):
            return httpx.Response(403)
        return httpx.Response(200, content=_VALID_RSS)

    real_client = httpx.Client

    def mock_client(*args: object, **kwargs: object) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr("app.subscriptions.httpx.Client", mock_client)

    # 1. Bot-blocked RSS fails validation and is not persisted
    bad = admin_client.post(
        "/api/admin/subscriptions",
        headers=headers,
        json={
            "kind": "rss",
            "name": "Blocked Feed",
            "identifier": "https://blocked.test/rss",
            "category": "news",
            "role_tag": "news",
        },
    )
    assert bad.status_code == 422

    # 2. Valid RSS creates both Subscription (added_by=admin) and Source
    created = admin_client.post(
        "/api/admin/subscriptions",
        headers=headers,
        json={
            "kind": "rss",
            "name": "New Admin Feed",
            "identifier": "https://good.test/rss",
            "category": "news",
            "role_tag": "analyst",
            "poll_interval_sec": 600,
        },
    )
    assert created.status_code == 201
    body = created.json()
    sub_id = body["id"]
    assert body["added_by"] == "admin"
    assert body["poll_interval_sec"] == 600
    assert body["enabled"] is True

    sources = admin_client.get("/api/sources").json()
    assert any(s["name"] == "New Admin Feed" for s in sources)

    # 3. Duplicate creation returns 409
    dup = admin_client.post(
        "/api/admin/subscriptions",
        headers=headers,
        json={
            "kind": "rss",
            "name": "Dup",
            "identifier": "https://good.test/rss",
            "category": "news",
            "role_tag": "news",
        },
    )
    assert dup.status_code == 409

    # 4. PATCH toggles enabled + poll_interval_sec and syncs Source.enabled
    patched = admin_client.patch(
        f"/api/admin/subscriptions/{sub_id}",
        headers=headers,
        json={"enabled": False, "poll_interval_sec": 300},
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False
    assert patched.json()["poll_interval_sec"] == 300

    with admin_session_factory() as session:
        src = session.scalar(select(Source).where(Source.url == "https://good.test/rss"))
        assert src is not None and src.enabled is False

    # 5. Seeded row cannot be deleted (403)
    seed_sub = next(
        s
        for s in admin_client.get("/api/admin/subscriptions", headers=headers).json()
        if s["added_by"] == "seed"
    )
    assert (
        admin_client.delete(
            f"/api/admin/subscriptions/{seed_sub['id']}", headers=headers
        ).status_code
        == 403
    )

    # 6. Admin row CAN be deleted cleanly; if source has articles, source is disabled not deleted
    with admin_session_factory() as session:
        src = session.scalar(select(Source).where(Source.url == "https://good.test/rss"))
        assert src is not None
        now = datetime.now(UTC).replace(tzinfo=None)
        session.add(
            Article(
                source_id=src.id,
                url="https://good.test/1",
                url_hash="good1",
                title="Stored article",
                summary="",
                published_at=now,
                fetched_at=now,
            )
        )
        session.commit()

    deleted = admin_client.delete(f"/api/admin/subscriptions/{sub_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": sub_id}

    assert (
        admin_client.patch(
            f"/api/admin/subscriptions/{sub_id}", headers=headers, json={"enabled": True}
        ).status_code
        == 404
    )
    assert (
        admin_client.delete(f"/api/admin/subscriptions/{sub_id}", headers=headers).status_code
        == 404
    )


def test_admin_cors_allows_configured_origin_only(admin_client: TestClient) -> None:
    allowed = admin_client.options(
        "/api/admin/subscriptions",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PATCH",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    allow_methods = allowed.headers.get("access-control-allow-methods", "")
    for method in ("POST", "PATCH", "DELETE"):
        assert method in allow_methods

    disallowed = admin_client.options(
        "/api/admin/subscriptions",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert "access-control-allow-origin" not in disallowed.headers


def test_admin_agent_runs_and_dead_letters_replay(
    admin_client: TestClient,
    admin_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "admin_token", "tok")
    headers = {"X-Admin-Token": "tok"}
    now = datetime.now(UTC).replace(tzinfo=None)

    with admin_session_factory() as session:
        session.add(
            AgentRun(
                agent_name="demand_radar",
                latency_ms=145,
                status="dead_letter",
                tokens_used=320,
                created_at=now,
            )
        )
        dl = LlmDeadLetter(
            agent_name="demand_radar",
            ref_type="article",
            ref_id=42,
            prompt_summary="Headline: Utility awards smart meter tender",
            raw_output="{bad json",
            error_message="JSONDecodeError: Expecting property name",
            replayed=False,
            created_at=now,
        )
        session.add(dl)
        session.commit()
        dl_id = dl.id

    runs_res = admin_client.get("/api/admin/agent-runs", headers=headers)
    assert runs_res.status_code == 200
    assert len(runs_res.json()) == 1
    assert runs_res.json()[0]["agent_name"] == "demand_radar"

    dl_res = admin_client.get("/api/admin/dead-letters?replayed=false", headers=headers)
    assert dl_res.status_code == 200
    assert len(dl_res.json()) == 1
    assert dl_res.json()[0]["id"] == dl_id

    replay_res = admin_client.post(f"/api/admin/dead-letters/{dl_id}/replay", headers=headers)
    assert replay_res.status_code == 200
    assert replay_res.json()["replayed"] is True

    assert (
        admin_client.post("/api/admin/dead-letters/99999/replay", headers=headers).status_code
        == 404
    )
