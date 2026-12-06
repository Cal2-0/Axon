"""
Axon Backend — FastAPI Entry Point
"""
import hmac
import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from core.audit import append_audit_log
from core.auth import resolve_actor_context
from core.config import configure_logging
from core.http_client import http_manager
from database.db import SessionLocal, get_db, init_db
from limiter import limiter
from modules.api_health import get_all_health
from routers import address_formats, auth, cases, graph, intel, investigations, logs, scan, verify, watchlists

configure_logging()
logger = logging.getLogger("axon.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("AXON backend initialized")
    try:
        yield
    finally:
        await http_manager.close()
        logger.info("AXON HTTP client pool closed")


app = FastAPI(
    title="Axon Security Intelligence API",
    description="Backend for Axon Blockchain Risk Analytics Platform",
    version="2.1.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Explicit CORS policy
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "https://theaxon.netlify.app",
        "https://theaxonapp.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
)

# API KEY AUTHENTICATION MIDDLEWARE
# Set AXON_API_KEY in .env to require X-API-Key header on protected routes.
PUBLIC_PATHS = {"/health", "/health/apis", "/docs", "/openapi.json", "/redoc"}


@app.middleware("http")
async def api_key_auth(request: Request, call_next):
    configured_key = os.environ.get("AXON_API_KEY", "").strip()
    if not configured_key:
        return await call_next(request)

    if request.url.path in PUBLIC_PATHS or request.method == "OPTIONS":
        return await call_next(request)

    provided_key = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(provided_key.encode("utf-8"), configured_key.encode("utf-8")):
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid or missing API key. Set X-API-Key header."},
        )
    return await call_next(request)


@app.middleware("http")
async def hash_chained_audit_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not request.url.path.startswith("/docs"):
        override = app.dependency_overrides.get(get_db)
        db_gen = None
        db = None
        try:
            if override:
                db_gen = override()
                db = next(db_gen)
            else:
                db = SessionLocal()
            actor_label = request.headers.get("X-Actor", "").strip()
            if not actor_label:
                try:
                    ctx = resolve_actor_context(request, db)
                    actor_label = f"{ctx.email} ({ctx.role})" if ctx.auth_type != "local" else (request.client.host if request.client else "local-analyst")
                except Exception:
                    actor_label = request.client.host if request.client else "unknown"
            append_audit_log(
                db,
                action=f"{request.method} {request.url.path}",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                actor=str(actor_label)[:100],
            )
        except Exception as exc:
            logger.debug("Audit log write skipped: %s", exc)
        finally:
            if db_gen is not None:
                try:
                    next(db_gen)
                except StopIteration:
                    pass
            elif db is not None:
                db.close()
    return response


# Mount routers
app.include_router(auth.router)
app.include_router(scan.router, prefix="/scan", tags=["Scan"])
app.include_router(graph.router, prefix="/graph", tags=["Graph"])
app.include_router(intel.router, prefix="/intel", tags=["Intelligence"])
app.include_router(investigations.router, prefix="/investigations", tags=["Investigations"])
app.include_router(cases.router, prefix="/cases", tags=["Cases"])
app.include_router(logs.router, prefix="/logs", tags=["Logs"])
app.include_router(verify.router)
app.include_router(address_formats.router, prefix="/address-formats", tags=["Address Formats"])
app.include_router(watchlists.router)


@app.get("/health", tags=["System"])
def health_check():
    return {"status": "ok", "service": "axon-backend", "version": "3.0.0"}


@app.get("/health/apis", tags=["System"])
async def health_apis():
    return await get_all_health()
