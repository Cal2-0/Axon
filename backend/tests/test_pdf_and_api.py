import time

from database.models import Case, CaseNote, InvestigationLog, VerificationReport
from modules.report_generator import generate_case_pdf_report, generate_pdf_report


def test_pdf_generator_escapes_xml_and_renders_all_report_types(db_session):
    now = time.time()

    # 1. Wallet report with malicious XML characters in examiner/factors
    w_addr = "0x1111111111111111111111111111111111111111"
    w_payload = {
        "identity": {
            "address": w_addr,
            "txCount": 5,
            "walletType": "EOA",
            "nativeSymbol": "ETH",
            "nativeBalance": "2.5000",
            "nativeUsdValue": 7500.0,
            "firstTxDate": "2024-01-01",
            "lastTxDate": "2025-01-01",
            "walletAgeDays": "366 days",
            "entityClass": "Normal <EOA> & Test",
        },
        "risk": {
            "score": 45,
            "label": "MEDIUM",
            "factors": [{"reason": "Suspicious <tag> & transfer", "layer": "L1", "confidence": "High", "source": "Test"}],
            "analyticalSynthesis": {"verdict": "MEDIUM RISK & <review>", "hypothesis": "Test <hypothesis>"},
        },
        "transactions": [
            {"hash": "0xabc123", "from": w_addr, "to": "0x2222222222222222222222222222222222222222", "value": "1000000000000000000", "timeStamp": "1704067200", "input": "0x"}
        ],
        "graph": {"nodes": [{"id": w_addr, "type": "target", "risk": 45}, {"id": "0x2222222222222222222222222222222222222222", "type": "default", "risk": 10}], "edges": []},
        "report_metadata": {"examiner_name": "Agent <Smith> & Co", "agency": "Cyber <Lab>", "node_sources": ["Etherscan v2"]},
    }
    db_session.add(InvestigationLog(entity_address=w_addr, entity_type="wallet", chain="ETH", scan_timestamp=now, risk_score=45, entity_class="Normal", triggered_signals=[], scan_depth="quick", raw_data=w_payload))
    db_session.add(VerificationReport(report_id="AXON-W-TEST-1", report_hash="a" * 64, entity_address=w_addr, entity_type="wallet", risk_score=45, scan_timestamp=now, scan_depth="quick"))

    # 2. Contract report (ensures info/identity verified & granular goplus checks render)
    c_addr = "0xdac17f958d2ee523a2206206994597c13d831ec7"
    c_payload = {
        "identity": {"address": c_addr, "verified": True, "compiler": "v0.4.18", "txCountSample": 50},
        "info": {"tokenName": "Tether <USD>", "verified": True, "compiler": "v0.4.18", "is_proxy": False},
        "risk": {"score": 15, "label": "LOW", "factors": ["Trusted stablecoin contract"]},
        "goplus": {"overall": "LOW", "checks": [{"name": "Honeypot Detection", "status": "OK", "detail": "Not a honeypot"}]},
        "slither": [{"name": "Pragma <0.4", "severity": "Info", "description": "Old compiler & version"}],
    }
    db_session.add(InvestigationLog(entity_address=c_addr, entity_type="contract", chain="ETH", scan_timestamp=now, risk_score=15, entity_class="STABLECOIN", triggered_signals=[], scan_depth="quick", raw_data=c_payload))
    db_session.add(VerificationReport(report_id="AXON-C-TEST-1", report_hash="b" * 64, entity_address=c_addr, entity_type="contract", risk_score=15, scan_timestamp=now, scan_depth="quick"))

    # 3. Bulk batch report (with similarity_matrix matching clustering.py schema)
    b_id = "batch-test-123"
    b_payload = {
        "summary": {"CRITICAL": 1, "HIGH": 0, "MEDIUM": 0, "LOW": 1},
        "results": [
            {"address": w_addr, "score": 85, "label": "CRITICAL", "data": {"risk": {"score": 85, "label": "CRITICAL"}}},
        ],
        "errors": [{"address": "bad<addr>", "error": "Invalid <format> & checksum"}],
        "intelligence": {
            "priority_queue": [{"address": w_addr, "risk_score": 85, "reason": "Sanctioned <actor>"}],
            "similarity_matrix": [{"wallet_a": w_addr, "wallet_b": c_addr, "score": 0.75, "shared_count": 3}],
        },
    }
    db_session.add(InvestigationLog(entity_address=b_id, entity_type="bulk_batch", chain="mixed", scan_timestamp=now, risk_score=85, entity_class="Bulk", triggered_signals=[], scan_depth="quick", raw_data=b_payload))
    db_session.add(VerificationReport(report_id="AXON-B-TEST-1", report_hash="c" * 64, entity_address=b_id, entity_type="bulk_batch", risk_score=85, scan_timestamp=now, scan_depth="quick"))

    # 4. Case dossier with XML-unsafe notes
    case = Case(case_number="CASE-2026-999", title="Operation <Phoenix> & Trace", description="Testing <XML> safety", created_at=now, status="Open", priority="P1", category="General", tags=[])
    db_session.add(case)
    db_session.flush()
    db_session.add(CaseNote(case_id=case.id, content="Note with <script>alert(1)</script> & 1 < 2", created_at=now))
    db_session.commit()

    for rid in ("AXON-W-TEST-1", "AXON-C-TEST-1", "AXON-B-TEST-1"):
        pdf = generate_pdf_report(rid, db_session)
        assert pdf.startswith(b"%PDF-")
        assert len(pdf) > 1000

    case_pdf = generate_case_pdf_report(case.id, db_session)
    assert case_pdf.startswith(b"%PDF-")
    assert len(case_pdf) > 1000


