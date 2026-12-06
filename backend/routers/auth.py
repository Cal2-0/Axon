"""
AXON Authentication, OIDC Exchange, RBAC User Management & Scoped API Keys Router.
"""
import secrets
import time
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.auth import (
    ActorContext,
    ROLE_ORDER,
    create_access_token,
    create_user_record,
    ensure_default_org,
    get_current_actor,
    hash_api_key,
    require_role,
    verify_oidc_id_token,
    verify_password,
)
from database.db import get_db
from database.models import ApiKeyRecord, Organization, User

router = APIRouter(prefix="/auth", tags=["Auth & RBAC"])


class RegisterRequest(BaseModel):
    email: str
    password: str
    name: str = ""
    org_name: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str


class OidcExchangeRequest(BaseModel):
    id_token: str
    org_id: str = "org_default"


class CreateUserRequest(BaseModel):
    email: str
    password: str
    name: str = ""
    role: str = "analyst"
    org_id: Optional[str] = None


class CreateApiKeyRequest(BaseModel):
    name: str = "Investigator API Key"
    scopes: List[str] = ["scan:read", "scan:write", "cases:write"]


@router.post("/register")
def register_user(req: RegisterRequest, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    if "@" not in email or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Valid email and password (>= 6 chars) required.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Email already registered.")

    # First user in a fresh deployment automatically becomes org admin
    is_first = db.query(User).count() == 0
    org_id = "org_default" if is_first else f"org_{uuid.uuid4().hex[:8]}"
    ensure_default_org(db, org_id=org_id, name=req.org_name or "Investigation Unit")
    role = "admin" if is_first else "analyst"
    user = create_user_record(db, email=email, password=req.password, name=req.name, role=role, org_id=org_id)
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "org_id": user.org_id},
    }


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    user = db.query(User).filter(User.email == email, User.is_active.is_(True)).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "org_id": user.org_id},
    }


@router.post("/oidc/exchange")
async def oidc_exchange(req: OidcExchangeRequest, db: Session = Depends(get_db)):
    claims = await verify_oidc_id_token(req.id_token)
    email = (claims.get("email") or "").strip().lower()
    sub = claims.get("sub")
    if not email:
        raise HTTPException(status_code=400, detail="OIDC token missing email claim.")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        user = create_user_record(
            db,
            email=email,
            name=claims.get("name") or email.split("@")[0],
            role="analyst",
            org_id=req.org_id,
            oidc_sub=sub,
        )
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "org_id": user.org_id},
    }


@router.get("/me")
def whoami(actor: ActorContext = Depends(get_current_actor)):
    return {
        "user_id": actor.user_id,
        "email": actor.email,
        "org_id": actor.org_id,
        "role": actor.role,
        "auth_type": actor.auth_type,
    }


@router.get("/users")
def list_org_users(actor: ActorContext = Depends(require_role("admin")), db: Session = Depends(get_db)):
    rows = db.query(User).filter(User.org_id == actor.org_id).order_by(User.created_at.desc()).all()
    return [
        {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "org_id": u.org_id, "is_active": u.is_active}
        for u in rows
    ]


@router.post("/users")
def create_org_user(
    req: CreateUserRequest,
    actor: ActorContext = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    if req.role not in ROLE_ORDER:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {list(ROLE_ORDER.keys())}")
    target_org = req.org_id or actor.org_id
    if db.query(User).filter(User.email == req.email.strip().lower()).first():
        raise HTTPException(status_code=409, detail="User already exists.")
    user = create_user_record(db, email=req.email, password=req.password, name=req.name, role=req.role, org_id=target_org)
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "org_id": user.org_id}


@router.post("/api-keys")
def mint_api_key(
    req: CreateApiKeyRequest,
    actor: ActorContext = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
):
    raw_key = f"axon_{secrets.token_urlsafe(24)}"
    rec = ApiKeyRecord(
        id=f"ak_{uuid.uuid4().hex[:12]}",
        org_id=actor.org_id,
        user_id=actor.user_id,
        name=req.name,
        key_prefix=raw_key[:12],
        key_hash=hash_api_key(raw_key),
        scopes=req.scopes,
        created_at=time.time(),
    )
    db.add(rec)
    db.commit()
    return {"id": rec.id, "name": rec.name, "key_prefix": rec.key_prefix, "api_key": raw_key, "scopes": rec.scopes}


@router.get("/api-keys")
def list_api_keys(actor: ActorContext = Depends(require_role("analyst")), db: Session = Depends(get_db)):
    rows = db.query(ApiKeyRecord).filter(ApiKeyRecord.org_id == actor.org_id).order_by(ApiKeyRecord.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "key_prefix": r.key_prefix,
            "scopes": r.scopes,
            "revoked_at": r.revoked_at,
            "last_used_at": r.last_used_at,
        }
        for r in rows
    ]


@router.delete("/api-keys/{key_id}")
def revoke_api_key(
    key_id: str,
    actor: ActorContext = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
):
    rec = db.query(ApiKeyRecord).filter(ApiKeyRecord.id == key_id, ApiKeyRecord.org_id == actor.org_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="API key not found")
    rec.revoked_at = time.time()
    db.commit()
    return {"status": "revoked", "id": rec.id}
