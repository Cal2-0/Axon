"""
Axon Backend — SQLAlchemy ORM Models
4 tables: malicious_wallets, exchange_wallets, known_mixers, threat_actors
"""
from sqlalchemy import Column, Integer, String, Float, Boolean, Text, JSON, DateTime
from sqlalchemy.sql import func
from database.db import Base


class MaliciousWallet(Base):
    """10,000+ flagged wallet addresses with risk metadata."""
    __tablename__ = "malicious_wallets"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    address = Column(String(100), unique=True, index=True, nullable=False)
    label = Column(String(200), nullable=False)
    category = Column(String(50), index=True, nullable=False)
    chain = Column(String(30), default="ETH")
    amount_usd = Column(String(30), default="$0")
    threat_level = Column(String(20), index=True, default="HIGH")
    sanctioned = Column(Boolean, default=False)
    last_active = Column(String(20), default="2024-01-01")
    risk_score = Column(Integer, default=50)
    description = Column(Text, default="")
    tags = Column(JSON, default=list)
    first_seen = Column(String(20), default="2020-01-01")
    total_received_eth = Column(String(30), default="0")
    total_sent_eth = Column(String(30), default="0")
    tx_count = Column(Integer, default=0)
    counterparties = Column(Integer, default=0)
    source = Column(String(50), default="unknown")
    confidence = Column(Integer, default=50)
    cluster_id = Column(String(50), nullable=True, index=True)


class ExchangeWallet(Base):
    """Known exchange wallet addresses for attribution."""
    __tablename__ = "exchange_wallets"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False, index=True)
    addresses = Column(JSON, default=list)
    chain = Column(String(30), default="ETH")
    volume_24h = Column(String(30), default="$0")
    kyc_level = Column(String(30), default="Unknown")
    status = Column(String(20), default="Active")
    type = Column(String(10), default="CEX")
    category = Column(String(20), default="Tier 2")


class KnownMixer(Base):
    """Known mixer/tumbler/bridge services."""
    __tablename__ = "known_mixers"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False, index=True)
    address = Column(String(100), default="")
    type = Column(String(50), default="Mixer")
    chain = Column(String(30), default="ETH")
    status = Column(String(20), default="Active")
    total_processed = Column(String(30), default="Unknown")
    first_seen = Column(String(20), default="2020-01-01")
    sanctioned_by = Column(String(100), default="None")
    risk_level = Column(String(20), default="HIGH")


class ThreatActor(Base):
    """Known threat actor profiles."""
    __tablename__ = "threat_actors"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False, index=True)
    origin = Column(String(100), default="Unknown")
    type = Column(String(50), default="Unknown")
    aliases = Column(JSON, default=list)
    total_stolen = Column(String(30), default="Unknown")
    known_attacks = Column(JSON, default=list)
    status = Column(String(200), default="Active")
    threat_level = Column(String(20), default="HIGH")


class InvestigationLog(Base):
    """Log of all scans and their results."""
    __tablename__ = "investigation_log"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    entity_address = Column(String(100), index=True, nullable=False)
    entity_type = Column(String(20), default="wallet")  # wallet, contract
    chain = Column(String(30), default="ETH")
    scan_timestamp = Column(Float, nullable=False)
    risk_score = Column(Integer, default=0)
    entity_class = Column(String(100), default="")
    triggered_signals = Column(JSON, default=list)
    scan_depth = Column(String(20), default="quick")
    case_id = Column(Integer, index=True, nullable=True)
    bulk_batch_id = Column(String(50), index=True, nullable=True)
    raw_data = Column(JSON, default=dict)

class AttributionRecord(Base):
    """Mapping of raw addresses to known entities (e.g., Binance Hot Wallet 2)."""
    __tablename__ = "attribution_records"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    address = Column(String(100), unique=True, index=True, nullable=False)
    chain = Column(String(30), default="ETH", index=True)
    entity_name = Column(String(100), nullable=False)
    entity_type = Column(String(50), default="Exchange") # Exchange, Mixer, Phishing, etc.
    risk_level = Column(String(20), default="MEDIUM")

