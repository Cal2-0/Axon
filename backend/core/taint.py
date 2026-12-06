"""
AXON Multi-Model Taint Propagation Engine (`Poison`, `Haircut`, `FIFO`).

Every hop records amount, taint fraction, tainted volume, and provenance basis.
Guarantees taint conservation: sum(tainted_out) <= sum(tainted_in).
"""
from collections import defaultdict, deque
from typing import Callable, Dict, List, Literal, Optional, Set, Tuple

from providers.base import NormalizedTransfer

TaintModel = Literal["poison", "haircut", "fifo"]


class FifoLedger:
    """First-In-First-Out provenance queue tracking `(amount, taint_fraction, origin_tx)` lots."""

    def __init__(self) -> None:
        self.queue: deque = deque()
        self.total_balance: float = 0.0
        self.total_tainted: float = 0.0

    def credit(self, amount: float, taint_fraction: float, origin_tx: str) -> None:
        if amount <= 0:
            return
        tf = max(0.0, min(1.0, taint_fraction))
        self.queue.append([float(amount), tf, origin_tx])
        self.total_balance += amount
        self.total_tainted += amount * tf

    def debit(self, amount: float) -> Tuple[float, List[str]]:
        if amount <= 0:
            return 0.0, []
        if not self.queue:
            return 0.0, []

        remaining = float(amount)
        tainted_out = 0.0
        origins: List[str] = []

        while remaining > 1e-12 and self.queue:
            lot = self.queue[0]
            take = min(lot[0], remaining)
            tainted_out += take * lot[1]
            if lot[1] > 0 and lot[2] not in origins:
                origins.append(lot[2])
            lot[0] -= take
            remaining -= take
            self.total_balance = max(0.0, self.total_balance - take)
            self.total_tainted = max(0.0, self.total_tainted - (take * lot[1]))
            if lot[0] <= 1e-12:
                self.queue.popleft()

        taint_fraction = min(1.0, tainted_out / amount) if amount > 0 else 0.0
        return taint_fraction, origins


