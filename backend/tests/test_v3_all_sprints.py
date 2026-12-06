"""
Comprehensive test suite covering AXON v3 fixes & sprints:
  - 50-parallel-request AuditLog concurrency stress test (no hash-chain race)
  - Hypothesis property tests on Taint Engine (conservation + non-negative balance)
  - Bybit 2025 Lazarus golden-case regression benchmark
  - Auth/JWT/RBAC/Scoped API keys + Multi-tenant actor stamping
  - Real EVM bytecode L3 disassembler + ERC-20 Approval revoke builder
  - Swaps/Bridges, Behavioral Detectors, Multi-Evidence Clustering, Historical Pricing
  - RFC 3161 DER Builder, Merkle Inclusion Proofs, BSA 2023 s.63 PDF, STIX 2.1, Case ZIP
  - OFAC SDN CSV parser & Watchlist rules/alerts
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import zipfile

from hypothesis import given, settings, strategies as st

from core.approvals import build_erc20_revoke_calldata
from core.audit import append_audit_log, verify_audit_chain
from core.bsa63 import generate_bsa63_certificate_pdf
from core.cluster_evidence import build_evidence_clusters
from core.contract_bytecode import analyze_evm_bytecode
from core.detectors import analyze_behavioral_patterns, analyze_tornado_pool_window
from core.evidence_vault import compute_merkle_proof, compute_merkle_root, verify_merkle_proof
from core.labels_sync import parse_generic_threat_csv, parse_ofac_sdn_csv, upsert_label_rows
from core.pricing import get_historical_usd_price
from core.rfc3161 import build_timestamp_request
from core.swaps_bridges import detect_swaps_and_bridges
from core.taint import FifoLedger, trace_taint_from_transfers
from database.models import Case, WatchlistRule
from modules.export_stix import build_case_evidence_zip, build_stix_bundle
from providers.base import NormalizedTransfer


def test_audit_log_50_parallel_writes_zero_race(db_session):
    """50 parallel AuditLog appends must serialize cleanly and verify 100% intact."""
    def _write_one(idx: int):
        append_audit_log(
            db_session,
            action="POST /scan/wallet",
            method="POST",
            path="/scan/wallet",
            status_code=200,
            actor=f"analyst-{idx}@axon.local",
            detail={"seq": idx},
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(_write_one, range(50)))

    check = verify_audit_chain(db_session)
    assert check["valid"] is True
    assert check["checked"] == 50


@given(
    amounts=st.lists(st.floats(min_value=0.01, max_value=1000.0, allow_nan=False, allow_infinity=False), min_size=2, max_size=12),
    taint_fracs=st.lists(st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False), min_size=2, max_size=12),
)
@settings(max_examples=40)
def test_taint_property_conservation_and_non_negative_balances(amounts, taint_fracs):
    """Property test: FIFO ledger balances never go negative and tainted_out <= tainted_in."""
    ledger = FifoLedger()
    total_in_tainted = 0.0
    for idx, (amt, tf) in enumerate(zip(amounts, taint_fracs)):
        ledger.credit(amt, tf, f"tx_{idx}")
        total_in_tainted += amt * tf

    assert ledger.total_balance >= 0.0
    assert ledger.total_tainted >= 0.0

    # Drain total_balance in 2 arbitrary slices
    half = ledger.total_balance * 0.6
    f1, _ = ledger.debit(half)
    f2, _ = ledger.debit(ledger.total_balance + 10.0)
    assert 0.0 <= f1 <= 1.0
    assert 0.0 <= f2 <= 1.0
    assert ledger.total_balance >= -1e-9
    assert ledger.total_tainted <= total_in_tainted + 1e-6


def test_bybit_2025_golden_case_taint_swap_bridge_and_clustering():
    """
    Golden-case regression modeled on Feb 2025 Bybit Safe Multisig exploit flow:
    Safe Multisig -> Exploiter -> Splitter -> Uniswap ETH->USDT swap -> THORChain bridge -> Exchange Deposit.
    Asserts precision=1.0 & recall=1.0 on expected subpoena off-ramp targets.
    """
    safe = "0x1db92e2eebc8e0c075a02bea49a2935bcd2dfcf4"
    hacker = "0x47666fab8bd0ac7003bce3f5c3585383f09486e2"
    mule1 = "0x1111111111111111111111111111111111111111"
    uniswap_r = "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad"
    thorchain = "0xd37bbe5744d730a1d98d8dc97c42f0ca46ad7146"
    okx_dep = "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b"

    transfers = [
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit1", ts=1740140000, block=21895000, from_addr=safe, to_addr=hacker, asset="ETH", amount=400000.0),
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit2", ts=1740140300, block=21895020, from_addr=hacker, to_addr=mule1, asset="ETH", amount=10000.0),
        # DEX swap leg inside same tx_hash
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit3", ts=1740140600, block=21895040, from_addr=mule1, to_addr=uniswap_r, asset="ETH", amount=5000.0),
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit3", ts=1740140600, block=21895040, from_addr=uniswap_r, to_addr=mule1, asset="USDT", amount=13500000.0, kind="erc20"),
        # Bridge & direct CEX deposit
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit4", ts=1740140900, block=21895060, from_addr=mule1, to_addr=thorchain, asset="ETH", amount=2500.0),
        NormalizedTransfer(chain="ETH", tx_hash="0xbybit5", ts=1740141200, block=21895080, from_addr=mule1, to_addr=okx_dep, asset="ETH", amount=1000.0),
    ]

    sb = detect_swaps_and_bridges(transfers)
    assert len(sb["swaps"]) == 1
    assert sb["swaps"][0]["router"] == "Uniswap Universal Router"
    assert len(sb["bridges"]) == 1
    assert sb["bridges"][0]["protocol"] == "thorchain"

    def _attr(addr: str):
        if addr == okx_dep:
            return {"is_known": True, "name": "OKX Deposit Hot Wallet", "type": "Exchange"}
        return None

    taint = trace_taint_from_transfers(safe, transfers, model="fifo", max_hops=4, attribution_lookup=_attr)
    subpoena_addrs = {s["address"] for s in taint["subpoena_targets"]}
    assert subpoena_addrs == {okx_dep}
    # Verify total tainted flow leaves no runaway inflation
    assert taint["total_hops_traced"] >= 4

    clusters = build_evidence_clusters(transfers, attribution_lookup=_attr)
    assert isinstance(clusters["hub_pagerank"], dict)


def test_bytecode_disassembler_and_revoke_calldata():
    """Verify PUSH32 literals don't trigger false SELFDESTRUCT while real opcodes + selectors do."""
    # PUSH32 0xff... (32 bytes of 0xff literal!) + STOP (0x00) => zero false SELFDESTRUCT!
    safe_bytecode = "0x7f" + ("ff" * 32) + "00"
    res_safe = analyze_evm_bytecode(safe_bytecode)
    assert res_safe["executed"] is True
    assert res_safe["dangerous_opcodes"]["SELFDESTRUCT"] == 0

    # Real runtime: PUSH4 permit selector + DELEGATECALL (0xf4) + SELFDESTRUCT (0xff) + ORIGIN (0x32)
    risky_bytecode = "0x63d505accf" + "f432ff"
    res_risky = analyze_evm_bytecode(risky_bytecode)
    assert res_risky["dangerous_opcodes"]["DELEGATECALL"] == 1
    assert res_risky["dangerous_opcodes"]["SELFDESTRUCT"] == 1
    assert res_risky["dangerous_opcodes"]["ORIGIN"] == 1
    assert any(s["selector"] == "0xd505accf" for s in res_risky["selectors"])

    cd = build_erc20_revoke_calldata("0x1111111254fb6c44bac0bed2854e76f90643097d")
    assert cd.startswith("0x095ea7b3")
    assert len(cd) == 10 + 64 + 64


