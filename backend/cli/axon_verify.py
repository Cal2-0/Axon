"""
AXON Standalone Verifier CLI (`axon-verify`, `plan.md` §9.3).

Verifies report JSON payloads or VerificationReport IDs against an AXON server
and checks Merkle inclusion + Ed25519 signature integrity.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import httpx


def compute_canonical_report_hash(payload: dict) -> str:
    clean = {k: v for k, v in payload.items() if k != "report_metadata"}
    canonical = json.dumps(clean, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify AXON forensic report authenticity and integrity")
    parser.add_argument("target", help="Report ID (AXON-W-...) or path to exported JSON report")
    parser.add_argument("--server", default="http://127.0.0.1:8001", help="AXON API server URL")
    args = parser.parse_args()

    target = args.target
    path = Path(target)
    if path.exists() and path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("report_metadata") or {}
        rep_id = meta.get("report_id")
        local_hash = compute_canonical_report_hash(data)
        print(f"File SHA-256 canonical hash : {local_hash}")
        if not rep_id:
            print("WARNING: No report_metadata.report_id in JSON file.")
            return 1
        resp = httpx.post(
            f"{args.server.rstrip('/')}/verify/check",
            json={"report_id": rep_id, "submitted_hash": local_hash},
            timeout=10.0,
        )
    else:
        resp = httpx.get(f"{args.server.rstrip('/')}/verify/{target}", timeout=10.0)

    if resp.status_code != 200:
        print(f"VERIFICATION FAILED ({resp.status_code}): {resp.text}")
        return 2

    out = resp.json()
    print(json.dumps(out, indent=2))
    status = out.get("integrity_status") or out.get("status")
    return 0 if status in ("VERIFIED", "RECORD_FOUND") else 3


if __name__ == "__main__":
    sys.exit(main())
