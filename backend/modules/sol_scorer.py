"""
Axon Backend — Solana Scorer Module
Dedicated 5-Layer Behavioral Forensic Engine for Solana with ATA Resolution & Base58 Preservation.
"""
import asyncio
import logging
import math
import time
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from core.address_utils import normalize_address, truncate_address
from core.config import get_helius_key
from core.http_client import http_manager
from core.pricing import get_token_usd_price
from core.scoring import (
    apply_demo_override_if_enabled,
    attach_report_metadata,
    persist_scan_artifacts,
    risk_label,
)
from database.models import MaliciousWallet
from modules.ai_analyst import analyze_entity, generate_dual_quick_ratings
from modules.coin_identifier import resolve_chain_identity
from modules.osint_scraper import run_osint_scan
from modules.wallet_scorer import _compute_dormancy_persistence, _compute_l5_deterministic

logger = logging.getLogger("axon.sol_scorer")

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT_MINT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
SYSTEM_PROGRAM = "11111111111111111111111111111111"


def _rpc_url() -> str:
    key = get_helius_key()
    return f"https://mainnet.helius-rpc.com/?api-key={key}" if key else "https://api.mainnet-beta.solana.com"


def _rpc_provider() -> str:
    return "helius" if get_helius_key() else "solana_rpc"


async def check_account_info(address: str) -> Optional[dict]:
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo", "params": [address, {"encoding": "jsonParsed"}]}
    resp = await http_manager.post_json(_rpc_url(), provider=_rpc_provider(), json_body=payload, timeout=10.0, retries=1)
    if resp is not None and resp.status_code == 200:
        return (resp.json().get("result") or {}).get("value")
    return None


async def fetch_sol_balance(address: str) -> float:
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": [address]}
    resp = await http_manager.post_json(_rpc_url(), provider=_rpc_provider(), json_body=payload, timeout=10.0, retries=1)
    if resp is not None and resp.status_code == 200:
        data = resp.json()
        val = (data.get("result") or {}).get("value")
        if val is not None:
            return val / 10**9
    return 0.0


async def fetch_ata_balance(address: str, mint: str) -> float:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTokenAccountsByOwner",
        "params": [address, {"mint": mint}, {"encoding": "jsonParsed"}],
    }
    resp = await http_manager.post_json(_rpc_url(), provider=_rpc_provider(), json_body=payload, timeout=10.0, retries=1)
    if resp is not None and resp.status_code == 200:
        total = 0.0
        accounts = (resp.json().get("result") or {}).get("value", [])
        for acc in accounts:
            info = (acc.get("account") or {}).get("data", {}).get("parsed", {}).get("info", {})
            amt = (info.get("tokenAmount") or {}).get("uiAmount", 0.0)
            if amt:
                total += float(amt)
        return total
    return 0.0


async def fetch_sol_txs(address: str) -> Tuple[list, str]:
    key = get_helius_key()
    if key:
        url = f"https://api.helius.xyz/v0/addresses/{address}/transactions?api-key={key}"
        data = await http_manager.get_json(url, provider="helius", timeout=15.0, retries=1)
        if isinstance(data, list):
            return data, "Helius Enhanced API"

    payload = {"jsonrpc": "2.0", "id": 1, "method": "getSignaturesForAddress", "params": [address, {"limit": 100}]}
    resp = await http_manager.post_json("https://api.mainnet-beta.solana.com", provider="solana_rpc", json_body=payload, timeout=12.0, retries=1)
    if resp is not None and resp.status_code == 200:
        res = resp.json().get("result")
        if isinstance(res, list):
            return res, "Solana Mainnet RPC"
    return [], "Solana RPC Unavailable"


