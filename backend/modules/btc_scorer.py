"""
Axon Backend — Bitcoin (UTXO) Scorer Module
Dedicated 5-Layer Behavioral Forensic Engine for Bitcoin with Blockstream + Blockchain.info redundancy.
"""
import asyncio
import logging
import math
import time
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from core.address_utils import normalize_address, truncate_address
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

logger = logging.getLogger("axon.btc_scorer")


async def fetch_btc_data(address: str) -> Tuple[dict, str]:
    """
    Fetch UTXO summary and transaction history.
    Primary: Blockstream / Mempool.space (normalized to rawaddr-compatible dict).
    Fallback: Blockchain.info rawaddr.
    """
    for base_name, base_url in (
        ("Blockstream", "https://blockstream.info/api"),
        ("Mempool.space", "https://mempool.space/api"),
    ):
        addr_info = await http_manager.get_json(f"{base_url}/address/{address}", provider="blockstream", timeout=10.0, retries=1)
        if isinstance(addr_info, dict) and "chain_stats" in addr_info:
            stats = addr_info["chain_stats"]
            funded = int(stats.get("funded_txo_sum", 0))
            spent = int(stats.get("spent_txo_sum", 0))
            n_tx = int(stats.get("tx_count", 0))
            raw_txs = await http_manager.get_json(f"{base_url}/address/{address}/txs", provider="blockstream", timeout=12.0, retries=1)
            normalized_txs = []
            if isinstance(raw_txs, list):
                for tx in raw_txs:
                    normalized_txs.append({
                        "hash": tx.get("txid", ""),
                        "time": (tx.get("status") or {}).get("block_time") or 0,
                        "block_height": (tx.get("status") or {}).get("block_height") or "Pending",
                        "fee": tx.get("fee", 0),
                        "inputs": [
                            {
                                "prev_out": {
                                    "addr": (vin.get("prevout") or {}).get("scriptpubkey_address"),
                                    "value": (vin.get("prevout") or {}).get("value", 0),
                                }
                            }
                            for vin in tx.get("vin", [])
                        ],
                        "out": [
                            {
                                "addr": vout.get("scriptpubkey_address"),
                                "value": vout.get("value", 0),
                            }
                            for vout in tx.get("vout", [])
                        ],
                    })
            return {
                "final_balance": max(0, funded - spent),
                "n_tx": n_tx,
                "txs": normalized_txs,
            }, base_name

    # Fallback: Blockchain.info
    bc_data = await http_manager.get_json(
        f"https://blockchain.info/rawaddr/{address}?limit=50",
        provider="blockchain_info",
        timeout=12.0,
        retries=1,
    )
    if isinstance(bc_data, dict) and ("txs" in bc_data or "final_balance" in bc_data):
        return bc_data, "Blockchain.info"

    return {"final_balance": 0, "n_tx": 0, "txs": []}, "Unavailable"


class UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def find(self, i: str) -> str:
        if self.parent.setdefault(i, i) == i:
            return i
        self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i: str, j: str) -> None:
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.parent[ri] = rj


def detect_coinjoin(tx: dict) -> bool:
    inputs = tx.get("inputs", [])
    outputs = tx.get("out", [])
    if len(inputs) < 5 or not outputs:
        return False
    val_counts: Dict[int, int] = {}
    for o in outputs:
        v = o.get("value", 0)
        if v > 0:
            val_counts[v] = val_counts.get(v, 0) + 1
    if not val_counts:
        return False
    return (max(val_counts.values()) / max(len(outputs), 1)) >= 0.6


