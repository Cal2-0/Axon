import asyncio
from unittest.mock import AsyncMock, MagicMock

from core.audit import append_audit_log, verify_audit_chain
from core.evidence_vault import (
    compute_merkle_root,
    record_evidence,
    sign_report_hash,
    verify_report_signature,
)
from core.taint import FifoLedger, trace_taint_from_transfers
from database.models import AuditLog, EvidenceObject
from modules import ai_analyst, contract_scanner
from providers.base import NormalizedTransfer
from providers.bitquery_provider import BitqueryProvider


def test_fifo_ledger_and_taint_conservation():
    ledger = FifoLedger()
    ledger.credit(10.0, 1.0, "tx_bad")   # 10 tainted
    ledger.credit(10.0, 0.0, "tx_clean") # 10 clean

    # First debit of 10 comes strictly from tainted lot (100% tainted)
    frac1, origins1 = ledger.debit(10.0)
    assert frac1 == 1.0
    assert origins1 == ["tx_bad"]

    # Second debit of 10 comes strictly from clean lot (0% tainted)
    frac2, origins2 = ledger.debit(10.0)
    assert frac2 == 0.0
    assert origins2 == []

    # Graph taint test across poison, haircut, fifo with exchange circuit breaker
    src = "0xaaaa000000000000000000000000000000000001"
    mule = "0xbbbb000000000000000000000000000000000002"
    exch = "0x28c6c06298d514db089934071355e5743bf21d60"
    other = "0xcccc000000000000000000000000000000000003"

    transfers = [
        NormalizedTransfer(chain="ETH", tx_hash="0x1", ts=100, block=1, from_addr=src, to_addr=mule, asset="ETH", amount=10.0),
        NormalizedTransfer(chain="ETH", tx_hash="0x2", ts=200, block=2, from_addr=other, to_addr=mule, asset="ETH", amount=10.0),
        NormalizedTransfer(chain="ETH", tx_hash="0x3", ts=300, block=3, from_addr=mule, to_addr=exch, asset="ETH", amount=10.0),
        # Outflow from known exchange should be stopped by attribution circuit breaker
        NormalizedTransfer(chain="ETH", tx_hash="0x4", ts=400, block=4, from_addr=exch, to_addr=other, asset="ETH", amount=5.0),
    ]

    def _attr(addr):
        if addr == exch:
            return {"is_known": True, "name": "Binance Hot 14", "type": "Exchange"}
        return None

    fifo_res = trace_taint_from_transfers(src, transfers, model="fifo", max_hops=3, attribution_lookup=_attr)
    assert fifo_res["model"] == "fifo"
    assert len(fifo_res["subpoena_targets"]) == 1
    assert fifo_res["subpoena_targets"][0]["entity_name"] == "Binance Hot 14"
    # Hop from exchange -> other must NOT appear in flow_table
    assert all(row["from"] != exch for row in fifo_res["flow_table"])

    haircut_res = trace_taint_from_transfers(src, transfers, model="haircut", max_hops=3, attribution_lookup=_attr)
    exch_row = [r for r in haircut_res["flow_table"] if r["to"] == exch][0]
    assert exch_row["taint_pct"] == 50.0

    poison_res = trace_taint_from_transfers(src, transfers, model="poison", max_hops=3, attribution_lookup=_attr)
    exch_row_p = [r for r in poison_res["flow_table"] if r["to"] == exch][0]
    assert exch_row_p["taint_pct"] == 100.0


