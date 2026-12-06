"""
AXON Wallet Token Approval Risk Scanner & Unsigned Revoke Builder (`plan.md` §7).

Lists live ERC-20 `Approval` and ERC-721/1155 `ApprovalForAll` spenders for a wallet,
cross-references known routers/malicious spenders, and generates unsigned
`approve(spender, 0)` revoke transaction calldata.
"""
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from core.address_utils import normalize_address
from core.swaps_bridges import DEX_ROUTERS
from modules.intel_lookup import lookup_attribution
from providers.etherscan_provider import EtherscanProvider

ERC20_APPROVAL_TOPIC0 = "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"
APPROVAL_FOR_ALL_TOPIC0 = "0x17307eab39ab6107e8899845ad3d59bd9653f200f220920489ca2b5937696c31"
UNLIMITED_THRESHOLD = 2**200


def build_erc20_revoke_calldata(spender: str) -> str:
    """Build standard ERC-20 `approve(address spender, uint256 0)` calldata (`0x095ea7b3`)."""
    clean = normalize_address(spender, "EVM").lower().replace("0x", "").rjust(64, "0")
    zero_amount = "0" * 64
    return f"0x095ea7b3{clean}{zero_amount}"


def build_nft_revoke_calldata(operator: str) -> str:
    """Build standard ERC-721/1155 `setApprovalForAll(address operator, bool false)` calldata."""
    clean = normalize_address(operator, "EVM").lower().replace("0x", "").rjust(64, "0")
    false_word = "0" * 64
    return f"0xa22cb465{clean}{false_word}"


def _topic_to_addr(topic: str) -> str:
    if not topic or len(topic) < 42:
        return ""
    return ("0x" + topic[-40:]).lower()


async def scan_wallet_approvals(address: str, db: Session, *, chain: str = "ETH") -> Dict[str, Any]:
    """Scan historical Approval & ApprovalForAll logs for an EVM owner wallet and score active risk."""
    owner = normalize_address(address, "EVM").lower()
    padded_owner = "0x" + owner.replace("0x", "").rjust(64, "0")

    eth = EtherscanProvider()
    # Query logs where owner appears in indexed topics (token contract approvals emitted with owner as topic1)
    from core.config import get_etherscan_keys
    from core.http_client import http_manager

    keys = get_etherscan_keys()
    approvals: List[Dict[str, Any]] = []

    if keys:
        chain_id = 1 if chain.upper() in ("ETH", "EVM") else 56
        for topic0, kind in ((ERC20_APPROVAL_TOPIC0, "ERC-20"), (APPROVAL_FOR_ALL_TOPIC0, "NFT-All")):
            url = (
                f"https://api.etherscan.io/v2/api?chainid={chain_id}&module=logs&action=getLogs"
                f"&fromBlock=0&toBlock=latest&topic0={topic0}&topic0_1_opr=and&topic1={padded_owner}"
                f"&page=1&offset=100&apikey={keys[0]}"
            )
            data = await http_manager.get_json(url, provider="etherscan", timeout=10.0, retries=1)
            logs = (data or {}).get("result") if isinstance(data, dict) and data.get("status") == "1" else []
            if not isinstance(logs, list):
                continue

            # Track latest state per (token, spender)
            latest_map: Dict[tuple, Dict[str, Any]] = {}
            for row in logs:
                topics = row.get("topics") or []
                if len(topics) < 3:
                    continue
                token = (row.get("address") or "").lower()
                spender = _topic_to_addr(topics[2])
                raw_data = (row.get("data") or "0x0").replace("0x", "") or "0"
                val = int(raw_data, 16) if raw_data else 0
                is_revoked = val == 0
                is_unlimited = val >= UNLIMITED_THRESHOLD or (kind == "NFT-All" and val == 1)

                latest_map[(token, spender)] = {
                    "token": token,
                    "spender": spender,
                    "standard": kind,
                    "is_revoked": is_revoked,
                    "is_unlimited": is_unlimited,
                    "tx_hash": row.get("transactionHash", ""),
                    "block": int(row.get("blockNumber", "0x0"), 16) if str(row.get("blockNumber", "")).startswith("0x") else int(row.get("blockNumber") or 0),
                }

            for item in latest_map.values():
                if item["is_revoked"]:
                    continue
                sp = item["spender"]
                attr = lookup_attribution(db, sp)
                known_router = DEX_ROUTERS.get(sp)
                risk_level = "CRITICAL" if (attr.get("risk_level") in ("CRITICAL", "HIGH") or attr.get("type") in ("Scam", "Phishing", "Drainer")) else (
                    "LOW" if known_router else ("HIGH" if item["is_unlimited"] else "MEDIUM")
                )
                approvals.append(
                    {
                        **item,
                        "spender_label": attr.get("name") or known_router or "Unattributed Spender",
                        "risk_level": risk_level,
                        "revoke_tx": {
                            "to": item["token"],
                            "value": "0x0",
                            "data": build_nft_revoke_calldata(sp) if kind == "NFT-All" else build_erc20_revoke_calldata(sp),
                        },
                    }
                )

    high_risk_count = sum(1 for a in approvals if a["risk_level"] in ("CRITICAL", "HIGH"))
    return {
        "owner": owner,
        "chain": chain.upper(),
        "active_approvals_count": len(approvals),
        "high_risk_count": high_risk_count,
        "approvals": approvals,
    }
