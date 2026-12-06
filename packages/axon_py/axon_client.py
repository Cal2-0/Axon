"""
AXON Python SDK (`axon_py`, `plan.md` §10.3).
Lightweight synchronous/async client for programmatic tracing, evidence verification, and case exports.
"""
from typing import Any, Dict, Optional
import httpx


class AxonClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8001", api_key: str = "", bearer_token: str = "", timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.headers: Dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            self.headers["X-API-Key"] = api_key
        if bearer_token:
            self.headers["Authorization"] = f"Bearer {bearer_token}"
        self.timeout = timeout

    def health(self) -> Dict[str, Any]:
        return httpx.get(f"{self.base_url}/health/apis", headers=self.headers, timeout=self.timeout).json()

    def scan_wallet(self, address: str, depth: str = "quick", case_id: Optional[int] = None) -> Dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/scan/wallet",
            json={"address": address, "depth": depth, "case_id": case_id},
            headers=self.headers,
            timeout=self.timeout,
        )
        r.raise_for_status()
        return r.json()

    def trace_taint(self, address: str, *, chain: str = "ETH", model: str = "fifo", max_hops: int = 3) -> Dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/scan/trace/full",
            json={"address": address, "chain": chain, "model": model, "max_hops": max_hops},
            headers=self.headers,
            timeout=self.timeout,
        )
        r.raise_for_status()
        return r.json()

    def verify_report(self, report_id: str) -> Dict[str, Any]:
        r = httpx.get(f"{self.base_url}/verify/{report_id}", headers=self.headers, timeout=self.timeout)
        r.raise_for_status()
        return r.json()
