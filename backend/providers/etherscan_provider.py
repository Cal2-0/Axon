"""
Etherscan v2 Provider Adapter (`ETHERSCAN_API_KEY`).
Fetches native, internal, and ERC-20 transfers into canonical `NormalizedTransfer` objects
while optionally persisting raw responses in the Evidence Vault.
"""
import logging
from typing import Any, Dict, List, Optional

from core.address_utils import normalize_address
from core.config import get_etherscan_keys
from core.http_client import http_manager
from providers.base import ChainDataProvider, NormalizedTransfer

logger = logging.getLogger("axon.providers.etherscan")

_CHAIN_IDS: Dict[str, int] = {
    "ETH": 1,
    "EVM": 1,
    "OPTIMISM": 10,
    "BSC": 56,
    "POLYGON": 137,
    "BASE": 8453,
    "ARBITRUM": 42161,
    "AVALANCHE": 43114,
}


class EtherscanProvider(ChainDataProvider):
    provider_name = "etherscan"

    async def get_transfers(
        self,
        address: str,
        *,
        chain: str = "ETH",
        limit: int = 50,
        scan_id: Optional[str] = None,
        vault_db: Any = None,
        include_internal: bool = True,
    ) -> List[NormalizedTransfer]:
        keys = get_etherscan_keys()
        if not keys:
            return []

        chain_id = _CHAIN_IDS.get(chain.upper(), 1)
        norm_addr = normalize_address(address, "EVM")
        transfers: List[NormalizedTransfer] = []

        actions = [("txlist", "native"), ("tokentx", "erc20")]
        if include_internal:
            actions.append(("txlistinternal", "internal"))

        for action, kind in actions:
            url = (
                f"https://api.etherscan.io/v2/api?chainid={chain_id}&module=account"
                f"&action={action}&address={norm_addr}&page=1&offset={limit}&sort=desc&apikey={keys[0]}"
            )
            data = await http_manager.get_json(url, provider="etherscan", timeout=12.0, retries=1)
            if not isinstance(data, dict) or data.get("status") != "1":
                continue

            ev_id = None
            if vault_db is not None:
                try:
                    from core.evidence_vault import record_evidence
                    ev = record_evidence(
                        vault_db,
                        scan_id=scan_id,
                        provider=self.provider_name,
                        endpoint=f"v2/account/{action}",
                        request_params={"chainid": chain_id, "address": norm_addr, "offset": limit},
                        raw_payload=data,
                    )
                    ev_id = ev.id
                except Exception as exc:
                    logger.warning("Evidence vault record failed for %s: %s", action, exc)

            for idx, tx in enumerate(data.get("result") or []):
                if tx.get("isError") == "1":
                    continue
                decimals = int(tx.get("tokenDecimal") or 18) if kind == "erc20" else 18
                try:
                    amt = float(tx.get("value") or 0) / (10**decimals)
                except (TypeError, ValueError):
                    amt = 0.0
                if amt <= 0:
                    continue

                transfers.append(
                    NormalizedTransfer(
                        chain=chain.upper(),
                        tx_hash=tx.get("hash", ""),
                        log_index=idx,
                        ts=int(tx.get("timeStamp") or 0),
                        block=int(tx.get("blockNumber") or 0),
                        from_addr=normalize_address(tx.get("from", ""), "EVM"),
                        to_addr=normalize_address(tx.get("to", ""), "EVM"),
                        asset=(tx.get("tokenSymbol") or chain).upper() if kind == "erc20" else chain.upper(),
                        amount=amt,
                        kind=kind,  # type: ignore[arg-type]
                        evidence_ref=ev_id,
                    )
                )

        transfers.sort(key=lambda t: t.ts)
        return transfers

    async def get_logs(
        self,
        address: str,
        *,
        topic0: str = "",
        chain: str = "ETH",
        from_block: int = 0,
        to_block: str = "latest",
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        keys = get_etherscan_keys()
        if not keys:
            return []
        chain_id = _CHAIN_IDS.get(chain.upper(), 1)
        norm_addr = normalize_address(address, "EVM")
        url = (
            f"https://api.etherscan.io/v2/api?chainid={chain_id}&module=logs&action=getLogs"
            f"&fromBlock={from_block}&toBlock={to_block}&address={norm_addr}&page=1&offset={limit}&apikey={keys[0]}"
        )
        if topic0:
            url += f"&topic0={topic0}"
        data = await http_manager.get_json(url, provider="etherscan", timeout=12.0, retries=1)
        if isinstance(data, dict) and data.get("status") == "1" and isinstance(data.get("result"), list):
            return data["result"]
        return []

    async def get_tx_receipt(self, tx_hash: str, *, chain: str = "ETH") -> Optional[Dict[str, Any]]:
        keys = get_etherscan_keys()
        if not keys:
            return None
        chain_id = _CHAIN_IDS.get(chain.upper(), 1)
        url = (
            f"https://api.etherscan.io/v2/api?chainid={chain_id}&module=proxy"
            f"&action=eth_getTransactionReceipt&txhash={tx_hash}&apikey={keys[0]}"
        )
        data = await http_manager.get_json(url, provider="etherscan", timeout=10.0, retries=1)
        if isinstance(data, dict) and isinstance(data.get("result"), dict):
            return data["result"]
        return None
