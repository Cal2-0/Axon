"""
Axon Backend — Real Transaction Graph Service
Replaces the old random-address stub: returns cached investigation graph
from DB if available, or runs a real bounded forward trace for EVM addresses.
"""
from typing import Dict
from sqlalchemy.orm import Session

from core.address_utils import truncate_address
from database.models import InvestigationLog
from modules.fund_tracer import run_trace


async def build_graph(address: str, hops: int = 2, db: Session | None = None) -> Dict:
    addr = (address or "").strip()

    if db is not None:
        cached = (
            db.query(InvestigationLog)
            .filter(InvestigationLog.entity_address.ilike(addr))
            .order_by(InvestigationLog.scan_timestamp.desc())
            .first()
        )
        if cached and isinstance(cached.raw_data, dict):
            graph = cached.raw_data.get("graph")
            if isinstance(graph, dict) and graph.get("nodes"):
                return graph

    if db is not None and addr.startswith("0x") and len(addr) == 42:
        trace = await run_trace(addr, db, max_hops=hops)
        nodes = [
            {
                "id": n["id"],
                "label": n.get("name") if n.get("is_known") else truncate_address(n["id"], 6, 4),
                "type": "target" if n["depth"] == 0 else ("exchange" if n.get("is_known") else "default"),
                "risk": 0 if n.get("is_known") else 50,
            }
            for n in trace.get("nodes", [])
        ]
        edges = [
            {
                "source": e["source"],
                "target": e["target"],
                "value": round(int(e.get("value_wei", 0)) / 10**18, 4),
            }
            for e in trace.get("edges", [])
        ]
        return {"nodes": nodes, "edges": edges}

    return {
        "nodes": [{"id": addr, "label": truncate_address(addr, 6, 4), "type": "target", "risk": 0}],
        "edges": [],
    }
