"""
Axon Backend — TRON Scorer Module
Dedicated 5-Layer Behavioral Forensic Engine for TRON (TRX + TRC-20 USDT)
with hex-to-Base58Check address normalization.
"""
import asyncio
import logging
import math
import time
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from core.address_utils import normalize_address, tron_hex_to_base58, truncate_address
from core.config import get_trongrid_key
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

logger = logging.getLogger("axon.tron_scorer")

USDT_TRC20 = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"


def _tg_headers() -> Optional[Dict[str, str]]:
    key = get_trongrid_key()
    return {"TRON-PRO-API-KEY": key} if key else None


async def fetch_tron_balance(address: str) -> dict:
    result = {"trx": 0.0, "usdt": 0.0, "frozen_energy": False}
    data = await http_manager.get_json(
        f"https://api.trongrid.io/v1/accounts/{address}",
        provider="trongrid",
        headers=_tg_headers(),
        timeout=10.0,
        retries=1,
    )
    if isinstance(data, dict) and data.get("success") and data.get("data"):
        account_data = data["data"][0]
        result["trx"] = account_data.get("balance", 0) / 10**6
        for t in account_data.get("trc20", []):
            for k, v in t.items():
                if k == USDT_TRC20:
                    result["usdt"] = float(v) / 10**6
        frozen_energy = (account_data.get("account_resource") or {}).get("frozen_balance_for_energy", {}).get("frozen_balance", 0)
        if frozen_energy > 0:
            result["frozen_energy"] = True
    return result


async def fetch_tron_txs(address: str) -> list:
    data = await http_manager.get_json(
        f"https://api.trongrid.io/v1/accounts/{address}/transactions?limit=50",
        provider="trongrid",
        headers=_tg_headers(),
        timeout=15.0,
        retries=1,
    )
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    return []


async def fetch_tron_usdt_transfers(address: str) -> list:
    data = await http_manager.get_json(
        f"https://api.trongrid.io/v1/accounts/{address}/transactions/trc20?contract_address={USDT_TRC20}&limit=50",
        provider="trongrid",
        headers=_tg_headers(),
        timeout=15.0,
        retries=1,
    )
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    return []


