"""
Axon Backend — Database Connection & Session Management
SQLite / PostgreSQL via SQLAlchemy 2.0.
"""
import asyncio
import logging
import os
from functools import partial

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()
logger = logging.getLogger("axon.db")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./axon_intel.db").strip() or "sqlite:///./axon_intel.db"
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

def _build_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, pool_pre_ping=True, echo=False)
    return create_engine(url, connect_args={"connect_timeout": 5}, pool_pre_ping=True, echo=False)

engine = _build_engine(DATABASE_URL)
if not DATABASE_URL.startswith("sqlite"):
    try:
        with engine.connect() as _probe_conn:
            _probe_conn.execute(text("SELECT 1"))
    except Exception as _db_exc:
        if os.getenv("AXON_STRICT_DB", "false").strip().lower() == "true":
            raise
        logger.critical(
            "Configured DATABASE_URL unreachable (%s); falling back to sqlite:///./axon_intel.db. "
            "Fix DATABASE_URL or set AXON_STRICT_DB=true to fail hard.",
            _db_exc,
        )
        engine.dispose()
        DATABASE_URL = "sqlite:///./axon_intel.db"
        engine = _build_engine(DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency — yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def run_sync(func, *args, **kwargs):
    """Run a synchronous function in the asyncio threadpool executor."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(func, *args, **kwargs))


def _ensure_v3_columns() -> None:
    """Safely add newly introduced v3 columns to pre-existing SQLite/Postgres tables."""
    statements = [
        ("verification_reports", "org_id", "VARCHAR(64) DEFAULT 'org_default'"),
        ("verification_reports", "merkle_root", "VARCHAR(64)"),
        ("verification_reports", "tsa_token", "TEXT"),
        ("verification_reports", "tsa_provider", "VARCHAR(80)"),
        ("verification_reports", "tsa_timestamp", "FLOAT"),
        ("cases", "org_id", "VARCHAR(64) DEFAULT 'org_default'"),
        ("evidence_objects", "org_id", "VARCHAR(64) DEFAULT 'org_default'"),
        ("audit_log", "org_id", "VARCHAR(64) DEFAULT 'org_default'"),
    ]
    from sqlalchemy import inspect
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, col, ddl in statements:
            if table not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            if col not in existing_cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))


def init_db():
    """Create all tables if they don't exist and seed static address formats."""
    from database.models import (  # noqa: F401
        AddressFormat,
        ApiKeyRecord,
        AttributionRecord,
        AuditLog,
        CandidateEntity,
        Case,
        CaseEntity,
        CaseGraph,
        CaseNote,
        EvidenceObject,
        ExchangeWallet,
        HistoricalPriceCache,
        InvestigationLog,
        KnownMixer,
        MaliciousWallet,
        Organization,
        ThreatActor,
        User,
        VerificationReport,
        WatchlistAlert,
        WatchlistRule,
    )
    from modules.address_format_reference import seed_address_formats

    Base.metadata.create_all(bind=engine)
    _ensure_v3_columns()

    try:
        with engine.begin() as conn:
            if engine.dialect.name == "postgresql":
                conn.execute(text("ALTER TABLE investigation_log ALTER COLUMN entity_address TYPE VARCHAR(100)"))
                conn.execute(text("ALTER TABLE verification_reports ALTER COLUMN entity_address TYPE VARCHAR(100)"))
                conn.execute(text("ALTER TABLE malicious_wallets ALTER COLUMN address TYPE VARCHAR(100)"))
                conn.execute(text("ALTER TABLE candidate_entities ALTER COLUMN address TYPE VARCHAR(100)"))
    except Exception as exc:
        logger.warning("DB migration note: %s", exc)

    seed_address_formats()
