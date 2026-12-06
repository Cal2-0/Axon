"""
AXON STIX 2.1 Threat Bundle & Case Evidence ZIP Exporter (`plan.md` §6.3, §10.2).
"""
import io
import json
import time
import uuid
import zipfile
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from database.models import AuditLog, Case, CaseGraph, EvidenceObject, InvestigationLog


def build_stix_bundle(case: Case, logs: List[InvestigationLog]) -> Dict[str, Any]:
    """Build a STIX 2.1 compliant JSON bundle describing case entities and risk indicators."""
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    author_id = f"identity--{uuid.uuid5(uuid.NAMESPACE_DNS, 'axon-forensics.local')}"

    objects: List[Dict[str, Any]] = [
        {
            "type": "identity",
            "spec_version": "2.1",
            "id": author_id,
            "created": now_iso,
            "modified": now_iso,
            "name": "AXON Forensic Intelligence Platform",
            "identity_class": "system",
        }
    ]
    object_refs: List[str] = []

    for log in logs:
        ind_id = f"indicator--{uuid.uuid5(uuid.NAMESPACE_OID, f'{log.entity_address}:{log.id}')}"
        pattern = f"[x-blockchain-address:value = '{log.entity_address}' AND x-blockchain-address:chain = '{log.chain}']"
        objects.append(
            {
                "type": "indicator",
                "spec_version": "2.1",
                "id": ind_id,
                "created": now_iso,
                "modified": now_iso,
                "created_by_ref": author_id,
                "name": f"{log.entity_address} ({log.entity_class or log.entity_type})",
                "description": f"AXON risk score {log.risk_score}/100 ({log.scan_depth})",
                "indicator_types": ["malicious-activity"] if log.risk_score >= 70 else ["anomalous-activity"],
                "pattern": pattern,
                "pattern_type": "stix",
                "valid_from": now_iso,
                "confidence": min(100, max(10, int(log.risk_score or 50))),
            }
        )
        object_refs.append(ind_id)

    objects.append(
        {
            "type": "report",
            "spec_version": "2.1",
            "id": f"report--{uuid.uuid5(uuid.NAMESPACE_OID, f'case-{case.id}')}",
            "created": now_iso,
            "modified": now_iso,
            "created_by_ref": author_id,
            "name": f"{case.case_number or f'CASE-{case.id}'}: {case.title}",
            "description": case.description or "AXON Forensic Case Export",
            "published": now_iso,
            "report_types": ["threat-report"],
            "object_refs": object_refs or [author_id],
        }
    )

    return {"type": "bundle", "id": f"bundle--{uuid.uuid4()}", "objects": objects}


def build_case_evidence_zip(case: Case, db: Session) -> io.BytesIO:
    """Create a ZIP bundle containing case summary, saved graphs, STIX 2.1, evidence hashes, and audit log."""
    logs = db.query(InvestigationLog).filter(InvestigationLog.case_id == case.id).all()
    graphs = db.query(CaseGraph).filter(CaseGraph.case_id == case.id).order_by(CaseGraph.version.desc()).all()
    ev_rows = db.query(EvidenceObject).order_by(EvidenceObject.fetched_at.desc()).limit(200).all()
    audit_rows = db.query(AuditLog).order_by(AuditLog.id.asc()).limit(500).all()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "case_summary.json",
            json.dumps(
                {
                    "id": case.id,
                    "case_number": case.case_number,
                    "title": case.title,
                    "status": case.status,
                    "priority": case.priority,
                    "category": case.category,
                    "entities_count": len(logs),
                    "highest_risk": case.highest_risk,
                    "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
                indent=2,
            ),
        )
        zf.writestr("stix_bundle.json", json.dumps(build_stix_bundle(case, logs), indent=2))
        zf.writestr(
            "saved_graphs.json",
            json.dumps([{"id": g.id, "name": g.name, "version": g.version, "state": g.state_json} for g in graphs], indent=2),
        )
        zf.writestr(
            "evidence_manifest.json",
            json.dumps(
                [
                    {
                        "id": e.id,
                        "provider": e.provider,
                        "endpoint": e.endpoint,
                        "request_hash": e.request_hash,
                        "response_sha256": e.response_sha256,
                        "fetched_at": e.fetched_at,
                    }
                    for e in ev_rows
                ],
                indent=2,
            ),
        )
        zf.writestr(
            "audit_log_chain.json",
            json.dumps(
                [
                    {
                        "id": a.id,
                        "action": a.action,
                        "actor": a.actor,
                        "status_code": a.status_code,
                        "prev_hash": a.prev_hash,
                        "row_hash": a.row_hash,
                        "ts": a.ts,
                    }
                    for a in audit_rows
                ],
                indent=2,
            ),
        )
    buf.seek(0)
    return buf
