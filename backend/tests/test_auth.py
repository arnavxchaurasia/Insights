from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.config import settings
from app.db import SessionLocal, engine
from app.main import app
from app.models import Base


def test_auth_fake_and_clerk_rs256(monkeypatch: MonkeyPatch) -> None:
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)

    # 1. Fake mode
    monkeypatch.setattr(settings, "auth_provider", "fake")
    res = client.get("/api/watchlist", headers={"X-User-Id": "local-user-1"})
    assert res.status_code == 200
    assert res.json()["user"] == "local-user-1"

    # 2. Clerk mode: missing token -> 401
    monkeypatch.setattr(settings, "auth_provider", "clerk")
    monkeypatch.setattr(
        settings, "clerk_jwks_url", "https://example.clerk.accounts.dev/.well-known/jwks.json"
    )
    res_unauth = client.get("/api/watchlist")
    assert res_unauth.status_code == 401

    # 3. Clerk mode: valid RS256 JWT verified against local ephemeral RSA keypair
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    class _FakeSigningKey:
        def __init__(self, key: object) -> None:
            self.key = key

    class _FakeJWKClient:
        def __init__(self, _url: str) -> None:
            pass

        def get_signing_key_from_jwt(self, _token: str) -> _FakeSigningKey:
            return _FakeSigningKey(public_key)

    monkeypatch.setattr(jwt, "PyJWKClient", _FakeJWKClient)
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": "user_clerk_123", "exp": now + timedelta(minutes=5)},
        private_key,
        algorithm="RS256",
    )
    res_ok = client.get("/api/watchlist", headers={"Authorization": f"Bearer {token}"})
    assert res_ok.status_code == 200
    assert len(res_ok.json()["user"]) == 32
    with SessionLocal() as _:
        pass

    from app.auth import _get_jwk_client

    _get_jwk_client.cache_clear()
    c1 = _get_jwk_client("https://example.clerk.accounts.dev/.well-known/jwks.json")
    c2 = _get_jwk_client("https://example.clerk.accounts.dev/.well-known/jwks.json")
    assert c1 is c2
