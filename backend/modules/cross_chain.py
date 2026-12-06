"""
Axon Backend — Cross-Chain Holdings & Deterministic Address Detection Service
Fetches native balances across EVM (7 chains), BTC, SOL, and TRON networks.
"""
import asyncio
import logging
from typing import Dict, List

from core.config import get_etherscan_keys, get_trongrid_key
from core.http_client import http_manager
from core.pricing import get_native_prices, get_usd_to_inr_rate

logger = logging.getLogger("axon.cross_chain")

CHAINS: Dict[str, Dict] = {
    "Ethereum":  {"id": 1,     "symbol": "ETH"},
    "BSC":       {"id": 56,    "symbol": "BNB"},
    "Polygon":   {"id": 137,   "symbol": "POL"},
    "Optimism":  {"id": 10,    "symbol": "ETH"},
    "Arbitrum":  {"id": 42161, "symbol": "ETH"},
    "Base":      {"id": 8453,  "symbol": "ETH"},
    "Avalanche": {"id": 43114, "symbol": "AVAX"},
}

ALL_SYMBOLS = ["ETH", "BNB", "POL", "AVAX", "BTC", "SOL", "TRX"]


def detect_address_type(address: str) -> dict:
    """
    Deterministic address family/chain detection delegated to `coin_identifier`.
    Prevents misclassifying Cardano/Cosmos/Litecoin addresses as Solana.
    """
    from modules.coin_identifier import analyze_address_format

    addr = (address or "").strip()
    fmt = analyze_address_format(addr)
    family = fmt.get("family", "UNKNOWN")

    if family in ("EVM Compatible", "EVM"):
        return {
            "chain": "EVM",
            "type": "EVM",
            "coin": "Ethereum / EVM Compatible",
            "address_version": fmt.get("address_type", "EVM Hex (ERC-20 / Account)"),
            "forensic_notes": fmt.get("forensic_notes", ""),
            "explorer": fmt.get("explorer_url") or f"https://etherscan.io/address/{addr}",
        }
    if family in ("Tron", "TRON"):
        return {
            "chain": "Tron",
            "type": "TRON",
            "coin": "Tron (TRX)",
            "address_version": fmt.get("address_type", "TRC-20 / Base58Check"),
            "forensic_notes": fmt.get("forensic_notes", ""),
            "explorer": fmt.get("explorer_url") or f"https://tronscan.org/#/address/{addr}",
        }
    if family in ("Solana", "SOL"):
        return {
            "chain": "Solana",
            "type": "SOLANA",
            "coin": "Solana (SOL)",
            "address_version": fmt.get("address_type", "SPL Ed25519 Base58"),
            "forensic_notes": fmt.get("forensic_notes", ""),
            "explorer": fmt.get("explorer_url") or f"https://solscan.io/account/{addr}",
        }
    if family in ("Bitcoin", "BTC"):
        return {
            "chain": "Bitcoin",
            "type": "BTC",
            "coin": "Bitcoin (BTC)",
            "address_version": fmt.get("address_type", "Bitcoin UTXO"),
            "forensic_notes": fmt.get("forensic_notes", ""),
            "explorer": fmt.get("explorer_url") or f"https://mempool.space/address/{addr}",
        }
    return {
        "chain": fmt.get("chain") or "Unsupported",
        "type": "UNKNOWN",
        "coin": fmt.get("chain") or "Unknown",
        "address_version": fmt.get("address_type", "Unknown"),
        "forensic_notes": fmt.get("forensic_notes", ""),
        "explorer": fmt.get("explorer_url") or "",
    }


async def fetch_btc_balance(address: str) -> dict:
    # Primary: Blockstream / Mempool.space; Fallback: Blockchain.info
    for url in (
        f"https://blockstream.info/api/address/{address}",
        f"https://mempool.space/api/address/{address}",
    ):
        data = await http_manager.get_json(url, provider="blockstream", timeout=10.0, retries=1)
        if isinstance(data, dict) and "chain_stats" in data:
            stats = data["chain_stats"]
            sats = int(stats.get("funded_txo_sum", 0)) - int(stats.get("spent_txo_sum", 0))
            return {"chain": "Bitcoin", "balance": max(0.0, sats / 10**8), "symbol": "BTC", "error": None}

    data = await http_manager.get_json(
        f"https://blockchain.info/rawaddr/{address}?limit=0", provider="blockchain_info", timeout=10.0, retries=1
    )
    if isinstance(data, dict) and "final_balance" in data:
        return {"chain": "Bitcoin", "balance": data["final_balance"] / 10**8, "symbol": "BTC", "error": None}

    return {"chain": "Bitcoin", "balance": 0.0, "symbol": "BTC", "error": "Fetch failed"}