def test_api_routes_auth_cases_logs_and_verification(client, db_session, monkeypatch):
    # Health is always public
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # API key auth check
    monkeypatch.setenv("AXON_API_KEY", "super-secret-axon-key")
    assert client.get("/cases/").status_code == 401
    assert client.get("/cases/", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/cases/", headers={"X-API-Key": "super-secret-axon-key"}).status_code == 200
    assert client.get("/health").status_code == 200
    monkeypatch.delenv("AXON_API_KEY", raising=False)

    # Case CRUD + logs search + verify endpoint
    create_res = client.post("/cases/", json={"title": "Test Case", "priority": "P1", "category": "General"})
    assert create_res.status_code == 200
    case_id = create_res.json()["id"]

    list_res = client.get("/cases/")
    assert list_res.status_code == 200
    assert any(c["id"] == case_id for c in list_res.json())

    # Logs search (ensures JSON column text cast works cleanly)
    log_entry = InvestigationLog(
        entity_address="0x9999999999999999999999999999999999999999",
        entity_type="wallet",
        chain="ETH",
        scan_timestamp=time.time(),
        risk_score=75,
        entity_class="Suspect Wallet",
        triggered_signals=[{"reason": "Tornado mixer overlap", "icon": "🌀", "layer": "L2"}],
        scan_depth="quick",
        case_id=case_id,
        raw_data={"identity": {"address": "0x9999999999999999999999999999999999999999", "txCount": 1}, "risk": {"score": 75}},
    )
    db_session.add(log_entry)
    db_session.commit()

    search_res = client.get("/logs/search?q=Tornado")
    assert search_res.status_code == 200
    assert search_res.json()["total"] == 1

    # Bulk validation rejects empty and >100
    assert client.post("/scan/bulk", json={"addresses": []}).status_code == 422
    assert client.post("/scan/bulk", json={"addresses": ["0x" + "1" * 40] * 101}).status_code == 422

    # Verify check diagnostics (H-4)
    from core.scoring import attach_report_metadata, persist_scan_artifacts
    payload = {"identity": {"address": "0xaaaa", "txCount": 1}, "risk": {"score": 10}}
    meta = attach_report_metadata(payload, prefix="AXON-W", address="0xaaaa", scan_timestamp=time.time(), node_sources=["Test"])
    persist_scan_artifacts(
        db_session,
        address="0xaaaa",
        entity_type="wallet",
        chain="ETH",
        scan_depth="quick",
        risk_score=10,
        entity_class="Normal EOA",
        triggered_signals=[],
        response_data=payload,
        report_metadata=meta,
        scan_timestamp=time.time(),
    )

    ver_res = client.get(f"/verify/{meta['report_id']}")
    assert ver_res.status_code == 200
    assert ver_res.json()["integrity_status"] == "VERIFIED"

    tamper_res = client.post("/verify/check", json={"report_id": meta["report_id"], "submitted_hash": "0" * 64})
    assert tamper_res.status_code == 200
    assert tamper_res.json()["matched"] is False
    assert tamper_res.json()["diagnostic"]["possible_causes"]
