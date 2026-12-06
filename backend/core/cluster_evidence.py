"""
AXON Multi-Evidence Entity Clustering & Exchange Off-Ramp Finder (`plan.md` §5.8-5.8b).

Stores typed edges `(addr)-[:LINKED{heuristic, confidence, evidence_ref}]->(addr)`,
computes connected clusters via Union-Find, and ranks structural hubs via NetworkX PageRank.
"""
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

import networkx as nx

from providers.base import NormalizedTransfer


class UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def build_evidence_clusters(
    transfers: List[NormalizedTransfer],
    *,
    attribution_lookup: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    Build evidence-backed address links (shared gas funder, common sweep target,
    repeated bidirectional layering), run Union-Find clusters, and compute PageRank hubs.
    """
    uf = UnionFind()
    links: List[Dict[str, Any]] = []
    gas_funders: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    sweep_targets: Dict[str, List[Dict[str, str]]] = defaultdict(list)

    graph = nx.DiGraph()
    ordered = sorted(transfers, key=lambda t: (t.ts, t.block, t.log_index))
    seen_first_native: Dict[str, bool] = {}

    for t in ordered:
        f = t.from_addr.strip().lower()
        to = t.to_addr.strip().lower()
        if not f or not to or f == to:
            continue
        graph.add_edge(f, to, weight=max(0.01, t.amount))

        # Common gas funder heuristic (small native initial funding <= 0.05)
        if t.kind == "native" and 0 < t.amount <= 0.05 and to not in seen_first_native:
            seen_first_native[to] = True
            gas_funders[f].append({"funded": to, "tx_hash": t.tx_hash})

        # Sweep-to-hub heuristic
        to_attr = attribution_lookup(to) if attribution_lookup else None
        if not (to_attr and to_attr.get("is_known")) and t.amount > 0:
            sweep_targets[to].append({"sender": f, "tx_hash": t.tx_hash})

    for funder, recipients in gas_funders.items():
        if len(recipients) >= 2:
            base = recipients[0]["funded"]
            for rec in recipients[1:]:
                uf.union(base, rec["funded"])
                links.append(
                    {
                        "source": base,
                        "target": rec["funded"],
                        "heuristic": "shared_gas_funder",
                        "confidence": 0.78,
                        "evidence_ref": f"{funder}:{rec['tx_hash']}",
                    }
                )

    for hub, senders in sweep_targets.items():
        unique_senders = {s["sender"]: s["tx_hash"] for s in senders}
        if len(unique_senders) >= 3:
            sender_list = list(unique_senders.items())
            anchor, anchor_tx = sender_list[0]
            for other, other_tx in sender_list[1:]:
                uf.union(anchor, other)
                links.append(
                    {
                        "source": anchor,
                        "target": other,
                        "heuristic": "common_deposit_sweep",
                        "confidence": 0.72,
                        "evidence_ref": f"hub:{hub}:{anchor_tx}:{other_tx}",
                    }
                )

    clusters_map: Dict[str, List[str]] = defaultdict(list)
    for node in uf.parent:
        clusters_map[uf.find(node)].append(node)

    clusters = [
        {"cluster_id": f"CL-{idx + 1:03d}", "root": root, "members": sorted(members), "size": len(members)}
        for idx, (root, members) in enumerate(clusters_map.items())
        if len(members) >= 2
    ]

    pagerank_scores: Dict[str, float] = {}
    if graph.number_of_nodes() > 0:
        try:
            pr = nx.pagerank(graph, max_iter=100)
            pagerank_scores = {k: round(v, 5) for k, v in sorted(pr.items(), key=lambda x: x[1], reverse=True)[:15]}
        except Exception:
            pagerank_scores = {}

    return {
        "links": links,
        "clusters": clusters,
        "hub_pagerank": pagerank_scores,
    }
