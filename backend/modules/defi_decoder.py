"""
Axon Backend — DeFi Protocol Interaction Decoder
Translates raw transaction hex calldata and method IDs into human-readable narratives.
Uses Openchain API (4byte directory) to decode unknown function signatures.
"""
import asyncio
import logging
from typing import Dict, List

from core.address_utils import truncate_address
from core.http_client import http_manager

logger = logging.getLogger("axon.defi_decoder")

# Known common signatures to avoid unnecessary Openchain lookups
COMMON_SIGS: Dict[str, str] = {
    "0xa9059cbb": "transfer(address,uint256)",
    "0x095ea7b3": "approve(address,uint256)",
    "0x23b872dd": "transferFrom(address,address,uint256)",
    "0xd0e30db0": "deposit()",
    "0x2e1a7d4d": "withdraw(uint256)",
    "0x38ed1739": "swapExactTokensForTokens(uint256,uint256,address[],address,uint256)",
    "0x7ff36ab5": "swapExactETHForTokens(uint256,address[],address,uint256)",
    "0x18cbafe5": "swapExactTokensForETH(uint256,uint256,address[],address,uint256)",
    "0x4a25d94a": "swapTokensForExactETH(uint256,uint256,address[],address,uint256)",
    "0x8803dbee": "swapTokensForExactTokens(uint256,uint256,address[],address,uint256)",
    "0x5c11d795": "swapExactTokensForTokensSupportingFeeOnTransferTokens(uint256,uint256,address[],address,uint256)",
    "0xb6f9de95": "swapExactETHForTokensSupportingFeeOnTransferTokens(uint256,address[],address,uint256)",
    "0x791ac947": "swapExactTokensForETHSupportingFeeOnTransferTokens(uint256,uint256,address[],address,uint256)",
    "0x0162e2d0": "borrow(uint256)",
    "0xfbf9a0cd": "repayBorrow(uint256)",
}

_DEFI_KEYWORDS = ("swap", "deposit", "stake", "borrow", "mint", "claim", "liquidity", "pool", "burn", "bridge", "withdraw")


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


async def _fetch_signatures(method_ids: set) -> Dict[str, str]:
    """Fetch function signatures from Openchain API in batches of 50."""
    if not method_ids:
        return {}

    signatures: Dict[str, str] = {}
    method_list = sorted(method_ids)
    for i in range(0, len(method_list), 50):
        chunk = method_list[i : i + 50]
        url = f"https://api.openchain.xyz/signature-database/v1/lookup?function={','.join(chunk)}"
        try:
            data = await http_manager.get_json(url, provider="openchain", timeout=10.0, retries=1)
            if isinstance(data, dict) and data.get("ok") and isinstance(data.get("result", {}).get("function"), dict):
                for m_id, sig_list in data["result"]["function"].items():
                    if sig_list:
                        signatures[m_id.lower()] = sig_list[0].get("name", "Unknown Function")
        except Exception as exc:
            logger.warning("Openchain signature fetch failed: %s", exc)
        if i + 50 < len(method_list):
            await asyncio.sleep(0.25)

    return signatures


async def decode_defi_interactions(transactions: List[Dict]) -> List[Dict]:
    """
    Analyze transactions to find smart contract / DeFi interactions,
    decode their calldata method IDs, and return human-readable summaries.
    """
    decoded_interactions: List[Dict] = []
    unknown_methods = set()

    for tx in transactions or []:
        input_data = tx.get("input") or ""
        if len(input_data) >= 10 and input_data != "0x":
            method_id = input_data[:10].lower()
            if method_id not in COMMON_SIGS and not tx.get("functionName"):
                unknown_methods.add(method_id)

    fetched_sigs = await _fetch_signatures(unknown_methods) if unknown_methods else {}
    all_sigs = {**COMMON_SIGS, **fetched_sigs}

    for tx in transactions or []:
        input_data = tx.get("input") or ""
        if len(input_data) < 10 or input_data == "0x":
            continue

        method_id = input_data[:10].lower()
        func_name = (tx.get("functionName") or "").strip()
        signature = func_name or all_sigs.get(method_id, "Unknown Function")
        simple_name = signature.split("(")[0].strip() or "Unknown Function"

        to_addr = tx.get("to") or ""
        try:
            val_eth = float(tx.get("value") or 0) / 10**18
        except (TypeError, ValueError):
            val_eth = 0.0

        narrative = f"Called {simple_name} on {truncate_address(to_addr, 8, 4) or 'contract'}"
        if val_eth > 0:
            narrative += f" with {val_eth:.4f} ETH"

        is_defi = any(kw in simple_name.lower() for kw in _DEFI_KEYWORDS)
        if is_defi or signature != "Unknown Function":
            decoded_interactions.append(
                {
                    "hash": tx.get("hash", ""),
                    "timestamp": str(tx.get("timeStamp") or tx.get("timestamp") or "0"),
                    "to": to_addr,
                    "method_id": method_id,
                    "signature": signature,
                    "simple_name": simple_name,
                    "narrative": narrative,
                    "is_defi": is_defi,
                }
            )

    decoded_interactions.sort(key=lambda x: _safe_int(x.get("timestamp")), reverse=True)
    return decoded_interactions
