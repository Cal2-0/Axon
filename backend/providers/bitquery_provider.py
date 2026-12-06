"""
Bitquery GraphQL Provider Adapter (`BITQUERY_API_KEY`).
Supports cross-chain transfer queries across Ethereum, BSC, Polygon, and TRON.
"""
import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.address_utils import normalize_address
from core.config import get_bitquery_key, get_bitquery_oauth_creds
from core.http_client import http_manager
from providers.base import ChainDataProvider, NormalizedTransfer

logger = logging.getLogger("axon.providers.bitquery")

BITQUERY_V1_URL = "https://graphql.bitquery.io"
BITQUERY_V2_URL = "https://streaming.bitquery.io/graphql"
BITQUERY_OAUTH_TOKEN_URL = "https://oauth2.bitquery.io/oauth2/token"

_oauth_token_cache: Dict[str, Any] = {"token": "", "expires_at": 0.0}

_EVM_NETWORK_MAP = {
    "ETH": "ethereum",
    "EVM": "ethereum",
    "BSC": "bsc",
    "POLYGON": "matic",
    "MATIC": "matic",
}

_EVM_V2_NETWORK_MAP = {
    "ETH": "eth",
    "EVM": "eth",
    "BSC": "bsc",
    "POLYGON": "matic",
    "MATIC": "matic",
    "ARBITRUM": "arbitrum",
    "OPTIMISM": "optimism",
    "BASE": "base",
}

_TRANSFERS_V2_SENDER_QUERY = """
query AxonV2Sender($network: evm_network!, $address: String!, $limit: Int!) {
  EVM(dataset: combined, network: $network) {
    Transfers(
      limit: {count: $limit}
      where: {Transfer: {Sender: {is: $address}}}
    ) {
      Transaction { Hash }
      Block { Number Time }
      Transfer {
        Sender
        Receiver
        Amount
        Currency { Symbol SmartContract }
      }
    }
  }
}
"""

_TRANSFERS_V2_RECEIVER_QUERY = """
query AxonV2Receiver($network: evm_network!, $address: String!, $limit: Int!) {
  EVM(dataset: combined, network: $network) {
    Transfers(
      limit: {count: $limit}
      where: {Transfer: {Receiver: {is: $address}}}
    ) {
      Transaction { Hash }
      Block { Number Time }
      Transfer {
        Sender
        Receiver
        Amount
        Currency { Symbol SmartContract }
      }
    }
  }
}
"""

_TRANSFERS_QUERY = """
query AxonTransfers($network: EthereumNetwork!, $address: String!, $limit: Int!) {
  ethereum(network: $network) {
    transfers(
      options: {desc: "block.timestamp.unixtime", limit: $limit}
      any: [{sender: {is: $address}}, {receiver: {is: $address}}]
    ) {
      transaction { hash }
      block { height timestamp { unixtime } }
      sender { address }
      receiver { address }
      currency { symbol address }
      amount
      amount_usd: amount(in: USD)
    }
  }
}
"""


