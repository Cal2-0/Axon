"""
AXON Watchlists & Alert Rules Router (`plan.md` §8.2).
"""
import time
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.auth import ActorContext, get_current_actor
from core.evidence_vault import sha256_canonical
from core.http_client import http_manager
from database.db import get_db
from database.models import WatchlistAlert, WatchlistRule
from modules.intel_lookup import lookup_attribution
from providers.etherscan_provider import EtherscanProvider

router = APIRouter(prefix="/watchlists", tags=["Watchlists & Alerts"])


class CreateWatchlistRequest(BaseModel):
    address: str
    chain: str = "ETH"
    label: str = ""
    rule_type: str = "outgoing_tx"  # outgoing_tx | large_value | exchange_mixer | sanctioned
    threshold_usd: float = 1000.0
    webhook_url: str = ""


@router.get("")
def list_watchlists(actor: ActorContext = Depends(get_current_actor), db: Session = Depends(get_db)):
    rows = (
        db.query(WatchlistRule)
        .filter(WatchlistRule.org_id == actor.org_id)
        .order_by(WatchlistRule.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "address": r.address,
            "chain": r.chain,
            "label": r.label,
            "rule_type": r.rule_type,
            "threshold_usd": r.threshold_usd,
            "is_active": r.is_active,
            "created_by": r.created_by,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.post("")
def create_watchlist(
    req: CreateWatchlistRequest,
    actor: ActorContext = Depends(get_current_actor),
    db: Session = Depends(get_db),
):
    rule = WatchlistRule(
        id=f"wl_{uuid.uuid4().hex[:12]}",
        org_id=actor.org_id,
        address=req.address.strip(),
        chain=req.chain.upper(),
        label=req.label.strip() or req.address[:12],
        rule_type=req.rule_type,
        threshold_usd=req.threshold_usd,
        webhook_url=req.webhook_url.strip(),
        is_active=True,
        created_by=actor.email,
        created_at=time.time(),
    )
    db.add(rule)
    db.commit()
    return {"id": rule.id, "address": rule.address, "chain": rule.chain, "rule_type": rule.rule_type, "status": "active"}


@router.delete("/{rule_id}")
def delete_watchlist(rule_id: str, actor: ActorContext = Depends(get_current_actor), db: Session = Depends(get_db)):
    rule = db.query(WatchlistRule).filter(WatchlistRule.id == rule_id, WatchlistRule.org_id == actor.org_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Watchlist rule not found")
    db.delete(rule)
    db.commit()
    return {"status": "deleted", "id": rule_id}


@router.post("/{rule_id}/evaluate")
async def evaluate_watchlist_rule(rule_id: str, actor: ActorContext = Depends(get_current_actor), db: Session = Depends(get_db)):
    """Evaluate recent transfers on-chain for a watchlist rule and emit evidence-hashed alerts."""
    rule = db.query(WatchlistRule).filter(WatchlistRule.id == rule_id, WatchlistRule.org_id == actor.org_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Watchlist rule not found")

    eth = EtherscanProvider()
    transfers = await eth.get_transfers(rule.address, chain=rule.chain, limit=25, include_internal=True)
    created_alerts: List[dict] = []

    target = rule.address.strip().lower()
    for tx in transfers:
        triggered = False
        reason = ""
        if rule.rule_type == "outgoing_tx" and tx.from_addr.lower() == target:
            triggered = True
            reason = f"Outgoing {tx.amount:.4f} {tx.asset} -> {tx.to_addr[:12]}..."
        elif rule.rule_type in ("exchange_mixer", "sanctioned"):
            cp = tx.to_addr if tx.from_addr.lower() == target else tx.from_addr
            attr = lookup_attribution(db, cp)
            if attr.get("is_known") and (rule.rule_type == "exchange_mixer" or "sanction" in str(attr.get("type", "")).lower()):
                triggered = True
                reason = f"Counterparty match: {attr.get('name')} ({attr.get('type')})"

        if not triggered:
            continue

        # Dedup per rule + tx_hash
        existing = (
            db.query(WatchlistAlert)
            .filter(WatchlistAlert.rule_id == rule.id, WatchlistAlert.tx_hash == tx.tx_hash)
            .first()
        )
        if existing:
            continue

        detail = {"from": tx.from_addr, "to": tx.to_addr, "asset": tx.asset, "amount": tx.amount, "ts": tx.ts}
        ev_hash = sha256_canonical({"rule_id": rule.id, "tx_hash": tx.tx_hash, **detail})
        alert = WatchlistAlert(
            id=f"al_{uuid.uuid4().hex[:12]}",
            rule_id=rule.id,
            org_id=actor.org_id,
            address=rule.address,
            chain=rule.chain,
            tx_hash=tx.tx_hash,
            severity="CRITICAL" if rule.rule_type == "sanctioned" else "HIGH",
            summary=reason,
            detail=detail,
            evidence_hash=ev_hash,
            acknowledged=False,
            created_at=time.time(),
        )
        db.add(alert)
        created_alerts.append({"id": alert.id, "tx_hash": alert.tx_hash, "summary": reason, "evidence_hash": ev_hash})

        if rule.webhook_url:
            try:
                await http_manager.post_json(
                    rule.webhook_url,
                    provider="default",
                    json_body={"event": "axon_watchlist_alert", "rule_id": rule.id, "address": rule.address, "summary": reason, "tx_hash": tx.tx_hash, "evidence_hash": ev_hash},
                    timeout=5.0,
                    retries=0,
                )
            except Exception:
                pass

    db.commit()
    return {"rule_id": rule.id, "checked_transfers": len(transfers), "new_alerts": created_alerts}


@router.get("/alerts")
def list_alerts(actor: ActorContext = Depends(get_current_actor), db: Session = Depends(get_db)):
    rows = (
        db.query(WatchlistAlert)
        .filter(WatchlistAlert.org_id == actor.org_id)
        .order_by(WatchlistAlert.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": a.id,
            "rule_id": a.rule_id,
            "address": a.address,
            "chain": a.chain,
            "tx_hash": a.tx_hash,
            "severity": a.severity,
            "summary": a.summary,
            "evidence_hash": a.evidence_hash,
            "acknowledged": a.acknowledged,
            "created_at": a.created_at,
        }
        for a in rows
    ]


@router.post("/alerts/{alert_id}/ack")
def acknowledge_alert(alert_id: str, actor: ActorContext = Depends(get_current_actor), db: Session = Depends(get_db)):
    alert = db.query(WatchlistAlert).filter(WatchlistAlert.id == alert_id, WatchlistAlert.org_id == actor.org_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.acknowledged = True
    db.commit()
    return {"status": "acknowledged", "id": alert_id}