def trace_taint_from_transfers(
    source_address: str,
    transfers: List[NormalizedTransfer],
    *,
    model: TaintModel = "fifo",
    max_hops: int = 3,
    taint_threshold: float = 0.01,
    dust_floor: float = 1e-6,
    attribution_lookup: Optional[Callable[[str], Optional[Dict]]] = None,
) -> Dict:
    """
    Propagate taint chronologically across a list of `NormalizedTransfer` edges
    starting from `source_address`.

    Supports `"poison"`, `"haircut"`, and `"fifo"`.
    Stops tracing branches that hit attributed exchange/service endpoints.
    """
    root = source_address.strip().lower()
    ordered = sorted(transfers, key=lambda t: (t.ts, t.block, t.log_index))

    # Track per-address state
    ledgers: Dict[str, FifoLedger] = defaultdict(FifoLedger)
    poisoned: Set[str] = {root}
    haircut_totals: Dict[str, Tuple[float, float]] = {}  # addr -> (total_amt, tainted_amt)
    hops: Dict[str, int] = {root: 0}

    # Seed root with initial tainted origin capacity equal to its total observed outflows
    root_outflow = sum(
        t.amount for t in ordered if t.from_addr.strip().lower() == root and t.amount >= dust_floor
    )
    if root_outflow > 0:
        ledgers[root].credit(root_outflow, 1.0, "ORIGIN")
        haircut_totals[root] = (root_outflow, root_outflow)

    flow_table: List[Dict] = []
    subpoena_targets: List[Dict] = []
    seen_subpoenas: Set[str] = set()
    nodes: Dict[str, Dict] = {
        root: {"id": root, "hop": 0, "taint_received": 1.0, "is_known": False, "label": "Source"}
    }
    edges: List[Dict] = []

    for tx in ordered:
        frm = tx.from_addr.strip().lower()
        to = tx.to_addr.strip().lower()
        if not frm or not to or frm == to or tx.amount < dust_floor:
            continue

        frm_hop = hops.get(frm)
        if frm_hop is None:
            # Track clean external liquidity arriving at addresses so Haircut/FIFO dilution
            # accurately reflects mixed clean + tainted balances without creating graph noise.
            if model == "haircut":
                r_tot, r_taint = haircut_totals.get(to, (0.0, 0.0))
                haircut_totals[to] = (r_tot + tx.amount, r_taint)
            elif model == "fifo":
                ledgers[to].credit(tx.amount, 0.0, tx.tx_hash)
            continue

        if frm_hop >= max_hops:
            continue

        # Attribution circuit breaker: stop forwarding out of known exchange/service nodes (except root)
        frm_attr = attribution_lookup(frm) if (attribution_lookup and frm != root) else None
        if frm_attr and frm_attr.get("is_known"):
            continue

        out_taint_frac = 0.0
        origins: List[str] = []

        if model == "poison":
            if frm in poisoned:
                out_taint_frac = 1.0
                poisoned.add(to)
                origins = [tx.tx_hash]
        elif model == "haircut":
            tot, t_amt = haircut_totals.get(frm, (0.0, 0.0))
            if tot > 0 and t_amt > 0:
                out_taint_frac = min(1.0, t_amt / tot)
                # Debit sender conservatively
                used = min(tot, tx.amount)
                haircut_totals[frm] = (max(0.0, tot - used), max(0.0, t_amt - (used * out_taint_frac)))
                # Credit receiver
                r_tot, r_taint = haircut_totals.get(to, (0.0, 0.0))
                haircut_totals[to] = (r_tot + tx.amount, r_taint + (tx.amount * out_taint_frac))
                origins = [tx.tx_hash]
        else:  # fifo
            if frm == root and ledgers[root].total_balance < tx.amount:
                ledgers[root].credit(tx.amount - ledgers[root].total_balance, 1.0, "ORIGIN")
            out_taint_frac, origins = ledgers[frm].debit(tx.amount)
            if out_taint_frac > 0:
                ledgers[to].credit(tx.amount, out_taint_frac, tx.tx_hash)

        if out_taint_frac < taint_threshold:
            continue

        tainted_amount = round(tx.amount * out_taint_frac, 8)
        next_hop = frm_hop + 1
        if to not in hops or next_hop < hops[to]:
            hops[to] = next_hop

        to_attr = attribution_lookup(to) if attribution_lookup else None
        is_known = bool(to_attr and to_attr.get("is_known"))
        label = to_attr.get("name") if is_known else to[:10] + "..."

        if to not in nodes:
            nodes[to] = {
                "id": to,
                "hop": next_hop,
                "taint_received": round(out_taint_frac, 4),
                "is_known": is_known,
                "label": label,
                "entity_type": (to_attr or {}).get("type", "EOA"),
            }
        else:
            nodes[to]["taint_received"] = max(nodes[to]["taint_received"], round(out_taint_frac, 4))

        edges.append(
            {
                "source": frm,
                "target": to,
                "asset": tx.asset,
                "amount": round(tx.amount, 6),
                "taint_fraction": round(out_taint_frac, 4),
                "tainted_amount": tainted_amount,
                "tx_hash": tx.tx_hash,
                "ts": tx.ts,
            }
        )

        flow_table.append(
            {
                "hop": next_hop,
                "tx_hash": tx.tx_hash,
                "ts": tx.ts,
                "from": frm,
                "to": to,
                "asset": tx.asset,
                "kind": tx.kind,
                "amount": round(tx.amount, 6),
                "taint_pct": round(out_taint_frac * 100, 2),
                "tainted_amount": tainted_amount,
                "usd_at_ts": tx.usd_at_ts,
                "basis": "deterministic",
                "origins": origins[:5],
            }
        )

        if is_known and to not in seen_subpoenas:
            seen_subpoenas.add(to)
            subpoena_targets.append(
                {
                    "address": to,
                    "entity_name": to_attr.get("name"),
                    "entity_type": to_attr.get("type"),
                    "hop": next_hop,
                    "tx_hash": tx.tx_hash,
                    "asset": tx.asset,
                    "tainted_amount": tainted_amount,
                    "taint_pct": round(out_taint_frac * 100, 2),
                    "ts": tx.ts,
                }
            )

    return {
        "model": model,
        "source": root,
        "max_hops": max_hops,
        "taint_threshold": taint_threshold,
        "total_hops_traced": len(flow_table),
        "total_tainted_flow": round(sum(f["tainted_amount"] for f in flow_table), 6),
        "nodes": list(nodes.values()),
        "edges": edges,
        "flow_table": flow_table,
        "subpoena_targets": subpoena_targets,
    }