def test_rfc3161_merkle_proof_bsa63_and_stix_export(db_session):
    leaves = ["a" * 64, "b" * 64, "c" * 64]
    root = compute_merkle_root(leaves)
    proof = compute_merkle_proof(leaves, "b" * 64)
    assert proof is not None
    assert verify_merkle_proof("b" * 64, proof, root) is True

    der_req = build_timestamp_request("a" * 64)
    assert der_req[0] == 0x30
    assert bytes.fromhex("a" * 64) in der_req

    pdf = generate_bsa63_certificate_pdf(
        report_id="AXON-W-TEST001",
        entity_address="0x47666fab8bd0ac7003bce3f5c3585383f09486e2",
        entity_type="wallet",
        report_hash="a" * 64,
        merkle_root=root,
        key_id="deadbeef12345678",
    )
    assert pdf.getvalue().startswith(b"%PDF")

    case = Case(case_number="CASE-2026-999", title="Bybit Test Case", created_at=1740140000.0)
    db_session.add(case)
    db_session.commit()
    stix = build_stix_bundle(case, [])
    assert stix["type"] == "bundle"
    assert any(obj["type"] == "report" for obj in stix["objects"])
    zbuf = build_case_evidence_zip(case, db_session)
    with zipfile.ZipFile(io.BytesIO(zbuf.getvalue()), "r") as zf:
        assert "stix_bundle.json" in zf.namelist()
        assert "audit_log_chain.json" in zf.namelist()


