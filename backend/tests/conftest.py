import os
import sys
import tempfile

# Ensure backend root is importable and force SQLite in temp dir during tests before importing db/main
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)
_TEMP_DB = os.path.join(tempfile.gettempdir(), "axon_test_startup.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEMP_DB}"

import main as app_main
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.db import Base, get_db
from database.models import AttributionRecord, ExchangeWallet, KnownMixer, MaliciousWallet
from main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated temporary SQLite database session per test."""
    db_file = tmp_path / "test_axon.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    session = TestingSessionLocal()
    session.add(
        MaliciousWallet(
            address="0x098b716b8aaf21512996dc57eb0615e2383e2f96",
            label="Ronin Bridge Exploiter",
            category="Exploit",
            chain="ETH",
            threat_level="CRITICAL",
            sanctioned=True,
            risk_score=98,
        )
    )
    session.add(
        ExchangeWallet(
            name="Binance",
            addresses=["0x28c6c06298d514db089934071355e5743bf21d60"],
            chain="ETH",
        )
    )
    session.add(
        KnownMixer(
            name="Tornado Cash 1 ETH",
            address="0x12d66f87a04a9e220743712ce6d9bb1b5616b8fc",
            chain="ETH",
        )
    )
    session.add(
        AttributionRecord(
            address="0x28c6c06298d514db089934071355e5743bf21d60",
            chain="ETH",
            entity_name="Binance Hot Wallet 14",
            entity_type="Exchange",
            risk_level="LOW",
        )
    )
    session.commit()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session, monkeypatch):
    """FastAPI TestClient wired to the isolated test SQLite session."""
    monkeypatch.setattr(app_main, "init_db", lambda: None)

    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
