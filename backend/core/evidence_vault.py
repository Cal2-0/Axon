"""
AXON Evidence Vault — Immutable Raw Provider Storage, Merkle Roots & Ed25519 Signatures.

Uses PyCryptodome (`Crypto.PublicKey.ECC` / `Crypto.Signature.eddsa`) for Ed25519
signing and verification without external binary dependencies.
"""
import hashlib
import json
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa
from sqlalchemy.orm import Session

from database.models import EvidenceObject

logger = logging.getLogger("axon.evidence_vault")

_DEFAULT_KEY_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".axon_signing_key.pem"
)


def canonical_json(obj: Any) -> str:
    """Deterministic canonical JSON serialization (sorted keys, compact separators)."""
    return json.dumps(obj, sort_keys=True, default=str, separators=(",", ":"))


def sha256_canonical(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def record_evidence(
    db: Session,
    *,
    scan_id: Optional[str],
    provider: str,
    endpoint: str,
    request_params: Dict[str, Any],
    raw_payload: Any,
) -> EvidenceObject:
    """Persist an upstream provider response with SHA-256 integrity hash."""
    ev_id = f"ev_{uuid.uuid4().hex[:16]}"
    req_hash = sha256_canonical(request_params or {})
    resp_hash = sha256_canonical(raw_payload)

    ev = EvidenceObject(
        id=ev_id,
        scan_id=scan_id,
        provider=provider,
        endpoint=endpoint,
        request_hash=req_hash,
        response_sha256=resp_hash,
        raw_payload=raw_payload if isinstance(raw_payload, (dict, list)) else {"raw": str(raw_payload)},
        fetched_at=time.time(),
    )
    db.add(ev)
    db.commit()
    return ev


def compute_merkle_root(hashes: List[str]) -> str:
    """Compute a SHA-256 binary Merkle root over hex digest strings."""
    if not hashes:
        return hashlib.sha256(b"").hexdigest()

    layer = sorted(hashes)
    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer.append(layer[-1])
        next_layer: List[str] = []
        for i in range(0, len(layer), 2):
            combined = (layer[i] + layer[i + 1]).encode("utf-8")
            next_layer.append(hashlib.sha256(combined).hexdigest())
        layer = next_layer
    return layer[0]


def compute_merkle_proof(hashes: List[str], target_hash: str) -> Optional[List[Dict[str, str]]]:
    """Compute sibling proof steps proving `target_hash` belongs to `compute_merkle_root(hashes)`."""
    if not hashes or target_hash not in hashes:
        return None
    layer = sorted(hashes)
    idx = layer.index(target_hash)
    proof: List[Dict[str, str]] = []
    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer.append(layer[-1])
        is_right = (idx % 2) == 1
        sibling_idx = idx - 1 if is_right else idx + 1
        proof.append({"position": "left" if is_right else "right", "hash": layer[sibling_idx]})
        next_layer: List[str] = []
        for i in range(0, len(layer), 2):
            next_layer.append(hashlib.sha256((layer[i] + layer[i + 1]).encode("utf-8")).hexdigest())
        layer = next_layer
        idx //= 2
    return proof


def verify_merkle_proof(target_hash: str, proof: List[Dict[str, str]], root: str) -> bool:
    """Verify a Merkle inclusion proof independently."""
    cur = target_hash
    for step in proof:
        sib = step.get("hash", "")
        combined = (sib + cur) if step.get("position") == "left" else (cur + sib)
        cur = hashlib.sha256(combined.encode("utf-8")).hexdigest()
    return cur == root


def _load_or_create_ed25519_key() -> ECC.EccKey:
    """Load Ed25519 signing key from AXON_ED25519_PRIVATE_KEY env or local key file."""
    env_pem = os.getenv("AXON_ED25519_PRIVATE_KEY", "").strip()
    if env_pem:
        return ECC.import_key(env_pem)

    key_path = os.getenv("AXON_ED25519_KEY_PATH", _DEFAULT_KEY_FILE)
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            return ECC.import_key(f.read())

    key = ECC.generate(curve="Ed25519")
    try:
        with open(key_path, "w", encoding="utf-8") as f:
            f.write(key.export_key(format="PEM"))
    except OSError as exc:
        logger.warning("Could not persist generated Ed25519 key to %s: %s", key_path, exc)
    return key


def sign_report_hash(report_hash: str) -> Dict[str, str]:
    """Sign a 64-char SHA-256 report hash with AXON's Ed25519 key."""
    key = _load_or_create_ed25519_key()
    signer = eddsa.new(key, "rfc8032")
    sig_bytes = signer.sign(report_hash.encode("utf-8"))
    pub_der = key.public_key().export_key(format="DER")
    key_id = hashlib.sha256(pub_der).hexdigest()[:16]
    return {
        "algorithm": "Ed25519",
        "key_id": key_id,
        "public_key_hex": pub_der.hex(),
        "signature_hex": sig_bytes.hex(),
    }


def verify_report_signature(report_hash: str, signature_hex: str, public_key_hex: str) -> bool:
    """Verify an Ed25519 report signature against its SHA-256 hash and public key."""
    try:
        pub_key = ECC.import_key(bytes.fromhex(public_key_hex))
        verifier = eddsa.new(pub_key, "rfc8032")
        verifier.verify(report_hash.encode("utf-8"), bytes.fromhex(signature_hex))
        return True
    except (ValueError, TypeError):
        return False
