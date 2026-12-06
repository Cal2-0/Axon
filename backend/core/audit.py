"""
AXON Hash-Chained Append-Only Audit Log (`plan.md` §4.4).
Each entry chains `row_hash = sha256(prev_hash || canonical_json(row))` so any
tampering or deletion breaks verification.
"""
import hashlib
import threading
import time
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from core.evidence_vault import canonical_json
from database.models import AuditLog

GENESIS_HASH = "0" * 64
_AUDIT_WRITE_LOCK = threading.Lock()


def _compute_row_hash(prev_hash: str, row_payload: Dict[str, Any]) -> str:
    body = f"{prev_hash}|{canonical_json(row_payload)}"
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def append_audit_log(
    db: Session,
    *,
    action: str,
    method: str,
    path: str,
    status_code: int,
    actor: str = "system",
    detail: Optional[Dict[str, Any]] = None,
) -> AuditLog:
    with _AUDIT_WRITE_LOCK:
        latest = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
        prev_hash = latest.row_hash if latest else GENESIS_HASH
        ts = round(time.time(), 6)

        payload = {
            "action": action,
            "method": method,
            "path": path,
            "status_code": status_code,
            "actor": actor,
            "detail": detail or {},
            "ts": ts,
        }
        row_hash = _compute_row_hash(prev_hash, payload)

        entry = AuditLog(
            action=action,
            method=method,
            path=path,
            status_code=status_code,
            actor=actor,
            detail=detail or {},
            prev_hash=prev_hash,
            row_hash=row_hash,
            ts=ts,
        )
        db.add(entry)
        db.commit()
        return entry


def verify_audit_chain(db: Session) -> Dict[str, Any]:
    """Verify the entire AuditLog hash chain from genesis."""
    rows = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    expected_prev = GENESIS_HASH

    for row in rows:
        if row.prev_hash != expected_prev:
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at_id": row.id,
                "reason": "prev_hash chain link broken",
            }
        payload = {
            "action": row.action,
            "method": row.method,
            "path": row.path,
            "status_code": row.status_code,
            "actor": row.actor,
            "detail": row.detail or {},
            "ts": row.ts,
        }
        recomputed = _compute_row_hash(row.prev_hash, payload)
        if recomputed != row.row_hash:
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at_id": row.id,
                "reason": "row_hash mismatch (row mutated)",
            }
        expected_prev = row.row_hash

    return {"valid": True, "checked": len(rows), "head_hash": expected_prev}