class VerificationReport(Base):
    """Tamper-proof verifiable reports stored independently."""
    __tablename__ = "verification_reports"

    report_id = Column(String(50), primary_key=True, index=True)
    report_hash = Column(String(64), nullable=False)
    entity_address = Column(String(100), index=True, nullable=False)
    entity_type = Column(String(20), default="wallet")
    risk_score = Column(Integer, default=0)
    scan_timestamp = Column(Float, nullable=False)
    scan_depth = Column(String(20), default="quick")
    org_id = Column(String(64), default="org_default", index=True)
    merkle_root = Column(String(64), nullable=True)
    tsa_token = Column(Text, nullable=True)
    tsa_provider = Column(String(80), nullable=True)
    tsa_timestamp = Column(Float, nullable=True)


class Case(Base):
    __tablename__ = "cases"
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    org_id = Column(String(64), default="org_default", index=True)
    case_number = Column(String(30), unique=True, nullable=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, default="")
    created_at = Column(Float, nullable=False)
    updated_at = Column(Float, nullable=True)
    status = Column(String(20), default="Open")  # Open, Active, Review, Closed, Archived
    priority = Column(String(10), default="P2")  # P1, P2, P3
    category = Column(String(50), default="General")
    tags = Column(JSON, default=list)
    assigned_to = Column(String(100), default="")
    total_entities = Column(Integer, default=0)
    highest_risk = Column(Integer, default=0)


class CaseEntity(Base):
    __tablename__ = "case_entities"
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    case_id = Column(Integer, index=True, nullable=False)
    investigation_log_id = Column(Integer, index=True, nullable=False)
    notes = Column(Text, default="")
    internal_tag = Column(String(100), nullable=True)  # e.g., "Target", "Victim", "Suspect"