def test_evidence_vault_merkle_and_ed25519_signature(db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("AXON_ED25519_KEY_PATH", str(tmp_path / "test_ed25519.pem"))

    ev1 = record_evidence(
        db_session,
        scan_id="scan_1",
        provider="etherscan",
        endpoint="v2/account/txlist",
        request_params={"address": "0x123"},
        raw_payload={"status": "1", "result": []},
    )
    ev2 = record_evidence(
        db_session,
        scan_id="scan_1",
        provider="bitquery",
        endpoint="graphql",
        request_params={"address": "0x123"},
        raw_payload={"data": {}},
    )
    assert db_session.query(EvidenceObject).count() == 2

    root1 = compute_merkle_root([ev1.response_sha256, ev2.response_sha256])
    root2 = compute_merkle_root([ev2.response_sha256, ev1.response_sha256])
    assert root1 == root2
    assert len(root1) == 64

    sig = sign_report_hash(root1)
    assert sig["algorithm"] == "Ed25519"
    assert verify_report_signature(root1, sig["signature_hex"], sig["public_key_hex"]) is True
    # Tampered hash must fail signature verification
    assert verify_report_signature("f" * 64, sig["signature_hex"], sig["public_key_hex"]) is False


def test_audit_log_hash_chain_detects_tampering(db_session):
    append_audit_log(db_session, action="CREATE CASE", method="POST", path="/cases/", status_code=200)
    append_audit_log(db_session, action="RUN SCAN", method="POST", path="/scan/wallet", status_code=200)
    assert verify_audit_chain(db_session)["valid"] is True

    # Tamper with first audit row
    first = db_session.query(AuditLog).order_by(AuditLog.id.asc()).first()
    first.status_code = 500
    db_session.commit()

    res = verify_audit_chain(db_session)
    assert res["valid"] is False
    assert res["broken_at_id"] == first.id


def test_bitquery_provider_and_xai_fallback(db_session, monkeypatch):
    monkeypatch.setenv("BITQUERY_API_KEY", "test_bq_key")
    bq = BitqueryProvider()
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "data": {
            "ethereum": {
                "transfers": [
                    {
                        "transaction": {"hash": "0xbqtx1"},
                        "block": {"height": 19000000, "timestamp": {"unixtime": 1705000000}},
                        "sender": {"address": "0x1111111111111111111111111111111111111111"},
                        "receiver": {"address": "0x2222222222222222222222222222222222222222"},
                        "currency": {"symbol": "USDT", "address": "0xdac17f958d2ee523a2206206994597c13d831ec7"},
                        "amount": 2500.0,
                        "amount_usd": 2500.0,
                    }
                ]
            }
        }
    }
    monkeypatch.setattr("providers.bitquery_provider.http_manager.post_json", AsyncMock(return_value=fake_resp))

    transfers = asyncio.run(
        bq.get_transfers("0x1111111111111111111111111111111111111111", chain="ETH", vault_db=db_session)
    )
    assert len(transfers) == 1
    assert transfers[0].asset == "USDT"
    assert transfers[0].kind == "erc20"
    assert db_session.query(EvidenceObject).filter(EvidenceObject.provider == "bitquery").count() == 1

    # Test xAI fallback when Groq/OpenRouter unavailable
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY1", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("XAI_API_KEY", "test_xai_key")
    xai_resp = MagicMock()
    xai_resp.status_code = 200
    xai_resp.json.return_value = {
        "choices": [{"message": {"content": '{"hypothesis": "xAI ok", "mitre_tag": "N/A", "verdict": "LOW RISK"}'}}]
    }
    monkeypatch.setattr("modules.ai_analyst.http_manager.post_json", AsyncMock(return_value=xai_resp))
    ai_res = asyncio.run(ai_analyst.generate_summary("Test prompt"))
    assert ai_res["hypothesis"] == "xAI ok"


def test_v3_routes_taint_jobs_and_audit(client, monkeypatch):
    # Rename verification
    checks = contract_scanner.regex_pattern_checks("contract Test { function f() public { tx.origin; } }")
    assert any("tx.origin" in c["name"] for c in checks)

    # Taint endpoint with mocked EtherscanProvider
    sample = [
        NormalizedTransfer(
            chain="ETH",
            tx_hash="0xtaint1",
            ts=1700000000,
            block=1,
            from_addr="0x1111111111111111111111111111111111111111",
            to_addr="0x28c6c06298d514db089934071355e5743bf21d60",
            asset="ETH",
            amount=4.2,
        )
    ]
    monkeypatch.setattr("routers.scan.EtherscanProvider.get_transfers", AsyncMock(return_value=sample))
    taint_res = client.post(
        "/scan/trace/taint",
        json={"address": "0x1111111111111111111111111111111111111111", "model": "fifo"},
    )
    assert taint_res.status_code == 200
    body = taint_res.json()
    assert body["model"] == "fifo"
    assert len(body["subpoena_targets"]) == 1

    # Audit endpoint records mutating POST above and verifies hash chain
    audit_verify = client.get("/logs/audit/verify")
    assert audit_verify.status_code == 200
    assert audit_verify.json()["valid"] is True
    assert audit_verify.json()["checked"] >= 1

    # Async scan job creation + cancellation
    job_res = client.post(
        "/scan/jobs",
        json={"address": "0x1111111111111111111111111111111111111111", "kind": "wallet", "depth": "quick"},
    )
    assert job_res.status_code == 200
    job_id = job_res.json()["job_id"]
    del_res = client.delete(f"/scan/jobs/{job_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "cancelled"
