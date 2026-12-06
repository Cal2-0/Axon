"""
AXON Authentication, OIDC Verification, Scoped API Keys, RBAC & Multi-Tenant Context (`plan.md` §4.3).

Roles hierarchy: viewer (1) < analyst (2) < lead (3) < admin (4).
Backward compatible: when AXON_AUTH_REQUIRED is false (default), unauthenticated local
requests resolve to a scoped local analyst context unless a Bearer JWT or X-API-Key is provided.
"""
import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from core.config import get_jwt_secret, get_oidc_config
from core.http_client import http_manager
from database.db import get_db
from database.models import ApiKeyRecord, Organization, User

logger = logging.getLogger("axon.auth")

ROLE_ORDER = {"viewer": 1, "analyst": 2, "lead": 3, "admin": 4}
_EPHEMERAL_SECRET = secrets.token_hex(32)


@dataclass
class ActorContext:
    user_id: Optional[str]
    email: str
    org_id: str
    role: str
    auth_type: str = "local"  # jwt | api_key | oidc | local

    def has_role(self, min_role: str) -> bool:
        return ROLE_ORDER.get(self.role, 0) >= ROLE_ORDER.get(min_role, 99)


def _jwt_signing_key() -> str:
    return get_jwt_secret() or os.getenv("AXON_API_KEY", "").strip() or _EPHEMERAL_SECRET


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(candidate, digest)
    except Exception:
        return False


def create_access_token(user: User, ttl_seconds: int = 86400) -> str:
    now = int(time.time())
    payload = {
        "sub": user.id,
        "email": user.email,
        "org_id": user.org_id,
        "role": user.role,
        "iat": now,
        "exp": now + ttl_seconds,
        "iss": "axon-v3",
    }
    return jwt.encode(payload, _jwt_signing_key(), algorithm="HS256")


def decode_access_token(token: str) -> Dict[str, Any]:
    return jwt.decode(token, _jwt_signing_key(), algorithms=["HS256"])


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def ensure_default_org(db: Session, org_id: str = "org_default", name: str = "Default Investigation Unit") -> Organization:
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        org = Organization(id=org_id, name=name, plan="pilot", created_at=time.time())
        db.add(org)
        db.commit()
    return org


async def verify_oidc_id_token(id_token: str) -> Dict[str, Any]:
    """Validate an OIDC ID token using configured OIDC_JWKS_URL + OIDC_ISSUER."""
    cfg = get_oidc_config()
    if not cfg["jwks_url"] or not cfg["issuer"]:
        raise HTTPException(
            status_code=501,
            detail="OIDC SSO not configured on server (set OIDC_ISSUER, OIDC_JWKS_URL, OIDC_CLIENT_ID).",
        )
    try:
        jwks_data = await http_manager.get_json(cfg["jwks_url"], provider="default", timeout=8.0, retries=1)
        if not isinstance(jwks_data, dict) or not jwks_data.get("keys"):
            raise ValueError("Invalid JWKS response")
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        jwk = next((k for k in jwks_data["keys"] if not kid or k.get("kid") == kid), None)
        if not jwk:
            raise ValueError("Signing key not found in JWKS")
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
        options = {"verify_aud": bool(cfg["audience"] or cfg["client_id"])}
        return jwt.decode(
            id_token,
            key=public_key,
            algorithms=[header.get("alg", "RS256")],
            issuer=cfg["issuer"],
            audience=cfg["audience"] or cfg["client_id"] or None,
            options=options,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"OIDC token verification failed: {exc}") from exc


def resolve_actor_context(request: Request, db: Session) -> ActorContext:
    """Resolve authenticated JWT, scoped DB API key, or local fallback context."""
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        try:
            claims = decode_access_token(token)
            return ActorContext(
                user_id=claims.get("sub"),
                email=claims.get("email") or "jwt-user",
                org_id=claims.get("org_id") or "org_default",
                role=claims.get("role") or "viewer",
                auth_type="jwt",
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid Bearer token: {exc}")

    api_key = (request.headers.get("X-API-Key") or "").strip()
    if api_key:
        rec = (
            db.query(ApiKeyRecord)
            .filter(ApiKeyRecord.key_hash == hash_api_key(api_key), ApiKeyRecord.revoked_at.is_(None))
            .first()
        )
        if rec:
            rec.last_used_at = time.time()
            db.commit()
            user = db.query(User).filter(User.id == rec.user_id).first() if rec.user_id else None
            return ActorContext(
                user_id=rec.user_id,
                email=user.email if user else f"apikey:{rec.key_prefix}",
                org_id=rec.org_id,
                role=user.role if user else "analyst",
                auth_type="api_key",
            )

    if os.getenv("AXON_AUTH_REQUIRED", "false").strip().lower() == "true":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    return ActorContext(
        user_id=None,
        email="local-analyst",
        org_id="org_default",
        role="lead",
        auth_type="local",
    )


def get_current_actor(request: Request, db: Session = Depends(get_db)) -> ActorContext:
    actor = resolve_actor_context(request, db)
    request.state.actor = actor
    return actor


def require_role(min_role: str):
    """FastAPI dependency enforcing minimum RBAC role."""
    def _dep(actor: ActorContext = Depends(get_current_actor)) -> ActorContext:
        if not actor.has_role(min_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role '{min_role}' or higher (current: '{actor.role}').",
            )
        return actor

    return _dep


def create_user_record(
    db: Session,
    *,
    email: str,
    password: str = "",
    name: str = "",
    role: str = "analyst",
    org_id: str = "org_default",
    oidc_sub: Optional[str] = None,
) -> User:
    if role not in ROLE_ORDER:
        raise ValueError(f"Unsupported role '{role}'")
    ensure_default_org(db, org_id=org_id)
    user = User(
        id=f"usr_{uuid.uuid4().hex[:12]}",
        org_id=org_id,
        email=email.strip().lower(),
        name=name.strip() or email.split("@")[0],
        role=role,
        password_hash=hash_password(password) if password else "",
        oidc_sub=oidc_sub,
        is_active=True,
        created_at=time.time(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
