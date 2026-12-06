"""
Axon Backend — Intelligence Routers
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from database.db import get_db
from database.models import CandidateEntity
from modules.intel_lookup import get_wallets, get_exchanges, get_mixers, get_threats, get_stats
from schemas.models import PaginatedWallets, ExchangeWalletModel, KnownMixerModel, ThreatActorModel, IntelStats
from typing import List

router = APIRouter()

@router.get("/wallets", response_model=PaginatedWallets)
def read_wallets(
    q: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    category: str = "",
    threat: str = "",
    db: Session = Depends(get_db)
):
    return get_wallets(db, q, page, limit, category, threat)

@router.get("/exchanges", response_model=List[ExchangeWalletModel])
def read_exchanges(q: str = "", db: Session = Depends(get_db)):
    return get_exchanges(db, q)

@router.get("/mixers", response_model=List[KnownMixerModel])
def read_mixers(q: str = "", db: Session = Depends(get_db)):
    return get_mixers(db, q)

@router.get("/threats", response_model=List[ThreatActorModel])
def read_threats(q: str = "", db: Session = Depends(get_db)):
    return get_threats(db, q)

@router.get("/stats", response_model=IntelStats)
def read_stats(db: Session = Depends(get_db)):
    return get_stats(db)


class ImportLabelsRequest(BaseModel):
    csv_text: str
    source: str = "csv-import"


@router.post("/sync/ofac")
async def sync_ofac_feed(db: Session = Depends(get_db)):
    """Download US Treasury OFAC SDN CSV and extract digital currency addresses into DB."""
    from core.http_client import http_manager
    from core.labels_sync import OFAC_SDN_CSV_URL, parse_ofac_sdn_csv, upsert_label_rows

    client = await http_manager.get_client()
    resp = await client.get(OFAC_SDN_CSV_URL, timeout=20.0)
    if resp.status_code != 200 or not resp.text:
        raise HTTPException(status_code=502, detail=f"OFAC feed fetch failed with status {resp.status_code}")
    rows = parse_ofac_sdn_csv(resp.text)
    summary = upsert_label_rows(db, rows, default_source="OFAC-SDN")
    return {"source": "OFAC-SDN", "parsed_addresses": len(rows), **summary}


@router.post("/import")
def import_threat_csv(req: ImportLabelsRequest, db: Session = Depends(get_db)):
    """Import Reactor / TRM / Maltego / generic threat CSVs into intelligence DB."""
    from core.labels_sync import parse_generic_threat_csv, upsert_label_rows

    rows = parse_generic_threat_csv(req.csv_text)
    if not rows:
        raise HTTPException(status_code=400, detail="No valid rows parsed from CSV")
    summary = upsert_label_rows(db, rows, default_source=req.source)
    return summary


@router.get("/candidates")
def list_label_candidates(status: str = "pending", db: Session = Depends(get_db)):
    """List human-in-the-loop candidate intelligence labels."""
    q = db.query(CandidateEntity)
    if status:
        q = q.filter(CandidateEntity.status == status)
    rows = q.order_by(CandidateEntity.id.desc()).limit(100).all()
    return [
        {
            "id": c.id,
            "address": c.address,
            "label": c.label,
            "category": c.category,
            "source": c.source,
            "confidence": c.confidence,
            "chain": c.chain,
            "status": c.status,
            "promoted_to_db": c.promoted_to_db,
        }
        for c in rows
    ]


@router.post("/candidates/{candidate_id}/approve")
def approve_candidate(candidate_id: int, db: Session = Depends(get_db)):
    """Approve a candidate label and promote it into MaliciousWallet + AttributionRecord."""
    from core.labels_sync import upsert_label_rows

    cand = db.query(CandidateEntity).filter(CandidateEntity.id == candidate_id).first()
    if not cand:
        raise HTTPException(status_code=404, detail="Candidate not found")
    cand.status = "approved"
    cand.promoted_to_db = True
    summary = upsert_label_rows(
        db,
        [{"address": cand.address, "label": cand.label, "category": cand.category, "chain": cand.chain, "source": cand.source, "confidence": cand.confidence}],
        default_source=cand.source,
    )
    return {"status": "approved", "id": cand.id, **summary}


@router.post("/candidates/{candidate_id}/reject")
def reject_candidate(candidate_id: int, db: Session = Depends(get_db)):
    cand = db.query(CandidateEntity).filter(CandidateEntity.id == candidate_id).first()
    if not cand:
        raise HTTPException(status_code=404, detail="Candidate not found")
    cand.status = "rejected"
    db.commit()
    return {"status": "rejected", "id": cand.id}
