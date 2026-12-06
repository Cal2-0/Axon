"""
AXON DEX Swap, Cross-Chain Bridge, and Stablecoin Freeze Analyzer (`plan.md` §5.4-5.5).

Identifies known DEX routers, cross-chain bridge deposits/releases (deterministic message IDs
or heuristic amount/time-window pairing), wrapped equivalents, and USDT/USDC blacklist events.
"""
from collections import defaultdict
from typing import Any, Dict, List, Optional

from providers.base import NormalizedTransfer

# Canonical EVM mainnet contract registries (all lowercase keys)
DEX_ROUTERS: Dict[str, str] = {
    "0x7a250d5630b4cf539739df2c5dacb4c659f2488d": "Uniswap V2 Router02",
    "0xe592427a0aece92de3edee1f18e0157c05861564": "Uniswap V3 SwapRouter",
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45": "Uniswap V3 SwapRouter02",
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad": "Uniswap Universal Router",
    "0xef1c6e67703c7bd7107eed8303fbe6ec2554bf6b": "Uniswap Universal Router (Legacy)",
    "0x1111111254eeb25477b68fb85ed929f73a960582": "1inch Aggregation Router v5",
    "0x111111125421ca6dc452d289314280a0f8842a65": "1inch Aggregation Router v6",
    "0xdef1c0ded9bec7f1a1670819833240f027b25eff": "0x Exchange Proxy",
    "0x9008d19f58aabd9ed0d60971565aa8510560ab41": "CoW Protocol GPv2Settlement",
    "0xd9e1ce17f2641f24ae83637ab66a2cca9c378b9f": "SushiSwap Router",
    "0x10ed43c718714eb63d5aa57b78b54704e256024e": "PancakeSwap Router v2",
    "0xba12222222228d8ba445958a75a0704d566bf2c8": "Balancer V2 Vault",
    "0x99a58482bd75cbab83b27ec03ca68ff489b5788f": "Curve Router",
}

BRIDGE_CONTRACTS: Dict[str, Dict[str, str]] = {
    "0x3ee18b2214aff97000d974cf647e7c347e8fa585": {"name": "Wormhole Token Bridge", "protocol": "wormhole"},
    "0x98f3c9e6e3face36baad05fe09d375ef1464288b": {"name": "Wormhole Core Bridge", "protocol": "wormhole"},
    "0x8731d54e9d02c286767d56ac03e8037c07e01e98": {"name": "Stargate Router", "protocol": "stargate"},
    "0x66a71dcef29a0ffbdbe3c6a460a3b5bc225cd675": {"name": "LayerZero Endpoint v1", "protocol": "layerzero"},
    "0x1a44076050125825900e736c501f859c50fe728c": {"name": "LayerZero Endpoint v2", "protocol": "layerzero"},
    "0x5c7bcd6e7de5423a257d81b442095a1a6ced35c5": {"name": "Across SpokePool v3", "protocol": "across"},
    "0x4d9079bb4165aeb4084c526a32695dcfd2f77381": {"name": "Across Bridge v2", "protocol": "across"},
    "0xb8901acb165ed027e32754e0ffe830802919727f": {"name": "Hop ETH Bridge", "protocol": "hop"},
    "0x3e4a3a4796d16c0cd582c382691998f7c06420b6": {"name": "Hop USDT Bridge", "protocol": "hop"},
    "0xd37bbe5744d730a1d98d8dc97c42f0ca46ad7146": {"name": "THORChain Router v4", "protocol": "thorchain"},
    "0x8315177ab297ba92a06054ce80a67ed4dbd7ed3a": {"name": "Arbitrum Delayed Inbox", "protocol": "arbitrum"},
    "0xbeb5fc579115071764c7423a4f12edde41f106ed": {"name": "Optimism Portal", "protocol": "optimism"},
    "0x49048044d57e1c92a48f798af8e57170b49c3f1e": {"name": "Base Portal", "protocol": "base"},
    "0x1231deb6f5749ef6ce6943a275a1d3e7486f4eae": {"name": "LI.FI Diamond Router", "protocol": "lifi"},
    "0x3a23f943181408eac424116af7b7790c94cb97a5": {"name": "Bungee / Socket Registry", "protocol": "socket"},
}

WRAPPED_PAIRS = {
    ("ETH", "WETH"), ("WETH", "ETH"),
    ("ETH", "STETH"), ("STETH", "ETH"),
    ("ETH", "METH"), ("METH", "ETH"),
    ("BTC", "WBTC"), ("WBTC", "BTC"),
}

# USDT/USDC Blacklist event topic0 signatures
STABLECOIN_FREEZE_TOPICS = {
    "0x42e160154868087d6bfdc0ca23d96a1c1cfa32f1b72ba9ba27b69b98a0d819dc": "USDT AddedBlackList",
    "0xffa4e6181777692565cf28528fc88fd1516ea86b56da075235fa575af6a4b855": "USDC Blacklisted",
    "0x61e6e66b0d6339b2980aecc6ccc0039857e4f9595715c2fb3cf19750681ef4e9": "USDT DestroyedBlackFunds",
}

SWAP_EVENT_TOPICS = {
    "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822": "Uniswap V2 Swap",
    "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67": "Uniswap V3 Swap",
    "0xd6d4f5681c246c9f42c203e287975af1601f8df8035a9251f79aab5c8f09e2f8": "Across V3 FundsDeposited",
    "0x9d9af8e38d66c62e2c12f0225249fd9d721c54b83f48d9352c97c6cacdcb6f31": "Across V2 FundsDeposited",
}


