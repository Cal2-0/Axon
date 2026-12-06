"""
Axon Backend — Upstream API Health Monitor
"""
import asyncio
import logging
import os
import time

from core.config import get_alchemy_key, get_bitquery_key, get_etherscan_keys, get_groq_keys, get_xai_key
from core.http_client import http_manager

logger = logging.getLogger("axon.health")
_bitquery_health_cache = {"ok": False, "expires_at": 0.0, "sig": ""}


async def check_etherscan() -> bool:
    keys = get_etherscan_keys()
    if not keys:
        return False
    url = (
        "https://api.etherscan.io/v2/api?chainid=1&module=account&action=balance"
        f"&address=0x0000000000000000000000000000000000000000&tag=latest&apikey={keys[0]}"
    )
    try:
        data = await http_manager.get_json(url, provider="etherscan", timeout=8.0, retries=0)
        return isinstance(data, dict) and (data.get("status") == "1" or data.get("message") == "NOTOK")
    except Exception as exc:
        logger.debug("Etherscan health check failed: %s", exc)
        return False


async def check_alchemy() -> bool:
    key = get_alchemy_key()
    if not key:
        return False
    url = f"https://eth-mainnet.g.alchemy.com/v2/{key}"
    payload = {"jsonrpc": "2.0", "method": "eth_blockNumber", "params": [], "id": 1}
    try:
        resp = await http_manager.post_json(url, provider="default", json_body=payload, timeout=8.0, retries=0)
        if resp is None or resp.status_code != 200:
            return False
        data = resp.json()
        return "result" in data
    except Exception as exc:
        logger.debug("Alchemy health check failed: %s", exc)
        return False


async def check_goplus() -> bool:
    url = "https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses=0xdAC17F958D2ee523a2206206994597C13D831ec7"
    try:
        data = await http_manager.get_json(url, provider="goplus", timeout=8.0, retries=0)
        return isinstance(data, dict) and data.get("code") == 1
    except Exception as exc:
        logger.debug("GoPlus health check failed: %s", exc)
        return False


async def check_defillama() -> bool:
    url = "https://coins.llama.fi/prices/current/ethereum:0xdAC17F958D2ee523a2206206994597C13D831ec7"
    try:
        data = await http_manager.get_json(url, provider="defillama", timeout=8.0, retries=0)
        return isinstance(data, dict) and "coins" in data
    except Exception as exc:
        logger.debug("DefiLlama health check failed: %s", exc)
        return False


async def check_groq() -> bool:
    keys = get_groq_keys()
    if not keys:
        return False
    url = "https://api.groq.com/openai/v1/models"
    for key in keys:
        headers = {"Authorization": f"Bearer {key}"}
        try:
            data = await http_manager.get_json(url, provider="groq", headers=headers, timeout=8.0, retries=0)
            if isinstance(data, dict) and data.get("data"):
                return True
        except Exception as exc:
            logger.debug("Groq health check failed for key: %s", exc)
    return False


async def check_xai() -> bool:
    key = get_xai_key()
    if not key:
        return False
    try:
        data = await http_manager.get_json(
            "https://api.x.ai/v1/models",
            provider="default",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8.0,
            retries=0,
        )
        return isinstance(data, dict) and bool(data.get("data"))
    except Exception as exc:
        logger.debug("xAI health check failed: %s", exc)
        return False


async def check_bitquery() -> bool:
    """Check Bitquery connectivity with a 10-minute cache so 30s UI polling never exhausts daily points."""
    from providers.bitquery_provider import BitqueryProvider
    provider = BitqueryProvider()
    key = await provider.get_access_token()
    if not key:
        return False

    now = time.monotonic()
    sig = key[-12:]
    if _bitquery_health_cache["sig"] == sig and now < _bitquery_health_cache["expires_at"]:
        return _bitquery_health_cache["ok"]

    endpoint = "https://streaming.bitquery.io/graphql" if (key.startswith("ory_") or key.count(".") == 2) else "https://graphql.bitquery.io"
    try:
        resp = await http_manager.post_json(
            endpoint,
            provider="default",
            headers=provider._headers(key),
            json_body={"query": "{ __typename }"},
            timeout=10.0,
            retries=0,
        )
        ok = resp is not None and resp.status_code == 200
        if resp is not None and resp.status_code == 402:
            logger.warning("Bitquery points quota exhausted (HTTP 402); waiting before next probe.")
        _bitquery_health_cache.update({"ok": ok, "expires_at": now + 600.0, "sig": sig})
        return ok
    except Exception as exc:
        logger.debug("Bitquery health check failed: %s", exc)
        _bitquery_health_cache.update({"ok": False, "expires_at": now + 120.0, "sig": sig})
        return False


async def get_all_health() -> dict:
    checks = [
        ("Etherscan", check_etherscan()),
        ("Alchemy", check_alchemy()),
        ("GoPlus", check_goplus()),
        ("DefiLlama", check_defillama()),
        ("Groq", check_groq()),
        ("Bitquery", check_bitquery()),
    ]
    if os.getenv("AXON_ENABLE_XAI", "false").lower() == "true" and get_xai_key():
        checks.append(("xAI", check_xai()))

    results = await asyncio.gather(*(coro for _, coro in checks), return_exceptions=True)
    return {
        name: (res if isinstance(res, bool) else False)
        for (name, _), res in zip(checks, results)
    }