async def fetch_solana_balance(address: str) -> dict:
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": [address]}
    resp = await http_manager.post_json(
        "https://api.mainnet-beta.solana.com", provider="solana_rpc", json_body=payload, timeout=10.0, retries=1
    )
    if resp is not None and resp.status_code == 200:
        data = resp.json()
        if "result" in data and "value" in data["result"]:
            return {"chain": "Solana", "balance": data["result"]["value"] / 10**9, "symbol": "SOL", "error": None}
    return {"chain": "Solana", "balance": 0.0, "symbol": "SOL", "error": "Fetch failed"}


async def fetch_tron_balance(address: str) -> dict:
    headers = {}
    tg_key = get_trongrid_key()
    if tg_key:
        headers["TRON-PRO-API-KEY"] = tg_key
    data = await http_manager.get_json(
        f"https://api.trongrid.io/v1/accounts/{address}",
        provider="trongrid",
        headers=headers or None,
        timeout=10.0,
        retries=1,
    )
    if isinstance(data, dict) and data.get("success") and data.get("data"):
        balance_sun = data["data"][0].get("balance", 0)
        return {"chain": "Tron", "balance": balance_sun / 10**6, "symbol": "TRX", "error": None}
    return {"chain": "Tron", "balance": 0.0, "symbol": "TRX", "error": None}


async def fetch_chain_balance(address: str, chain_name: str, chain_info: dict, key: str) -> dict:
    url = (
        f"https://api.etherscan.io/v2/api"
        f"?chainid={chain_info['id']}&module=account&action=balance"
        f"&address={address}&tag=latest&apikey={key}"
    )
    data = await http_manager.get_json(url, provider="etherscan", timeout=10.0, retries=1)
    if isinstance(data, dict) and data.get("status") == "1":
        balance = int(data["result"]) / 10**18
        return {"chain": chain_name, "balance": balance, "symbol": chain_info["symbol"], "error": None}
    return {"chain": chain_name, "balance": 0.0, "symbol": chain_info["symbol"], "error": None}


async def get_cross_chain_holdings(address: str) -> dict:
    addr_info = detect_address_type(address)
    addr_type = addr_info["type"]
    balances: List[dict] = []
    non_evm_note = None

    if addr_type == "EVM":
        keys = get_etherscan_keys()
        if not keys:
            return {
                "error": "Missing Etherscan API key",
                "holdings": [],
                "total_net_worth_usd": 0,
                "total_net_worth_inr": 0,
            }
        key = keys[0]
        balance_tasks = [fetch_chain_balance(address, name, info, key) for name, info in CHAINS.items()]
        balances_res = await asyncio.gather(*balance_tasks, return_exceptions=True)
        balances = [b for b in balances_res if isinstance(b, dict)]
        non_evm_note = "To scan Bitcoin, Solana, or TRON holdings, enter the native address directly."
    elif addr_type == "BTC":
        balances = [await fetch_btc_balance(address)]
    elif addr_type == "SOLANA":
        balances = [await fetch_solana_balance(address)]
    elif addr_type == "TRON":
        balances = [await fetch_tron_balance(address)]
    else:
        return {"error": "Unknown or unsupported address format", "holdings": [], "total_net_worth_usd": 0, "total_net_worth_inr": 0}

    prices, usd_to_inr = await asyncio.gather(get_native_prices(ALL_SYMBOLS), get_usd_to_inr_rate())

    holdings = []
    total_net_worth_usd = 0.0
    total_net_worth_inr = 0.0

    for b in balances:
        sym = b["symbol"]
        price_usd = prices.get(sym, 0.0)
        price_inr = price_usd * usd_to_inr
        usd_value = b["balance"] * price_usd
        inr_value = b["balance"] * price_inr

        total_net_worth_usd += usd_value
        total_net_worth_inr += inr_value

        holdings.append(
            {
                "chain": b["chain"],
                "balance": round(b["balance"], 4),
                "symbol": sym,
                "usd_value": round(usd_value, 2),
                "inr_value": round(inr_value, 2),
                "price_usd": round(price_usd, 2),
                "error": b.get("error"),
            }
        )

    holdings.sort(key=lambda x: x["usd_value"], reverse=True)

    return {
        "address": address,
        "detected_type": addr_type,
        "holdings": holdings,
        "total_net_worth_usd": round(total_net_worth_usd, 2),
        "total_net_worth_inr": round(total_net_worth_inr, 2),
        "active_chains_count": sum(1 for h in holdings if h["balance"] > 0),
        "non_evm_note": non_evm_note,
    }