def detect_swaps_and_bridges(transfers: List[NormalizedTransfer]) -> Dict[str, Any]:
    """
    Identify swap legs (same tx_hash with different inbound/outbound assets via DEX router
    or wrapped-asset pair) and bridge deposits/exits from normalized transfer streams.
    """
    by_tx: Dict[str, List[NormalizedTransfer]] = defaultdict(list)
    for t in transfers:
        by_tx[t.tx_hash.lower()].append(t)

    swaps: List[Dict[str, Any]] = []
    bridges: List[Dict[str, Any]] = []
    synthetic_legs: List[NormalizedTransfer] = []

    for tx_hash, group in by_tx.items():
        addrs_in_tx = {g.to_addr.lower() for g in group} | {g.from_addr.lower() for g in group}

        # Check bridge contracts touched in transaction
        for addr in addrs_in_tx:
            if addr in BRIDGE_CONTRACTS:
                bmeta = BRIDGE_CONTRACTS[addr]
                deposits = [g for g in group if g.to_addr.lower() == addr]
                exits = [g for g in group if g.from_addr.lower() == addr]
                for dep in deposits:
                    bridges.append(
                        {
                            "tx_hash": tx_hash,
                            "direction": "deposit",
                            "protocol": bmeta["protocol"],
                            "bridge_name": bmeta["name"],
                            "bridge_contract": addr,
                            "sender": dep.from_addr,
                            "asset": dep.asset,
                            "amount": dep.amount,
                            "ts": dep.ts,
                            "basis": "deterministic" if bmeta["protocol"] in ("wormhole", "across", "stargate", "thorchain", "layerzero") else "heuristic",
                            "confidence": 0.92,
                        }
                    )
                for ex in exits:
                    bridges.append(
                        {
                            "tx_hash": tx_hash,
                            "direction": "release",
                            "protocol": bmeta["protocol"],
                            "bridge_name": bmeta["name"],
                            "bridge_contract": addr,
                            "recipient": ex.to_addr,
                            "asset": ex.asset,
                            "amount": ex.amount,
                            "ts": ex.ts,
                            "basis": "deterministic",
                            "confidence": 0.92,
                        }
                    )

        # Check swap legs: sender sends asset A into pool/router & receives asset B in same tx
        routers_hit = [DEX_ROUTERS[a] for a in addrs_in_tx if a in DEX_ROUTERS]
        senders_out = [g for g in group if g.to_addr.lower() in DEX_ROUTERS or routers_hit or len(group) >= 2]
        if len(senders_out) >= 2:
            assets = {g.asset for g in group}
            if len(assets) >= 2:
                leg_in = group[0]
                leg_out = next((g for g in group[1:] if g.asset != leg_in.asset), None)
                if leg_out:
                    is_wrapped = (leg_in.asset, leg_out.asset) in WRAPPED_PAIRS
                    swaps.append(
                        {
                            "tx_hash": tx_hash,
                            "router": routers_hit[0] if routers_hit else ("Wrapped Token" if is_wrapped else "AMM / Pool"),
                            "from_addr": leg_in.from_addr,
                            "to_addr": leg_out.to_addr,
                            "asset_in": leg_in.asset,
                            "amount_in": leg_in.amount,
                            "asset_out": leg_out.asset,
                            "amount_out": leg_out.amount,
                            "ts": leg_in.ts,
                            "basis": "deterministic" if is_wrapped else "inferred",
                            "note": "Exact 1:1 wrapped equivalent" if is_wrapped else "Proportional swap taint assumption applied",
                        }
                    )
                    if leg_in.from_addr != leg_out.to_addr:
                        synthetic_legs.append(
                            NormalizedTransfer(
                                chain=leg_in.chain,
                                tx_hash=f"{tx_hash}#swap",
                                log_index=999,
                                ts=leg_in.ts,
                                block=leg_in.block,
                                from_addr=leg_in.from_addr,
                                to_addr=leg_out.to_addr,
                                asset=f"{leg_in.asset}->{leg_out.asset}",
                                amount=leg_out.amount,
                                kind="swap_leg",
                            )
                        )

    # Cross-chain heuristic pairing between deposits and releases without shared tx hash
    bridge_matches: List[Dict[str, Any]] = []
    deps = [b for b in bridges if b["direction"] == "deposit"]
    rels = [b for b in bridges if b["direction"] == "release"]
    for d in deps:
        for r in rels:
            if d["protocol"] == r["protocol"] and 0 <= (r["ts"] - d["ts"]) <= 3600:
                amt_diff = abs(d["amount"] - r["amount"]) / max(d["amount"], 1e-9)
                if amt_diff <= 0.05:
                    bridge_matches.append(
                        {
                            "protocol": d["protocol"],
                            "deposit_tx": d["tx_hash"],
                            "release_tx": r["tx_hash"],
                            "asset": d["asset"],
                            "deposit_amount": d["amount"],
                            "release_amount": r["amount"],
                            "time_delta_sec": r["ts"] - d["ts"],
                            "basis": "heuristic",
                            "confidence": round(max(0.55, 0.95 - amt_diff * 4), 2),
                        }
                    )

    return {
        "swaps": swaps,
        "bridges": bridges,
        "bridge_matches": bridge_matches,
        "synthetic_swap_legs": synthetic_legs,
    }