async def scan_sol_wallet(
    address: str,
    db: Session,
    depth: str = "quick",
    case_id: Optional[int] = None,
    examiner_name: str = "AXON Automated Engine",
    agency: str = "",
    case_reference: str = "",
) -> dict:
    canonical_addr = normalize_address(address, "SOL")
    logger.info("Starting Solana scan for %s (depth=%s)", canonical_addr, depth)

    sol_balance, usdc_balance, usdt_balance, tx_res, (sol_price, price_src), acc_info, osint_data, address_intel = await asyncio.gather(
        fetch_sol_balance(canonical_addr),
        fetch_ata_balance(canonical_addr, USDC_MINT),
        fetch_ata_balance(canonical_addr, USDT_MINT),
        fetch_sol_txs(canonical_addr),
        get_token_usd_price("SOL"),
        check_account_info(canonical_addr),
        run_osint_scan(canonical_addr, "Solana"),
        resolve_chain_identity(canonical_addr, ai_fallback=False),
        return_exceptions=True,
    )

    if isinstance(sol_balance, Exception):
        sol_balance = 0.0
    if isinstance(usdc_balance, Exception):
        usdc_balance = 0.0
    if isinstance(usdt_balance, Exception):
        usdt_balance = 0.0
    if isinstance(tx_res, Exception):
        txs, source_name = [], "Solana RPC Unavailable"
    else:
        txs, source_name = tx_res
    if isinstance(sol_price, Exception):
        sol_price, price_src = 150.0, "fallback"
    if isinstance(acc_info, Exception):
        acc_info = None
    if isinstance(osint_data, Exception) or not isinstance(osint_data, dict):
        osint_data = {"summary": {}, "details": {"ens": {}, "reddit": [], "github": [], "twitter": [], "general_web": []}}
    if isinstance(address_intel, Exception) or not isinstance(address_intel, dict):
        address_intel = {"address_type": "SPL Ed25519", "forensic_notes": ""}

    is_pda = False
    if isinstance(acc_info, dict):
        owner = acc_info.get("owner", SYSTEM_PROGRAM)
        executable = bool(acc_info.get("executable", False))
        if owner != SYSTEM_PROGRAM or executable:
            is_pda = True

    tx_count = len(txs)
    graph_nodes = [{"id": canonical_addr, "label": truncate_address(canonical_addr, 8, 4), "type": "target", "risk": 0}]
    graph_edges = []
    existing_node_ids = {canonical_addr}

    signals: List[Tuple[str, str, str]] = []
    l1, l2, l3, l4 = 0.0, 0.0, 0.0, 0.0
    if is_pda:
        entity_class = "Solana PDA / Smart Contract"
        class_modifier = 0.5
    elif tx_count == 0:
        entity_class = "Solana Address — No On-Chain Activity"
        class_modifier = 1.0
    else:
        entity_class = "Normal Solana User"
        class_modifier = 1.0

    timestamps: List[int] = []
    formatted_txs: List[dict] = []
    unique_counterparties = set()
    errors = 0
    priority_fees_paid = 0
    total_recv_sol = 0.0
    total_sent_sol = 0.0

    for tx in txs:
        ts = int(tx.get("timestamp") or tx.get("blockTime") or 0)
        if ts > 0:
            timestamps.append(ts)
        if tx.get("transactionError") or tx.get("err"):
            errors += 1

        sig = tx.get("signature", "")
        fee = int(tx.get("fee") or 0)
        if fee > 5000:
            priority_fees_paid += 1

        tx_from = canonical_addr
        tx_to = "Program Invocation"
        tx_sol = 0.0
        symbol = "SOL"

        native_transfers = tx.get("nativeTransfers") or []
        token_transfers = tx.get("tokenTransfers") or []
        matched = False

        for nt in native_transfers:
            frm = nt.get("fromUserAccount") or ""
            to = nt.get("toUserAccount") or ""
            amt_sol = float(nt.get("amount") or 0) / 10**9
            if frm == canonical_addr or to == canonical_addr:
                if not matched:
                    tx_from = frm or canonical_addr
                    tx_to = to or "Program Account"
                    tx_sol = amt_sol
                    matched = True
                if to == canonical_addr:
                    total_recv_sol += amt_sol
                elif frm == canonical_addr:
                    total_sent_sol += amt_sol
                cp = to if frm == canonical_addr else frm
                if cp and cp != canonical_addr:
                    unique_counterparties.add(cp)
                    if len(graph_edges) < 100:
                        graph_edges.append({"source": frm or canonical_addr, "target": to or canonical_addr, "value": round(amt_sol, 4), "hash": sig})
                    if cp not in existing_node_ids and len(graph_nodes) < 50:
                        graph_nodes.append({"id": cp, "label": truncate_address(cp, 6, 4), "type": "Unknown Wallet", "risk": 10})
                        existing_node_ids.add(cp)

        for tt in token_transfers:
            frm = tt.get("fromUserAccount") or ""
            to = tt.get("toUserAccount") or ""
            tok_amt = float(tt.get("tokenAmount") or 0)
            mint = tt.get("mint", "")
            tok_sym = "USDC" if mint == USDC_MINT else ("USDT" if mint == USDT_MINT else "SPL")
            if frm == canonical_addr or to == canonical_addr:
                if not matched and tok_amt > 0:
                    tx_from = frm or canonical_addr
                    tx_to = to or "Token Account"
                    tx_sol = tok_amt
                    symbol = tok_sym
                    matched = True
                cp = to if frm == canonical_addr else frm
                if cp and cp != canonical_addr:
                    unique_counterparties.add(cp)
                    if cp not in existing_node_ids and len(graph_nodes) < 50:
                        graph_nodes.append({"id": cp, "label": truncate_address(cp, 6, 4), "type": "Unknown Wallet", "risk": 10})
                        existing_node_ids.add(cp)

        formatted_txs.append({
            "hash": sig,
            "blockNumber": str(tx.get("slot", "Pending")),
            "timeStamp": str(ts),
            "from": tx_from,
            "to": tx_to,
            "nativeAmount": f"{tx_sol:.6f}",
            "nativeSymbol": symbol,
            "value": str(int(tx_sol * 10**9)),
            "gasUsed": str(fee),
            "gasPrice": "1",
            "input": "0x",
        })

    denom_txs = max(tx_count, 1)
    error_rate = errors / denom_txs
    priority_fee_ratio = priority_fees_paid / denom_txs
    timestamps.sort()
    duration = (timestamps[-1] - timestamps[0]) if len(timestamps) > 1 else 0

    if not is_pda and tx_count > 0:
        if error_rate > 0.4 and tx_count > 20:
            l1 += 8.0
            signals.append((f"High transaction failure rate ({error_rate:.0%}): Possible sniping bot", "🤖", "L1"))
            entity_class = "Automated Bot / Sniper"
        if priority_fee_ratio > 0.5:
            l1 += 7.0
            signals.append((f"Priority Fee Anomaly: Consistently overpays network fee ({priority_fee_ratio:.0%})", "🏎️", "L1"))
        if duration > 0 and (tx_count / (duration / 86400)) > 100:
            l1 += 9.0
            signals.append(("Tx Frequency Anomaly: >100 tx/day relative to observed span", "📈", "L1"))
        if duration < 3600 and tx_count > 50:
            l1 = max(l1, 15.0)
            signals.append(("Hyper-frequency trading: 50+ txs in <1 hour", "⚡", "L1"))
            entity_class = "High Frequency Bot"
        l1 = min(l1 * (100.0 / 28.0), 100.0)
    elif is_pda:
        signals.append(("PDA Bypass: Address is off-curve / Program. Wallet heuristics skipped.", "📜", "L1"))

    if unique_counterparties:
        l2 = min(math.log10(len(unique_counterparties) + 1) * 18.0, 100.0)
    if duration < 43200 and tx_count > 20:
        l3 = 65.0
        signals.append(("Velocity Spike: Rapid Solana transaction cluster", "⚡", "L3"))

    wallet_db = db.query(MaliciousWallet).filter(MaliciousWallet.address.ilike(canonical_addr)).first()
    if wallet_db:
        if wallet_db.threat_level == "CRITICAL":
            entity_class = "Confirmed Threat Actor"
            class_modifier = 1.5
        else:
            entity_class = "Suspect Wallet"
            class_modifier = 1.3
        l4 = min(100.0, float(wallet_db.risk_score))
        icon = "💥" if wallet_db.threat_level == "CRITICAL" else "⚠️"
        signals.append((f"THREAT DB: {wallet_db.label} — {wallet_db.category}", icon, "L4"))
        if wallet_db.sanctioned:
            l4 = 100.0
            signals.append(("SANCTIONED ENTITY — legally designated threat actor", "🚫", "L4"))

    l1_i, l2_i, l3_i, l4_i = int(round(l1)), int(round(l2)), int(round(l3)), int(round(l4))
    l5_i = _compute_l5_deterministic(l1_i, l2_i, l3_i, l4_i, entity_class, 0.0, 0.0)

    date_counts: Dict[str, int] = {}
    for ts in timestamps:
        day = time.strftime("%Y-%m-%d", time.gmtime(ts))
        date_counts[day] = date_counts.get(day, 0) + 1

    persistence_floor, dormancy_modifier = _compute_dormancy_persistence(timestamps, l1_i, l2_i, l3_i, l4_i, date_counts, 0)
    raw_score = (l1_i * 0.28) + (l2_i * 0.25) + (l3_i * 0.22) + (l4_i * 0.15) + (l5_i * 0.1)
    final_score = max(int(raw_score * class_modifier * dormancy_modifier), persistence_floor)
    final_score = min(max(final_score, 0), 100)

    factors = [
        {"reason": s[0], "icon": s[1], "layer": s[2], "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}
        for s in signals
    ]
    final_score, entity_class, factors = apply_demo_override_if_enabled(canonical_addr, final_score, entity_class, factors)
    if not factors:
        factors = [{"reason": "Standard Solana behavior", "icon": "✅", "layer": "L1", "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}]

    label = risk_label(final_score)

    ai_prompt = (
        f"Analyze SOL wallet {canonical_addr}. PDA: {is_pda}. Tx count: {tx_count}. "
        f"Errors: {errors}. Priority txs: {priority_fees_paid}. Score: {final_score}/100 ({label}). Entity Class: {entity_class}."
    )
    ai_data = await analyze_entity(ai_prompt, depth=depth, entity_type="wallet")
    ai_verdict = ai_data.get("verdict") or f"{label} RISK — deterministic Solana evaluation."

    total_usd_value = (sol_balance * sol_price) + usdc_balance + usdt_balance
    first_date = time.strftime("%Y-%m-%d", time.gmtime(timestamps[0])) if timestamps else "Unavailable"
    last_date = time.strftime("%Y-%m-%d", time.gmtime(timestamps[-1])) if timestamps else "Unavailable"
    wallet_age_days = f"{max(0, int((timestamps[-1] - timestamps[0]) / 86400))} days" if len(timestamps) > 1 else ("0 days" if timestamps else "Unavailable")

    if isinstance(osint_data.get("summary"), dict):
        osint_summary_str = (
            f"Reddit: {osint_data['summary'].get('reddit_mentions', 0)} | "
            f"GitHub: {osint_data['summary'].get('github_mentions', 0)} | "
            f"Web: {osint_data['summary'].get('web_mentions', 0)}"
        )
    else:
        osint_summary_str = str(osint_data.get("summary") or f"AI Assessment: {ai_verdict}")

    osint_details = osint_data.get("details") or {}
    response_data = {
        "shortName": "Solana PDA" if is_pda else "Solana User",
        "tag": label,
        "identity": {
            "address": canonical_addr,
            "explorerLink": f"https://solscan.io/account/{canonical_addr}",
            "nativeBalance": f"{sol_balance:.4f}",
            "ethBalance": f"{sol_balance:.4f} SOL",
            "nativeSymbol": "SOL",
            "nativeUsdValue": round(sol_balance * sol_price, 2),
            "label": "Solana PDA" if is_pda else "Solana Address",
            "tag": label,
            "firstSeen": first_date,
            "lastSeen": last_date,
            "first_tx_date": first_date,
            "last_tx_date": last_date,
            "totalReceived": f"{total_recv_sol:.4f} SOL" if total_recv_sol > 0 else "Unavailable",
            "totalSent": f"{total_sent_sol:.4f} SOL" if total_sent_sol > 0 else "Unavailable",
            "nativeTotalReceived": f"{total_recv_sol:.4f}",
            "nativeTotalSent": f"{total_sent_sol:.4f}",
            "txCount": tx_count,
            "walletAgeDays": wallet_age_days,
            "walletType": "Solana PDA" if is_pda else address_intel.get("address_type", "Solana Address"),
            "wallet_type": "Solana PDA" if is_pda else address_intel.get("address_type", "Solana Address"),
            "uniqueCounterparties": len(unique_counterparties),
            "totalVolumeUSD": f"~${total_usd_value:,.2f}",
            "ethPrice": sol_price,
            "priceSource": price_src,
            "entityClass": entity_class,
            "classModifier": class_modifier,
            "address_intelligence": address_intel,
        },
        "risk": {
            "score": final_score,
            "baseScore": int(raw_score),
            "label": label,
            "mlClassification": "Solana Heuristic",
            "anomalyScore": final_score,
            "layers": {"L1": l1_i, "L2": l2_i, "L3": l3_i, "L4": l4_i, "L5": l5_i},
            "entityClass": entity_class,
            "factors": factors,
            "analyticalSynthesis": {
                "rating": label,
                "hypothesis": ai_data.get("hypothesis", ""),
                "mitre_tag": ai_data.get("mitre_tag", "N/A"),
                "verdict": ai_verdict,
                "confidence": ai_data.get("confidence"),
                "consensus_level": ai_data.get("consensus_level"),
                "judge_reasoning": ai_data.get("judge_reasoning"),
                "prosecution_summary": ai_data.get("prosecution_summary"),
                "defense_summary": ai_data.get("defense_summary"),
                "engine_type": ai_data.get("engine_type", "single"),
            },
        },
        "osint": {
            "summary": osint_summary_str,
            "githubMentions": osint_details.get("github", []),
            "redditMentions": osint_details.get("reddit", []),
            "twitterMentions": osint_details.get("twitter", []),
            "generalWebMentions": osint_details.get("general_web", []),
            "aliases": [],
            "walletMentions": [],
        },
        "exchange": {
            "detected": False,
            "findings": [],
            "exchangeCounterparties": 0,
            "cashOutEvents": 0,
            "totalCashOutUSD": "$0",
            "summary": "No exchange activity detected on this chain.",
        },
        "mixer": {
            "detected": False,
            "findings": [],
            "mixerCounterparties": 0,
            "bridgeActivity": [],
            "launderingIndicators": [],
            "totalMixedETH": "N/A",
        },
        "holdings": {
            "erc20_count": (1 if usdc_balance > 0 else 0) + (1 if usdt_balance > 0 else 0),
            "forta_alerts": 0,
            "stablecoin_flows": {"usdc": usdc_balance, "usdt": usdt_balance},
        },
        "graph": {"nodes": graph_nodes, "edges": graph_edges[:100], "tokens": [], "osint": {}, "defi_interactions": []},
        "transactions": formatted_txs,
        "evidence_context": ai_prompt,
    }

    if depth == "deep":
        response_data["ai_analysis"] = await generate_dual_quick_ratings(ai_prompt, entity_type="wallet")

    scan_ts = time.time()
    report_meta = attach_report_metadata(
        response_data,
        prefix="AXON-W",
        address=canonical_addr,
        scan_timestamp=scan_ts,
        node_sources=[source_name, f"Pricing ({price_src})"],
        examiner_name=examiner_name,
        agency=agency,
        case_reference=case_reference,
    )

    if db is not None:
        try:
            triggered = [{"reason": s[0], "icon": s[1], "layer": s[2]} for s in signals]
            persist_scan_artifacts(
                db,
                address=canonical_addr,
                entity_type="wallet",
                chain="SOL",
                scan_depth=depth,
                risk_score=final_score,
                entity_class=entity_class,
                triggered_signals=triggered,
                response_data=response_data,
                report_metadata=report_meta,
                scan_timestamp=scan_ts,
                case_id=case_id,
            )
        except Exception as exc:
            logger.error("Error saving Solana scan to DB: %s", exc)
            db.rollback()

    return response_data
