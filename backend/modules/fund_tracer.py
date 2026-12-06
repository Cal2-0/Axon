"""
Axon Backend — Bounded BFS Fund Flow Tracer (Trace to Exchange)
"""
import logging
from collections import deque
from typing import Dict, Set

from sqlalchemy.orm import Session

from core.address_utils import normalize_address
from core.config import get_etherscan_keys
from core.http_client import http_manager
from database.models import AttributionRecord

logger = logging.getLogger("axon.fund_tracer")

MAX_HOPS = 3
DUST_LIMIT_WEI = 10_000_000_000_000_000  # 0.01 ETH


class FundTracer:
    def __init__(self, db: Session, max_hops: int = MAX_HOPS):
        self.db = db
        self.max_hops = max(1, min(max_hops, 4))
        self.nodes: Dict[str, dict] = {}
        self.edges: list = []
        self.visited: Set[str] = set()

    def _check_attribution(self, address: str) -> dict:
        record = self.db.query(AttributionRecord).filter(AttributionRecord.address.ilike(address)).first()
        if record:
            return {"is_known": True, "name": record.entity_name, "type": record.entity_type}
        return {"is_known": False, "name": "Unattributed EOA", "type": "EOA"}

    async def fetch_transactions(self, address: str) -> list:
        keys = get_etherscan_keys()
        if not keys:
            return []
        url = (
            "https://api.etherscan.io/v2/api?chainid=1&module=account&action=txlist"
            f"&address={address}&startblock=0&endblock=99999999&page=1&offset=100&sort=desc&apikey={keys[0]}"
        )
        res = await http_manager.get_json(url, provider="etherscan", timeout=12.0, retries=1)
        if isinstance(res, dict) and res.get("status") == "1" and isinstance(res.get("result"), list):
            return res["result"]
        return []

    async def trace_forward(self, root_address: str) -> dict:
        """Trace outgoing native ETH funds using bounded BFS with attribution circuit breaker."""
        root = normalize_address(root_address, "EVM")
        queue = deque([(root, 0)])
        self.nodes[root] = {"id": root, "depth": 0, **self._check_attribution(root)}

        while queue:
            current_addr, depth = queue.popleft()
            if current_addr in self.visited:
                continue
            self.visited.add(current_addr)

            if depth >= self.max_hops:
                continue

            if self.nodes[current_addr]["is_known"] and current_addr != root:
                continue

            txs = await self.fetch_transactions(current_addr)
            for tx in txs:
                if tx.get("isError") == "1":
                    continue
                if (tx.get("from") or "").lower() != current_addr:
                    continue
                try:
                    val = int(tx.get("value") or 0)
                except ValueError:
                    continue
                if val < DUST_LIMIT_WEI:
                    continue

                to_addr = (tx.get("to") or "").lower()
                if not to_addr:
                    continue

                self.edges.append(
                    {
                        "source": current_addr,
                        "target": to_addr,
                        "value_wei": str(val),
                        "hash": tx.get("hash", ""),
                    }
                )
                if to_addr not in self.nodes:
                    self.nodes[to_addr] = {"id": to_addr, "depth": depth + 1, **self._check_attribution(to_addr)}
                if to_addr not in self.visited:
                    queue.append((to_addr, depth + 1))

        return {
            "root": root,
            "nodes": list(self.nodes.values()),
            "edges": self.edges,
        }


async def run_trace(address: str, db: Session, max_hops: int = 3) -> dict:
    tracer = FundTracer(db, max_hops)
    return await tracer.trace_forward(address)