async def scan_btc_wallet(
    address: str,
    db: Session,
    depth: str = "quick",
    case_id: Optional[int] = None,
    examiner_name: str = "AXON Automated Engine",
    agency: str = "",
    case_reference: str = "",
) -> dict:
    canonical_addr = normalize_address(address, "BTC")
    logger.info("Starting Bitcoin scan for %s (depth=%s)", canonical_addr, depth)

    (btc_data, source_name), (btc_price, price_src), osint_data, address_intel = await asyncio.gather(
        fetch_btc_data(canonical_addr),
        get_token_usd_price("BTC"),
        run_osint_scan(canonical_addr, "Bitcoin"),
        resolve_chain_identity(canonical_addr, ai_fallback=False),
        return_exceptions=True,
    )

    if isinstance(btc_data, Exception):
        btc_data, source_name = {"final_balance": 0, "n_tx": 0, "txs": []}, "Unavailable"
    if isinstance(btc_price, Exception):
        btc_price, price_src = 80000.0, "fallback"
    if isinstance(osint_data, Exception) or not isinstance(osint_data, dict):
        osint_data = {"summary": {}, "details": {"ens": {}, "reddit": [], "github": [], "twitter": [], "general_web": []}}
    if isinstance(address_intel, Exception) or not isinstance(address_intel, dict):
        address_intel = {"address_type": "Bitcoin UTXO", "forensic_notes": ""}

    txs = btc_data.get("txs", [])
    reported_n_tx = btc_data.get("n_tx")
    total_txs = int(reported_n_tx) if isinstance(reported_n_tx, int) and reported_n_tx >= len(txs) else len(txs)
    denom_txs = max(len(txs), 1)

    # 1. Entity Resolution (Common Input Ownership skipping CoinJoins)
    uf = UnionFind()
    coinjoin_txs = set()
    for tx in txs:
        if detect_coinjoin(tx):
            coinjoin_txs.add(tx.get("hash"))
            continue
        input_addrs = [i.get("prev_out", {}).get("addr") for i in tx.get("inputs", []) if (i.get("prev_out") or {}).get("addr")]
        if len(input_addrs) > 1:
            first = input_addrs[0]
            for other in input_addrs[1:]:
                uf.union(first, other)

    target_cluster_id = uf.find(canonical_addr)
    entity_addresses = {canonical_addr}
    for tx in txs:
        for i in tx.get("inputs", []):
            a = (i.get("prev_out") or {}).get("addr")
            if a and uf.find(a) == target_cluster_id:
                entity_addresses.add(a)
        for o in tx.get("out", []):
            a = o.get("addr")
            if a and uf.find(a) == target_cluster_id:
                entity_addresses.add(a)

    # 2. Feature Extraction
    timestamps: List[int] = []
    formatted_txs: List[dict] = []
    graph_nodes = [{"id": canonical_addr, "label": truncate_address(canonical_addr, 8, 4), "type": "target", "risk": 0}]
    graph_edges = []
    existing_node_ids = {canonical_addr}

    entity_recv_sat = 0
    entity_sent_sat = 0
    unique_counterparties = set()
    fragmentation_count = 0
    consolidation_count = 0
    addresses_used = set()
    addresses_reused = set()
    peel_chains_detected = 0
    round_tx_count = 0

    for tx in txs:
        tx_hash = tx.get("hash", "")
        ts = int(tx.get("time") or 0)
        if ts > 0:
            timestamps.append(ts)

        inputs = tx.get("inputs", [])
        outputs = tx.get("out", [])
        in_addrs = [(i.get("prev_out") or {}).get("addr") for i in inputs if (i.get("prev_out") or {}).get("addr")]
        out_addrs = [o.get("addr") for o in outputs if o.get("addr")]

        is_entity_sender = any(a in entity_addresses for a in in_addrs)

        if is_entity_sender and len(outputs) > 10:
            fragmentation_count += 1
        if is_entity_sender and len(inputs) > 10:
            consolidation_count += 1

        for a in in_addrs + out_addrs:
            if a in entity_addresses:
                if a in addresses_used:
                    addresses_reused.add(a)
                else:
                    addresses_used.add(a)

        in_val = sum((i.get("prev_out") or {}).get("value", 0) for i in inputs if (i.get("prev_out") or {}).get("addr") in entity_addresses)
        out_val = sum(o.get("value", 0) for o in outputs if o.get("addr") in entity_addresses)
        entity_recv_sat += out_val
        entity_sent_sat += in_val

        # Net value moved by entity in this transaction (excluding change back to entity)
        external_out_val = sum(o.get("value", 0) for o in outputs if o.get("addr") not in entity_addresses)
        tx_btc = (external_out_val if is_entity_sender else out_val) / 10**8
        if tx_btc <= 0:
            tx_btc = sum(o.get("value", 0) for o in outputs) / 10**8

        for r_amt in (0.1, 0.25, 0.5, 1.0, 5.0, 10.0):
            if abs(tx_btc - r_amt) < r_amt * 0.005:
                round_tx_count += 1
                break

        if is_entity_sender and len(outputs) == 2:
            v1, v2 = outputs[0].get("value", 0), outputs[1].get("value", 0)
            if v1 > 0 and v2 > 0 and (max(v1, v2) / min(v1, v2)) > 5:
                o1_addr, o2_addr = outputs[0].get("addr"), outputs[1].get("addr")
                if (v1 < v2 and o1_addr in entity_addresses) or (v2 < v1 and o2_addr in entity_addresses):
                    peel_chains_detected += 1

        ext_in_cps = [a for a in in_addrs if a not in entity_addresses]
        ext_out_cps = [a for a in out_addrs if a not in entity_addresses]
        for cp in ext_in_cps + ext_out_cps:
            unique_counterparties.add(cp)

        for i in inputs:
            addr = (i.get("prev_out") or {}).get("addr")
            if addr and addr not in entity_addresses:
                if len(graph_edges) < 100:
                    graph_edges.append({"source": addr, "target": canonical_addr, "value": (i.get("prev_out") or {}).get("value", 0) / 10**8, "hash": tx_hash})
                if addr not in existing_node_ids and len(graph_nodes) < 50:
                    graph_nodes.append({"id": addr, "label": truncate_address(addr, 6, 4), "type": "Unknown Wallet", "risk": 10})
                    existing_node_ids.add(addr)

        for o in outputs:
            addr = o.get("addr")
            if addr and addr not in entity_addresses:
                if len(graph_edges) < 100:
                    graph_edges.append({"source": canonical_addr, "target": addr, "value": o.get("value", 0) / 10**8, "hash": tx_hash})
                if addr not in existing_node_ids and len(graph_nodes) < 50:
                    graph_nodes.append({"id": addr, "label": truncate_address(addr, 6, 4), "type": "Unknown Wallet", "risk": 10})
                    existing_node_ids.add(addr)

        formatted_txs.append({
            "hash": tx_hash,
            "blockNumber": str(tx.get("block_height", "Pending")),
            "timeStamp": str(ts),
            "from": canonical_addr if is_entity_sender else (ext_in_cps[0] if ext_in_cps else "Coinbase/External"),
            "to": (ext_out_cps[0] if ext_out_cps else canonical_addr) if is_entity_sender else canonical_addr,
            "nativeAmount": f"{tx_btc:.6f}",
            "nativeSymbol": "BTC",
            "value": str(int(tx_btc * 10**8)),
            "gasUsed": str(tx.get("fee", 0)),
            "gasPrice": "1",
            "input": "0x",
        })

    timestamps.sort()
    duration = (timestamps[-1] - timestamps[0]) if len(timestamps) > 1 else 0

    # 3. 5-Layer Scoring
    signals: List[Tuple[str, str, str]] = []
    l1, l2, l3, l4 = 0.0, 0.0, 0.0, 0.0
    entity_class = "Normal UTXO Wallet" if total_txs > 0 else "BTC Address — No On-Chain Activity"
    class_modifier = 1.0

    if total_txs > 0:
        frag_ratio = fragmentation_count / denom_txs
        cons_ratio = consolidation_count / denom_txs
        l1 += min(8.0, (frag_ratio + cons_ratio) * 8.0)
        if frag_ratio > 0.1:
            signals.append(("High UTXO fragmentation/consolidation ratio", "🧩", "L1"))

        if coinjoin_txs:
            l1 += 9.0
            signals.append((f"MIXER: Participated in {len(coinjoin_txs)} CoinJoins", "🌀", "L1"))
            entity_class = "CoinJoin / Mixer Participant"
            class_modifier = 1.2

        reuse_rate = len(addresses_reused) / max(len(addresses_used), 1)
        l1 += max(0.0, (0.15 - reuse_rate) / 0.15) * 6.0
        if reuse_rate < 0.05 and len(txs) > 10:
            signals.append(("Strict zero-reuse discipline (privacy behavior)", "🕵️", "L1"))

        if len(timestamps) > 1:
            gaps = [timestamps[i + 1] - timestamps[i] for i in range(len(timestamps) - 1)]
            if max(gaps) / 86400 > 180:
                l1 += 7.0
                signals.append(("Dormancy-then-spike (180+ days inactive)", "💤", "L1"))

        round_ratio = round_tx_count / denom_txs
        l1 += min(5.0, round_ratio * 10.0)
        if round_ratio > 0.2:
            signals.append(("High ratio of clean round-BTC transfers", "🔢", "L1"))

    l1 = min(l1 * (100.0 / 35.0), 100.0)

    l2 += min(8.0, math.log10(len(unique_counterparties) + 1) * 3.5)
    if peel_chains_detected >= 2:
        l2 += min(8.0, peel_chains_detected * 2.0)
        signals.append((f"Peel Chain Topology: {peel_chains_detected} asymmetric change events", "🕸️", "L2"))
        if entity_class == "Normal UTXO Wallet":
            entity_class = "Distribution / Peel Chain"
    if coinjoin_txs:
        l2 += 5.0
    l2 = min(l2 * (100.0 / 30.0), 100.0)

    if duration < 86400 and len(txs) > 10:
        l3 += 20.0
        signals.append(("Burst Consolidation: High tx count within 24h", "⚡", "L3"))
    l3 = min(l3 * (100.0 / 20.0), 100.0)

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

    persistence_floor, dormancy_modifier = _compute_dormancy_persistence(timestamps, l1_i, l2_i, l3_i, l4_i, date_counts, len(coinjoin_txs))
    raw_score = (l1_i * 0.3) + (l2_i * 0.25) + (l3_i * 0.2) + (l4_i * 0.15) + (l5_i * 0.1)
    final_score = max(int(raw_score * class_modifier * dormancy_modifier), persistence_floor)
    final_score = min(max(final_score, 0), 100)

    factors = [
        {"reason": s[0], "icon": s[1], "layer": s[2], "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}
        for s in signals
    ]
    final_score, entity_class, factors = apply_demo_override_if_enabled(canonical_addr, final_score, entity_class, factors)
    if not factors:
        factors = [{"reason": "Standard UTXO behavior", "icon": "✅", "layer": "L1", "penalty": 0, "confidence": "High", "source": "On-Chain Heuristic"}]

    label = risk_label(final_score)

    ai_prompt = (
        f"Analyze BTC entity {canonical_addr} (Cluster of {len(entity_addresses)} addresses). "
        f"Tx count: {total_txs}. Coinjoins: {len(coinjoin_txs)}. Peel chains: {peel_chains_detected}. "
        f"Score: {final_score}/100 ({label}). Entity Class: {entity_class}."
    )
    ai_data = await analyze_entity(ai_prompt, depth=depth, entity_type="wallet")
    ai_verdict = ai_data.get("verdict") or f"{label} RISK — deterministic UTXO forensic evaluation."

    btc_balance = btc_data.get("final_balance", 0) / 10**8
    total_volume_btc = (entity_recv_sat + entity_sent_sat) / 10**8
    first_date = time.strftime("%Y-%m-%d", time.gmtime(timestamps[0])) if timestamps else "Unavailable"
    last_date = time.strftime("%Y-%m-%d", time.gmtime(timestamps[-1])) if timestamps else "Unavailable"
    wallet_age_days = f"{max(0, int((timestamps[-1] - timestamps[0]) / 86400))} days" if len(timestamps) > 1 else ("0 days" if timestamps else "Unavailable")

    if isinstance(osint_data.get("summary"), dict):
        osint_summary_str = (
            f"ENS: {osint_data['summary'].get('ens_name') or 'None'} | "
            f"Reddit: {osint_data['summary'].get('reddit_mentions', 0)} | "
            f"GitHub: {osint_data['summary'].get('github_mentions', 0)} | "
            f"Web: {osint_data['summary'].get('web_mentions', 0)}"
        )
    else:
        osint_summary_str = str(osint_data.get("summary") or f"AI Assessment: {ai_verdict}")

    osint_details = osint_data.get("details") or {}
    response_data = {
        "shortName": "BTC Entity",
        "tag": label,
        "identity": {
            "address": canonical_addr,
            "explorerLink": f"https://mempool.space/address/{canonical_addr}",
            "ens": f"Cluster of {len(entity_addresses)} addresses",
            "label": "Bitcoin Entity",
            "tag": label,
            "firstSeen": first_date,
            "lastSeen": last_date,
            "first_tx_date": first_date,
            "last_tx_date": last_date,
            "ethBalance": f"{btc_balance:.4f} BTC",
            "nativeBalance": f"{btc_balance:.4f}",
            "nativeSymbol": "BTC",
            "nativeUsdValue": round(btc_balance * btc_price, 2),
            "totalReceived": f"{entity_recv_sat / 10**8:.4f} BTC",
            "totalSent": f"{entity_sent_sat / 10**8:.4f} BTC",
            "nativeTotalReceived": f"{entity_recv_sat / 10**8:.4f}",
            "nativeTotalSent": f"{entity_sent_sat / 10**8:.4f}",
            "txCount": total_txs,
            "walletAgeDays": wallet_age_days,
            "walletType": address_intel.get("address_type", "Bitcoin UTXO"),
            "wallet_type": address_intel.get("address_type", "Bitcoin UTXO"),
            "uniqueCounterparties": len(unique_counterparties),
            "totalVolumeUSD": f"~${total_volume_btc * btc_price:,.2f}",
            "ethPrice": btc_price,
            "priceSource": price_src,
            "entityClass": entity_class,
            "classModifier": class_modifier,
            "address_intelligence": address_intel,
        },
        "risk": {
            "score": final_score,
            "baseScore": int(raw_score),
            "label": label,
            "mlClassification": "UTXO Heuristic",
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
            "summary": "No exchange activity detected in sampled UTXOs.",
        },
        "mixer": {
            "detected": len(coinjoin_txs) > 0,
            "findings": [{"mixer": "CoinJoin Pattern", "txCount": len(coinjoin_txs)}] if coinjoin_txs else [],
            "mixerCounterparties": len(coinjoin_txs),
            "bridgeActivity": [],
            "launderingIndicators": [f"{len(coinjoin_txs)} CoinJoin-like multi-input transactions detected"] if coinjoin_txs else [],
            "totalMixedETH": "N/A",
        },
        "holdings": {"erc20_count": 0, "forta_alerts": 0, "stablecoin_flows": {}},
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
                chain="BTC",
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
            logger.error("Error saving BTC scan to DB: %s", exc)
            db.rollback()

    return response_data