class CaseNote(Base):
    __tablename__ = "case_notes"
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    case_id = Column(Integer, index=True, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(Float, nullable=False)

class CandidateEntity(Base):
    __tablename__ = "candidate_entities"
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    address = Column(String(100), index=True, nullable=False)
    label = Column(String(200), nullable=False)
    category = Column(String(50), nullable=False)
    source = Column(String(100), nullable=False)
    confidence = Column(Integer, default=50)
    chain = Column(String(30), default="ETH")
    status = Column(String(20), default="pending")
    discovered_at = Column(Float, nullable=True)  # unix timestamp
    auto_detected = Column(Boolean, default=False)
    promoted_to_db = Column(Boolean, default=False)  # Track if promoted


class AddressFormat(Base):
    """Static cryptocurrency address format reference table."""
    __tablename__ = "address_formats"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    chain = Column(String(100), nullable=False, index=True)
    symbol = Column(String(20), nullable=False, index=True)
    family = Column(String(80), nullable=False, index=True)
    address_type = Column(String(120), nullable=False, index=True)
    prefix = Column(String(80), default="")
    min_length = Column(Integer, nullable=False)
    max_length = Column(Integer, nullable=False)
    encoding = Column(String(80), nullable=False)
    checksum = Column(String(120), default="None")
    traceability = Column(String(120), default="Public Blockchain")
    privacy_level = Column(String(80), default="Transparent")
    supported = Column(String(40), default="Unsupported", index=True)
    notes = Column(Text, default="")
    example = Column(String(220), default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Organization(Base):
    """Multi-tenant workspace organization."""
    __tablename__ = "organizations"

    id = Column(String(64), primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    plan = Column(String(30), default="pilot")
    created_at = Column(Float, nullable=False)


class User(Base):
    """Investigator / admin user with role-based access control and OIDC mapping."""
    __tablename__ = "users"

    id = Column(String(64), primary_key=True, index=True)
    org_id = Column(String(64), default="org_default", index=True, nullable=False)
    email = Column(String(180), unique=True, index=True, nullable=False)
    name = Column(String(120), default="")
    role = Column(String(20), default="analyst", nullable=False)  # admin | lead | analyst | viewer
    password_hash = Column(String(200), default="")
    oidc_sub = Column(String(180), nullable=True, index=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(Float, nullable=False)


class ApiKeyRecord(Base):
    """Scoped API keys bound to an organization and user."""
    __tablename__ = "api_keys"

    id = Column(String(64), primary_key=True, index=True)
    org_id = Column(String(64), default="org_default", index=True, nullable=False)
    user_id = Column(String(64), index=True, nullable=True)
    name = Column(String(100), default="API Key")
    key_prefix = Column(String(20), index=True, nullable=False)
    key_hash = Column(String(64), unique=True, index=True, nullable=False)
    scopes = Column(JSON, default=list)
    last_used_at = Column(Float, nullable=True)
    revoked_at = Column(Float, nullable=True)
    created_at = Column(Float, nullable=False)


class CaseGraph(Base):
    """Saved versioned investigation graph canvas states inside a case."""
    __tablename__ = "case_graphs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    org_id = Column(String(64), default="org_default", index=True)
    case_id = Column(Integer, index=True, nullable=False)
    name = Column(String(160), nullable=False)
    state_json = Column(JSON, default=dict)
    created_by = Column(String(120), default="analyst")
    version = Column(Integer, default=1)
    created_at = Column(Float, nullable=False)


class WatchlistRule(Base):
    """Monitored addresses and trigger conditions (`plan.md` §8.2)."""
    __tablename__ = "watchlist_rules"

    id = Column(String(64), primary_key=True, index=True)
    org_id = Column(String(64), default="org_default", index=True)
    address = Column(String(100), index=True, nullable=False)
    chain = Column(String(30), default="ETH")
    label = Column(String(160), default="")
    rule_type = Column(String(50), default="outgoing_tx")  # outgoing_tx | large_value | exchange_mixer | dormancy | sanctioned
    threshold_usd = Column(Float, default=1000.0)
    webhook_url = Column(String(300), default="")
    is_active = Column(Boolean, default=True)
    created_by = Column(String(120), default="analyst")
    created_at = Column(Float, nullable=False)


class WatchlistAlert(Base):
    """Evidence-hashed alert event produced by watchlist rule evaluation."""
    __tablename__ = "watchlist_alerts"

    id = Column(String(64), primary_key=True, index=True)
    rule_id = Column(String(64), index=True, nullable=False)
    org_id = Column(String(64), default="org_default", index=True)
    address = Column(String(100), index=True, nullable=False)
    chain = Column(String(30), default="ETH")
    tx_hash = Column(String(120), default="")
    severity = Column(String(20), default="HIGH")
    summary = Column(Text, default="")
    detail = Column(JSON, default=dict)
    evidence_hash = Column(String(64), nullable=False)
    acknowledged = Column(Boolean, default=False)
    created_at = Column(Float, nullable=False)


class HistoricalPriceCache(Base):
    """Cached historical USD prices keyed by asset + UTC day bucket."""
    __tablename__ = "historical_price_cache"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    asset_key = Column(String(80), index=True, nullable=False)
    day_ts = Column(Integer, index=True, nullable=False)
    usd_price = Column(Float, nullable=False)
    source = Column(String(60), nullable=False)
    fetched_at = Column(Float, nullable=False)


class EvidenceObject(Base):
    """Immutable upstream provider responses for forensic reproducibility."""
    __tablename__ = "evidence_objects"

    id = Column(String(32), primary_key=True, index=True)
    org_id = Column(String(64), default="org_default", index=True)
    scan_id = Column(String(80), index=True, nullable=True)
    provider = Column(String(50), nullable=False, index=True)
    endpoint = Column(String(200), nullable=False)
    request_hash = Column(String(64), nullable=False)
    response_sha256 = Column(String(64), nullable=False, index=True)
    raw_payload = Column(JSON, default=dict)
    fetched_at = Column(Float, nullable=False)


class AuditLog(Base):
    """Append-only hash-chained audit trail."""
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    org_id = Column(String(64), default="org_default", index=True)
    action = Column(String(80), nullable=False, index=True)
    method = Column(String(10), nullable=False)
    path = Column(String(200), nullable=False)
    status_code = Column(Integer, nullable=False)
    actor = Column(String(100), default="system")
    detail = Column(JSON, default=dict)
    prev_hash = Column(String(64), nullable=False)
    row_hash = Column(String(64), nullable=False, index=True)
    ts = Column(Float, nullable=False, index=True)