async def scan_tron_wallet(
    address: str,
    db: Session,
    depth: str = "quick",
    case_id: Optional[int] = None,
    examiner_name: str = "AXON Automated Engine",
    agency: str = "",
    case_reference: str = "",
) -> dict:
    canonical_addr = normalize_address(address, "TRON")
    logger.info("Starting TRON scan for %s (depth=%s)", canonical_addr, depth)

    balances, txs, usdt_txs, (tron_price, price_src), osint_data, address_intel = await asyncio.gather(
        fetch_tron_balance(canonical_addr),
        fetch_tron_txs(canonical_addr),
        fetch_tron_usdt_transfers(canonical_addr),
        get_token_usd_price("TRX"),
        run_osint_scan(canonical_addr, "Tron"),
        resolve_chain_identity(canonical_addr, ai_fallback=False),
        return_exceptions=True,
    )

    if isinstance(balances, Exception):
        balances = {"trx": 0.0, "usdt": 0.0, "frozen_energy": False}
    if isinstance(txs, Exception):
        txs = []
    if isinstance(usdt_txs, Exception):
        usdt_txs = []
    if isinstance(tron_price, Exception):
        tron_price, price_src = 0.25, "fallback"
    if isinstance(osint_data, Exception) or not isinstance(osint_data, dict):
        osint_data = {"summary": {}, "details": {"ens": {}, "reddit": [], "github": [], "twitter": [], "general_web": []}}
    if isinstance(address_intel, Exception) or not isinstance(address_intel, dict):
        address_intel = {"address_type": "TRC-20 / Base58Check", "forensic_notes": ""}

    tron_balance = balances.get("trx", 0.0)
    usdt_balance = balances.get("usdt", 0.0)
    frozen_energy = balances.get("frozen_energy", False)

    total_tx_count = len(txs) + len(usdt_txs)

    graph_nodes = [{"id": canonical_addr, "label": truncate_address(canonical_addr, 8, 4), "type": "target", "risk": 0}]
    graph_edges = []
    existing_node_ids = {canonical_addr}
    unique_counterparties = set()

    signals: List[Tuple[str, str, str]] = []
    l1, l2, l3, l4 = 0.0, 0.0, 0.0, 0.0
    entity_class = "Normal Tron User" if total_tx_count > 0 else "Tron Address — No On-Chain Activity"
    class_modifier = 1.0

    timestamps: List[int] = []
    formatted_txs: List[dict] = []
    usdt_round_count = 0
    total_recv_trx = 0.0
    total_sent_trx = 0.0

    for tx in txs:
        ts_ms = int(tx.get("block_timestamp") or 0)
        ts = int(ts_ms / 1000) if ts_ms > 10**11 else ts_ms
        if ts > 0:
            timestamps.append(ts)

        tx_hash = tx.get("txID", "")
        contracts = (tx.get("raw_data") or {}).get("contract", [])
        tx_from = canonical_addr
        tx_to = "Smart Contract"
        tx_trx = 0.0

        if contracts:
            val_data = (contracts[0].get("parameter") or {}).get("value", {})
            raw_from = val_data.get("owner_address", "")
            raw_to = val_data.get("to_address") or val_data.get("contract_address") or ""
            tx_from = tron_hex_to_base58(raw_from) if raw_from else canonical_addr
            tx_to = tron_hex_to_base58(raw_to) if raw_to else "Smart Contract"
            tx_trx = float(val_data.get("amount") or 0) / 10**6

            if tx_from == canonical_addr:
                total_sent_trx += tx_trx
            elif tx_to == canonical_addr:
                total_recv_trx += tx_trx

            cp = tx_to if tx_from == canonical_addr else tx_from
            if cp and cp != canonical_addr and cp != "Smart Contract":
                unique_counterparties.add(cp)
                if len(graph_edges) < 50:
                    graph_edges.append({"source": tx_from, "target": tx_to, "value": round(tx_trx, 4), "hash": tx_hash})
                if cp not in existing_node_ids and len(graph_nodes) < 50:
                    graph_nodes.append({"id": cp, "label": truncate_address(cp, 6, 4), "type": "Unknown Wallet", "risk": 10})
                    existing_node_ids.add(cp)

        formatted_txs.append({
            "hash": tx_hash,
            "blockNumber": str(tx.get("blockNumber", "Pending")),
            "timeStamp": str(ts),
            "from": tx_from,
            "to": tx_to,
            "nativeAmount": f"{tx_trx:.6f}",
            "nativeSymbol": "TRX",
            "value": str(int(tx_trx * 10**6)),
            "gasUsed": str(tx.get("net_fee", 0)),
            "gasPrice": "1",
            "input": "0x",
        })

    for tx in usdt_txs:
        ts_ms = int(tx.get("block_timestamp") or 0)
        ts = int(ts_ms / 1000) if ts_ms > 10**11 else ts_ms
        if ts > 0:
            timestamps.append(ts)

        tx_hash = tx.get("transaction_id", "")
        tx_from = tron_hex_to_base58(tx.get("from", ""))
        tx_to = tron_hex_to_base58(tx.get("to", ""))
        val_usdt = float(tx.get("value") or 0) / 10**6

        cp = tx_to if tx_from == canonical_addr else tx_from
        if cp and cp != canonical_addr:
            unique_counterparties.add(cp)
            if len(graph_edges) < 100:
                graph_edges.append({"source": tx_from or canonical_addr, "target": tx_to or canonical_addr, "value": round(val_usdt, 2), "hash": tx_hash})
            if cp not in existing_node_ids and len(graph_nodes) < 50:
                graph_nodes.append({"id": cp, "label": truncate_address(cp, 6, 4), "type": "Unknown Wallet", "risk": 10})
                existing_node_ids.add(cp)

        for r_amt in (100, 500, 1000, 5000, 10000, 50000):
            if abs(val_usdt - r_amt) < r_amt * 0.005:
                usdt_round_count += 1
                break

        formatted_txs.append({
            "hash": tx_hash,
            "blockNumber": "TRC-20",
            "timeStamp": str(ts),
            "from": tx_from or canonical_addr,
            "to": tx_to or USDT_TRC20,
            "nativeAmount": f"{val_usdt:,.2f}",
            "nativeSymbol": "USDT (TRC-20)",
            "value": "0",
            "isToken": True,
            "tokenSymbol": "USDT",
            "gasUsed": "0",
            "gasPrice": "0",
            "input": "0xa9059cbb",
        })

    formatted_txs.sort(key=lambda x: int(x.get("timeStamp") or 0), reverse=True)
    timestamps.sort()
    duration = (timestamps[-1] - timestamps[0]) if len(timestamps) > 1 else 0

    if total_tx_count > 0:
        usdt_ratio = usdt_round_count / max(len(usdt_txs), 1)
        l1 += min(9.0, usdt_ratio * 5.0)
        if usdt_ratio > 0.2 and usdt_txs:
            signals.append(("High ratio of round-number USDT transfers", "💲", "L1"))

        if frozen_energy:
            l1 += 4.0
            signals.append(("Resource Sophistication: TRX frozen for Energy to subsidize transfers", "🔋", "L1"))
            entity_class = "Sophisticated TRX/USDT Operator"

        if len(timestamps) > 1:
            gaps = [timestamps[i + 1] - timestamps[i] for i in range(len(timestamps) - 1)]
            if max(gaps) / 86400 > 180:
                l1 += 5.0
                signals.append(("Dormancy-then-spike (180+ days inactive)", "💤", "L1"))

    l1 = min(l1 * (100.0 / 28.0), 100.0)
    l2 = min(math.log10(len(unique_counterparties) + 1) * 3.5 * (100.0 / 24.0), 100.0)

    if duration < 43200 and total_tx_count > 20:
        l3 = 100.0
        signals.append(("Velocity Spike: Rapid combined TXs within 12 hours", "⚡", "L3"))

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
    raw_score = (l1_i * 0.28) + (l2_i * 0.24) + (l3_i * 0.23) + (l4_i * 0.15) + (l5_i * 0.1)
    final_score = max(int(raw_score * class_modifier * dormancy_modifier), persistence_floor)
    final_score = min(max(final_score, 0), 100)

    factors = [
        {"reason": s[0], "icon": s[1], "layer": s[2], "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}
        for s in signals
    ]
    final_score, entity_class, factors = apply_demo_override_if_enabled(canonical_addr, final_score, entity_class, factors)
    if not factors:
        factors = [{"reason": "Standard Tron behavior", "icon": "✅", "layer": "L1", "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}]

    label = risk_label(final_score)

    ai_prompt = (
        f"Analyze TRX wallet {canonical_addr}. Tx count: {total_tx_count}. "
        f"Frozen energy: {frozen_energy}. Score: {final_score}/100 ({label}). "
        f"Entity Class: {entity_class}. Counterparties: {len(unique_counterparties)}."
    )
    ai_data = await analyze_entity(ai_prompt, depth=depth, entity_type="wallet")
    ai_verdict = ai_data.get("verdict") or f"{label} RISK — deterministic TRON evaluation."

    total_usd_value = (tron_balance * tron_price) + usdt_balance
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
        "shortName": "TRON Wallet",
        "tag": label,
        "identity": {
            "address": canonical_addr,
            "explorerLink": f"https://tronscan.org/#/address/{canonical_addr}",
            "ethBalance": f"{tron_balance:.4f} TRX",
            "nativeBalance": f"{tron_balance:.4f}",
            "nativeSymbol": "TRX",
            "nativeUsdValue": round(tron_balance * tron_price, 2),
            "ens": None,
            "label": "Tron Address",
            "tag": label,
            "firstSeen": first_date,
            "lastSeen": last_date,
            "first_tx_date": first_date,
            "last_tx_date": last_date,
            "totalReceived": f"{total_recv_trx:.4f} TRX" if total_recv_trx > 0 else "Unavailable",
            "totalSent": f"{total_sent_trx:.4f} TRX" if total_sent_trx > 0 else "Unavailable",
            "nativeTotalReceived": f"{total_recv_trx:.4f}",
            "nativeTotalSent": f"{total_sent_trx:.4f}",
            "txCount": total_tx_count,
            "walletAgeDays": wallet_age_days,
            "walletType": address_intel.get("address_type", "TRC-20 / Base58Check"),
            "wallet_type": address_intel.get("address_type", "TRC-20 / Base58Check"),
            "uniqueCounterparties": len(unique_counterparties),
            "totalVolumeUSD": f"~${total_usd_value:,.2f}",
            "ethPrice": tron_price,
            "priceSource": price_src,
            "entityClass": entity_class,
            "classModifier": class_modifier,
            "address_intelligence": address_intel,
        },
        "risk": {
            "score": final_score,
            "baseScore": int(raw_score),
            "label": label,
            "mlClassification": "TRON Heuristic",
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
            "erc20_count": len(usdt_txs),
            "forta_alerts": 0,
            "stablecoin_flows": {"usdt": usdt_balance},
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
        node_sources=["TronGrid v1", f"Pricing ({price_src})"],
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
                chain="TRON",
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
            logger.error("Error saving TRON scan to DB: %s", exc)
            db.rollback()

    return response_data