class BitqueryProvider(ChainDataProvider):
    provider_name = "bitquery"

    async def get_access_token(self) -> str:
        """Resolve direct BITQUERY_API_KEY/OAUTH_TOKEN or exchange client_credentials for an OAuth2 token."""
        direct = get_bitquery_key()
        if direct:
            return direct

        client_id, client_secret = get_bitquery_oauth_creds()
        if not (client_id and client_secret):
            return ""

        now = time.time()
        if _oauth_token_cache["token"] and now < _oauth_token_cache["expires_at"] - 60:
            return _oauth_token_cache["token"]

        client = await http_manager.get_client()
        try:
            resp = await client.post(
                BITQUERY_OAUTH_TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "scope": "api",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10.0,
            )
            if resp.status_code == 200:
                body = resp.json()
                token = body.get("access_token") or ""
                expires_in = int(body.get("expires_in") or 3600)
                if token:
                    _oauth_token_cache["token"] = token
                    _oauth_token_cache["expires_at"] = now + expires_in
                    return token
        except Exception as exc:
            logger.warning("Bitquery OAuth2 token exchange failed: %s", exc)
        return ""

    def _headers(self, key: str) -> Dict[str, str]:
        # Bitquery v2 tokens start with 'ory_at_' or are OAuth2 JWTs; v1 keys use X-API-KEY
        if key.startswith("ory_") or key.count(".") == 2:
            return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        return {"X-API-KEY": key, "Content-Type": "application/json"}

    async def query_graphql(
        self,
        query: str,
        variables: Dict[str, Any],
        *,
        scan_id: Optional[str] = None,
        vault_db: Any = None,
    ) -> Optional[Dict[str, Any]]:
        key = await self.get_access_token()
        if not key:
            return None

        endpoint = BITQUERY_V2_URL if (key.startswith("ory_") or key.count(".") == 2) else BITQUERY_V1_URL
        payload = {"query": query, "variables": variables}
        resp = await http_manager.post_json(
            endpoint,
            provider="default",
            headers=self._headers(key),
            json_body=payload,
            timeout=15.0,
            retries=1,
        )
        if resp is None or resp.status_code != 200:
            return None
        try:
            data = resp.json()
        except ValueError:
            return None

        if vault_db is not None:
            try:
                from core.evidence_vault import record_evidence
                record_evidence(
                    vault_db,
                    scan_id=scan_id,
                    provider=self.provider_name,
                    endpoint=endpoint,
                    request_params={"variables": variables},
                    raw_payload=data,
                )
            except Exception as exc:
                logger.warning("Evidence vault record failed for Bitquery: %s", exc)

        return data

    async def get_transfers(
        self,
        address: str,
        *,
        chain: str = "ETH",
        limit: int = 50,
        scan_id: Optional[str] = None,
        vault_db: Any = None,
    ) -> List[NormalizedTransfer]:
        key = await self.get_access_token()
        if not key:
            return []

        norm_addr = normalize_address(address, chain)
        is_v2 = key.startswith("ory_") or key.count(".") == 2
        transfers: List[NormalizedTransfer] = []

        if is_v2:
            net_v2 = _EVM_V2_NETWORK_MAP.get(chain.upper())
            if not net_v2:
                return []
            half_lim = max(1, min(limit, 50))
            for q_str in (_TRANSFERS_V2_SENDER_QUERY, _TRANSFERS_V2_RECEIVER_QUERY):
                data = await self.query_graphql(
                    q_str,
                    {"network": net_v2, "address": norm_addr, "limit": half_lim},
                    scan_id=scan_id,
                    vault_db=vault_db,
                )
                rows = ((data or {}).get("data") or {}).get("EVM", {}).get("Transfers") or []
                for idx, row in enumerate(rows):
                    tx_hash = ((row.get("Transaction") or {}).get("Hash") or "").strip()
                    blk = row.get("Block") or {}
                    ts_str = blk.get("Time") or ""
                    ts_int = 0
                    if isinstance(ts_str, str) and ts_str:
                        try:
                            ts_int = int(datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp())
                        except ValueError:
                            ts_int = 0
                    tr = row.get("Transfer") or {}
                    frm = normalize_address(tr.get("Sender") or "", chain)
                    to = normalize_address(tr.get("Receiver") or "", chain)
                    cur = tr.get("Currency") or {}
                    sym = (cur.get("Symbol") or chain).upper()
                    sc = (cur.get("SmartContract") or "").strip().lower()
                    kind = "native" if sc in ("", "-", "0x", "0x0000000000000000000000000000000000000000") else "erc20"
                    try:
                        amt = max(0.0, float(tr.get("Amount") or 0.0))
                    except (TypeError, ValueError):
                        amt = 0.0

                    transfers.append(
                        NormalizedTransfer(
                            chain=chain.upper(),
                            tx_hash=tx_hash or f"bq2-{idx}",
                            log_index=idx,
                            ts=ts_int,
                            block=int(blk.get("Number") or 0),
                            from_addr=frm,
                            to_addr=to,
                            asset=sym,
                            amount=amt,
                            kind=kind,
                        )
                    )
            transfers.sort(key=lambda t: t.ts, reverse=True)
            return transfers[:limit]

        network = _EVM_NETWORK_MAP.get(chain.upper())
        if not network:
            return []

        data = await self.query_graphql(
            _TRANSFERS_QUERY,
            {"network": network, "address": norm_addr, "limit": limit},
            scan_id=scan_id,
            vault_db=vault_db,
        )
        if not isinstance(data, dict):
            return []

        rows = ((data.get("data") or {}).get("ethereum") or {}).get("transfers") or []
        for idx, row in enumerate(rows):
            tx_hash = ((row.get("transaction") or {}).get("hash") or "").strip()
            blk = row.get("block") or {}
            ts_val = (blk.get("timestamp") or {}).get("unixtime")
            ts_int = int(ts_val) if ts_val else 0
            if not ts_int and isinstance(blk.get("timestamp"), str):
                try:
                    ts_int = int(datetime.fromisoformat(blk["timestamp"].replace("Z", "+00:00")).timestamp())
                except ValueError:
                    ts_int = 0

            frm = normalize_address((row.get("sender") or {}).get("address") or "", chain)
            to = normalize_address((row.get("receiver") or {}).get("address") or "", chain)
            cur = row.get("currency") or {}
            sym = (cur.get("symbol") or chain).upper()
            token_addr = (cur.get("address") or "").strip()
            kind = "native" if token_addr in ("", "-", "0x0000000000000000000000000000000000000000") else "erc20"
            amt = max(0.0, float(row.get("amount") or 0.0))
            usd_val = row.get("amount_usd")

            transfers.append(
                NormalizedTransfer(
                    chain=chain.upper(),
                    tx_hash=tx_hash or f"bq-{idx}",
                    log_index=idx,
                    ts=ts_int,
                    block=int(blk.get("height") or 0),
                    from_addr=frm,
                    to_addr=to,
                    asset=sym,
                    amount=amt,
                    usd_at_ts=float(usd_val) if isinstance(usd_val, (int, float)) else None,
                    kind=kind,
                )
            )
        return transfers