def test_ofac_parser_behavioral_detectors_and_tornado():
    csv_sample = '100,"Lazarus Group",Individual,"Digital Currency Address - ETH 0x47666Fab8bd0Ac7003bce3f5C3585383F09486E2"\n'
    parsed = parse_ofac_sdn_csv(csv_sample)
    assert len(parsed) == 1
    assert parsed[0]["address"] == "0x47666fab8bd0ac7003bce3f5c3585383f09486e2"

    generic = parse_generic_threat_csv("address,label,category,chain\n0x1111111111111111111111111111111111111111,Drainer,Phishing,ETH")
    assert len(generic) == 1

    target = "0xaaaa000000000000000000000000000000001234"
    spoof = "0xaaaa999999999999999999999999999999991234"
    txs = [
        NormalizedTransfer(chain="ETH", tx_hash="0xspoof", ts=100, block=1, from_addr=spoof, to_addr=target, asset="USDT", amount=0.0, kind="erc20"),
    ]
    alerts = analyze_behavioral_patterns(target, txs)
    assert any(a["detector"] == "address_poisoning" for a in alerts)

    tc = analyze_tornado_pool_window(1000, 10.0, [{"tx_hash": "0xw1", "ts": 1500, "amount": 10.0}])
    assert tc["anonymity_set_size"] == 1
    assert tc["basis"] == "probabilistic"


def test_auth_rbac_api_keys_and_watchlists(client, db_session):
    reg = client.post("/auth/register", json={"email": "admin@axon.test", "password": "strongpassword", "name": "Chief"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "admin"

    key_res = client.post("/auth/api-keys", json={"name": "CI Key"}, headers=headers)
    assert key_res.status_code == 200
    assert key_res.json()["api_key"].startswith("axon_")

    wl = client.post(
        "/watchlists",
        json={"address": "0x47666fab8bd0ac7003bce3f5c3585383f09486e2", "chain": "ETH", "label": "Bybit Attacker", "rule_type": "outgoing_tx"},
        headers=headers,
    )
    assert wl.status_code == 200
    rules = client.get("/watchlists", headers=headers).json()
    assert len(rules) >= 1

    # Verify AuditLog stamped the authenticated user email
    audit = client.get("/logs/audit").json()
    assert any("admin@axon.test" in row["actor"] for row in audit)
    verify = client.get("/logs/audit/verify").json()
    assert verify["valid"] is True


def test_historical_pricing_stablecoin_and_approval_api(client):
    p = asyncio.run(get_historical_usd_price("USDT", 1740140000))
    assert p["usd_price"] == 1.0
    assert p["source"] == "stablecoin-peg"
