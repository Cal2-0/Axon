"""
AXON Formalized Behavioral Detectors & Tornado Window Matcher (`plan.md` §5.6-5.7, Appendix A).

Every detector enforces explicit parameter thresholds, outputs precision/FP caveats,
and never fabricates deterministic attribution on probabilistic mixer activity.
"""
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set

from providers.base import NormalizedTransfer


def analyze_behavioral_patterns(
    target_address: str,
    transfers: List[NormalizedTransfer],
    known_exchanges: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Run all deterministic behavioral pattern detectors over chronological NormalizedTransfer rows."""
    target = target_address.strip().lower()
    ordered = sorted(transfers, key=lambda t: (t.ts, t.block, t.log_index))
    alerts: List[Dict[str, Any]] = []
    exchanges = {e.lower() for e in (known_exchanges or set())}

    outgoing = [t for t in ordered if t.from_addr.lower() == target and t.amount > 0]
    incoming = [t for t in ordered if t.to_addr.lower() == target and t.amount > 0]

    # 1. Peel Chain detector (Appendix A: small peel <= 15%, sequential short gaps)
    if len(outgoing) >= 5:
        peel_candidates = 0
        for prev, curr in zip(outgoing, outgoing[1:]):
            gap = curr.ts - prev.ts
            if 0 <= gap <= 72 * 3600 and curr.amount < prev.amount * 0.9:
                peel_candidates += 1
        if peel_candidates >= 4:
            alerts.append(
                {
                    "detector": "peel_chain",
                    "title": "Peel Chain Dispersion Pattern",
                    "severity": "HIGH" if peel_candidates >= 7 else "MEDIUM",
                    "confidence": 0.78 if peel_candidates >= 7 else 0.62,
                    "basis": "heuristic",
                    "metrics": {"sequential_diminishing_hops": peel_candidates, "max_gap_hours": 72},
                    "fp_note": "Exchange batch payouts or payroll sweeps may mimic descending tranches.",
                }
            )

    # 2. Layering / Ping-Pong cycles (A -> B and B -> A on same counterparty)
    sent_to = {t.to_addr.lower() for t in outgoing}
    recv_from = {t.from_addr.lower() for t in incoming}
    bidirectional = (sent_to & recv_from) - {target}
    if len(bidirectional) >= 1 and any(
        sum(1 for t in ordered if {t.from_addr.lower(), t.to_addr.lower()} == {target, cp}) >= 3
        for cp in bidirectional
    ):
        alerts.append(
            {
                "detector": "layering_pingpong",
                "title": "Round-Trip Layering / Ping-Pong Activity",
                "severity": "MEDIUM",
                "confidence": 0.71,
                "basis": "heuristic",
                "metrics": {"bidirectional_counterparties": sorted(list(bidirectional))[:5]},
                "fp_note": "AMM arbitrage or market-making rebalancing can create bidirectional transfers.",
            }
        )

    # 3. Rapid Cash-Out (< 30 minutes from inflow to known exchange outflow)
    if incoming and outgoing and exchanges:
        first_in_ts = incoming[0].ts
        ex_outs = [t for t in outgoing if t.to_addr.lower() in exchanges and 0 <= (t.ts - first_in_ts) <= 1800]
        if ex_outs:
            alerts.append(
                {
                    "detector": "rapid_cashout",
                    "title": "Rapid Exchange Cash-Out (< 30 min)",
                    "severity": "HIGH",
                    "confidence": 0.88,
                    "basis": "deterministic",
                    "metrics": {
                        "count": len(ex_outs),
                        "exchange_targets": sorted({t.to_addr.lower() for t in ex_outs})[:5],
                        "min_delay_sec": min(t.ts - first_in_ts for t in ex_outs),
                    },
                    "fp_note": "Arbitrage bots deposit rapidly across exchanges cleanly.",
                }
            )

    # 4. Dormancy -> Sudden Outflow Spike (>= 30 days quiet followed by >= 3 exits in 24h)
    if len(ordered) >= 4:
        max_gap = max((b.ts - a.ts for a, b in zip(ordered, ordered[1:])), default=0)
        if max_gap >= 30 * 86400:
            latest_window = [t for t in outgoing if t.ts >= ordered[-1].ts - 86400]
            if len(latest_window) >= 3:
                alerts.append(
                    {
                        "detector": "dormancy_spike",
                        "title": "Dormancy Wakeup & Burst Outflow",
                        "severity": "MEDIUM",
                        "confidence": 0.75,
                        "basis": "heuristic",
                        "metrics": {"dormancy_days": round(max_gap / 86400, 1), "burst_outflows_24h": len(latest_window)},
                        "fp_note": "Cold-storage treasury rotation after inactivity triggers dormancy spikes.",
                    }
                )

    # 5. Address Poisoning / Dusting (tiny amount or 0-value spoofing)
    dust_hits = [
        t for t in transfers
        if t.to_addr.lower() == target
        and t.amount <= 1e-5
        and t.from_addr.lower() != target
        and t.from_addr.lower()[:4] == target[:4]
        and t.from_addr.lower()[-4:] == target[-4:]
    ]
    if dust_hits:
        alerts.append(
            {
                "detector": "address_poisoning",
                "title": "Look-Alike Address Poisoning Spoof",
                "severity": "HIGH",
                "confidence": 0.94,
                "basis": "deterministic",
                "metrics": {"spoof_senders": list({d.from_addr.lower() for d in dust_hits})[:5]},
                "fp_note": "Verify sender match visually before interacting.",
            }
        )

    # 6. Fan-out -> Fan-in structuring (smurfing)
    unique_in_senders = {t.from_addr.lower() for t in incoming}
    if len(unique_in_senders) >= 8 and len(outgoing) <= 3:
        alerts.append(
            {
                "detector": "smurfing_fan_in",
                "title": "Structured Collection / Smurfing Consolidation",
                "severity": "MEDIUM",
                "confidence": 0.69,
                "basis": "heuristic",
                "metrics": {"distinct_senders": len(unique_in_senders), "outbound_consolidations": len(outgoing)},
                "fp_note": "Merchant checkout or NFT mint sweeps naturally show many-to-few flows.",
            }
        )

    # 7. Common Gas Funder link (first small native ETH inflow from non-target address)
    native_ins = [t for t in incoming if t.kind == "native" and 0 < t.amount <= 0.05]
    if native_ins:
        first_gas = native_ins[0]
        alerts.append(
            {
                "detector": "common_gas_funder",
                "title": "Initial Gas Funding Source Identified",
                "severity": "INFO",
                "confidence": 0.80,
                "basis": "deterministic",
                "metrics": {"gas_funder": first_gas.from_addr.lower(), "amount": first_gas.amount, "tx_hash": first_gas.tx_hash},
                "fp_note": "Exchange withdrawal gas top-ups or faucets may fund unrelated wallets.",
            }
        )

    return alerts


def analyze_tornado_pool_window(
    deposit_ts: int,
    denomination_eth: float,
    candidate_withdrawals: List[Dict[str, Any]],
    *,
    window_seconds: int = 86400 * 7,
) -> Dict[str, Any]:
    """
    Probabilistic Tornado Cash / shielded-pool deposit-withdrawal ranking (`plan.md` §5.6).
    Always returns anonymity_set_size and dated OFAC context; never claims deterministic link.
    """
    matches = []
    for w in candidate_withdrawals:
        w_ts = int(w.get("ts") or 0)
        w_amt = float(w.get("amount") or 0.0)
        if w_ts < deposit_ts or (w_ts - deposit_ts) > window_seconds:
            continue
        if abs(w_amt - denomination_eth) / max(denomination_eth, 1e-9) > 0.05:
            continue
        dt_hours = max(0.1, (w_ts - deposit_ts) / 3600.0)
        # Heuristic temporal decay rank (shorter dwell inside small anonymity set scores higher, capped <0.75)
        score = round(min(0.75, 1.0 / (1.0 + dt_hours / 12.0)), 3)
        matches.append({**w, "time_delta_hours": round(dt_hours, 2), "probabilistic_score": score})

    matches.sort(key=lambda x: x["probabilistic_score"], reverse=True)
    return {
        "denomination_eth": denomination_eth,
        "anonymity_set_size": len(matches),
        "basis": "probabilistic",
        "legal_note": "Sanctions enforcement surrounding immutable Tornado Cash pools is date- and jurisdiction-sensitive; review counsel guidance.",
        "candidate_withdrawals": matches[:20],
    }
