from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import UserAccount


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_url)


def _get_or_provision_user(session: Session, external_id: str) -> UserAccount:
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


def resolve_user_from_request(
    request: Request,
    session: Session,
    *,
    required: bool = False,
) -> UserAccount | None:
    """Resolve UserAccount from request using fake local headers or Clerk RS256 JWT."""
    auth_hdr = request.headers.get("Authorization", "")
    token = ""
    if auth_hdr.lower().startswith("bearer "):
        token = auth_hdr[7:].strip()
    elif request.query_params.get("token"):
        token = request.query_params["token"].strip()

    if settings.auth_provider == "fake":
        ext_id = (
            request.headers.get("X-User-Id")
            or request.headers.get("X-User-Token")
            or ("default" if not required else "")
        ).strip()
        if not ext_id:
            if required:
                raise HTTPException(status_code=401, detail="Missing user identity")
            return None
        return _get_or_provision_user(session, ext_id)

    # Clerk RS256 verification
    if not token:
        if required:
            raise HTTPException(status_code=401, detail="Missing bearer token")
        return None

    if not settings.clerk_jwks_url:
        raise HTTPException(status_code=503, detail="Clerk JWKS URL not configured")

    try:
        jwk_client = _get_jwk_client(settings.clerk_jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        decode_kwargs: dict[str, object] = {
            "algorithms": ["RS256"],
            "options": {"verify_aud": False},
        }
        if settings.clerk_issuer:
            decode_kwargs["issuer"] = settings.clerk_issuer
        claims = jwt.decode(token, signing_key.key, **decode_kwargs)  # type: ignore[arg-type]
        sub = str(claims.get("sub") or "").strip()
        if not sub:
            raise HTTPException(status_code=401, detail="JWT missing sub claim")
        ext_id = hashlib.sha256(sub.encode("utf-8")).hexdigest()[:32]
        return _get_or_provision_user(session, ext_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid bearer token: {exc}") from exc
