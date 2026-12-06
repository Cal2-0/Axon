"""
Axon Backend — Cryptographic Report Verification Router
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.bsa63 import generate_bsa63_certificate_pdf
from core.evidence_vault import compute_merkle_proof, compute_merkle_root, verify_report_signature
from core.rfc3161 import request_rfc3161_timestamp
from core.scoring import compute_report_hash
from database.db import get_db
from database.models import EvidenceObject, InvestigationLog, VerificationReport

router = APIRouter(prefix="/verify", tags=["Verify"])


class VerifyPayloadRequest(BaseModel):
    report_id: str
    payload: Optional[Dict[str, Any]] = None
    submitted_hash: Optional[str] = None


@router.get("/{report_id}")
async def verify_report(report_id: str, db: Session = Depends(get_db)):
    """
    Retrieve the authentic SHA-256 hash and perform self-integrity verification
    against the stored InvestigationLog payload when present.
    """
    rep = db.query(VerificationReport).filter(VerificationReport.report_id == report_id).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Report ID not found in verification database")

    inv_log = (
        db.query(InvestigationLog)
        .filter(
            InvestigationLog.entity_address.ilike(rep.entity_address),
            InvestigationLog.entity_type == rep.entity_type,
            InvestigationLog.scan_depth == rep.scan_depth,
        )
        .order_by(InvestigationLog.scan_timestamp.desc())
        .first()
    )

    integrity_status = "RECORD_FOUND"
    recomputed_hash = None
    signature_valid = None
    merkle_root = None
    diagnostic = None

    if inv_log and isinstance(inv_log.raw_data, dict):
        meta = inv_log.raw_data.get("report_metadata") or {}
        merkle_root = meta.get("merkle_root")
        sig = meta.get("signature")
        if isinstance(sig, dict) and sig.get("signature_hex") and sig.get("public_key_hex"):
            signature_valid = verify_report_signature(rep.report_hash, sig["signature_hex"], sig["public_key_hex"])

        payload_without_meta = {k: v for k, v in inv_log.raw_data.items() if k != "report_metadata"}
        recomputed_hash = compute_report_hash(payload_without_meta)
        if recomputed_hash == rep.report_hash and signature_valid is not False:
            integrity_status = "VERIFIED"
        else:
            integrity_status = "MISMATCH"
            diagnostic = {
                "reason": f"Stored hash ({rep.report_hash[:12]}...) != recomputed hash ({recomputed_hash[:12]}...)",
                "possible_causes": [
                    "Report re-exported after schema update",
                    "Payload re-serialized with different key ordering",
                    "Stored JSON payload modified after original scan",
                ],
                "recommended_action": "Re-fetch original report; if mismatch persists, escalate as possible tampering.",
            }

    return {
        "status": "success",
        "integrity_status": integrity_status,
        "report_id": rep.report_id,
        "authentic_hash": rep.report_hash,
        "recomputed_hash": recomputed_hash,
        "merkle_root": merkle_root or rep.merkle_root,
        "signature_valid": signature_valid,
        "tsa_provider": rep.tsa_provider,
        "tsa_timestamp": rep.tsa_timestamp,
        "tsa_attached": bool(rep.tsa_token),
        "diagnostic": diagnostic,
        "scan_timestamp": rep.scan_timestamp,
        "entity_address": rep.entity_address,
        "entity_type": rep.entity_type,
        "risk_score": rep.risk_score,
        "scan_depth": rep.scan_depth,
    }


@router.post("/{report_id}/timestamp")
async def timestamp_report(report_id: str, db: Session = Depends(get_db)):
    """Attach an RFC 3161 trusted timestamp token (FreeTSA / configured TSA) to an immutable VerificationReport."""
    rep = db.query(VerificationReport).filter(VerificationReport.report_id == report_id).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Report ID not found")
    res = await request_rfc3161_timestamp(rep.report_hash)
    if res.get("tsa_token_b64"):
        rep.tsa_token = res["tsa_token_b64"]
        rep.tsa_provider = res["tsa_provider"]
        rep.tsa_timestamp = res["tsa_timestamp"]
        db.commit()
    return {"report_id": rep.report_id, "report_hash": rep.report_hash, **res}


@router.get("/{report_id}/proof/{evidence_id}")
async def get_merkle_inclusion_proof(report_id: str, evidence_id: str, db: Session = Depends(get_db)):
    """Return a SHA-256 Merkle inclusion proof linking an EvidenceObject to a VerificationReport."""
    rep = db.query(VerificationReport).filter(VerificationReport.report_id == report_id).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Report ID not found")
    ev = db.query(EvidenceObject).filter(EvidenceObject.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evidence object not found")
    siblings = db.query(EvidenceObject).filter(EvidenceObject.scan_id == ev.scan_id).all()
    hashes = [s.response_sha256 for s in siblings] or [ev.response_sha256]
    root = compute_merkle_root(hashes)
    proof = compute_merkle_proof(hashes, ev.response_sha256)
    return {
        "report_id": rep.report_id,
        "evidence_id": ev.id,
        "evidence_sha256": ev.response_sha256,
        "merkle_root": root,
        "proof": proof,
    }


@router.get("/{report_id}/bsa63")
async def download_bsa63_certificate(
    report_id: str,
    signer: str = "Authorized Investigating Officer",
    db: Session = Depends(get_db),
):
    """Download pre-populated Bharatiya Sakshya Adhiniyam (BSA), 2023 s.63(4) certificate PDF."""
    rep = db.query(VerificationReport).filter(VerificationReport.report_id == report_id).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Report ID not found")
    inv_log = (
        db.query(InvestigationLog)
        .filter(InvestigationLog.entity_address.ilike(rep.entity_address), InvestigationLog.entity_type == rep.entity_type)
        .order_by(InvestigationLog.scan_timestamp.desc())
        .first()
    )
    meta = (inv_log.raw_data or {}).get("report_metadata", {}) if (inv_log and isinstance(inv_log.raw_data, dict)) else {}
    sig = meta.get("signature") or {}
    pdf_buf = generate_bsa63_certificate_pdf(
        report_id=rep.report_id,
        entity_address=rep.entity_address,
        entity_type=rep.entity_type,
        report_hash=rep.report_hash,
        merkle_root=meta.get("merkle_root") or rep.merkle_root,
        key_id=sig.get("key_id"),
        tsa_provider=rep.tsa_provider,
        tsa_timestamp=rep.tsa_timestamp,
        signer_name=signer,
    )
    return StreamingResponse(
        pdf_buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="BSA63_{rep.report_id}.pdf"'},
    )


@router.post("/check")
async def verify_submitted_payload(req: VerifyPayloadRequest, db: Session = Depends(get_db)):
    """Verify a submitted hash or JSON payload against the immutable VerificationReport record."""
    rep = db.query(VerificationReport).filter(VerificationReport.report_id == req.report_id).first()
    if not rep:
        raise HTTPException(status_code=404, detail="Report ID not found in verification database")

    candidate_hash = req.submitted_hash
    if req.payload is not None:
        clean = {k: v for k, v in req.payload.items() if k != "report_metadata"}
        candidate_hash = compute_report_hash(clean)

    if not candidate_hash:
        raise HTTPException(status_code=400, detail="Provide either submitted_hash or payload to verify")

    matched = candidate_hash.lower() == rep.report_hash.lower()
    return {
        "status": "VERIFIED" if matched else "FAILED",
        "matched": matched,
        "report_id": rep.report_id,
        "authentic_hash": rep.report_hash,
        "submitted_hash": candidate_hash,
        "diagnostic": None
        if matched
        else {
            "reason": "Submitted hash/payload does not match authentic VerificationReport record",
            "possible_causes": [
                "Report re-exported after schema update",
                "Payload re-serialized with different key ordering or formatting",
                "Timestamp or score field mutated",
            ],
            "recommended_action": "Re-fetch original report; if mismatch persists, escalate as possible tampering.",
        },
    }
