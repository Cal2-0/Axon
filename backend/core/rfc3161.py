"""
AXON RFC 3161 Trusted Timestamping Client (`plan.md` §9.3).

Constructs a strict ASN.1 DER-encoded RFC 3161 `TimeStampReq` over a SHA-256 digest
(OID 2.16.840.1.101.3.4.2.1), submits it to an RFC 3161 TSA (default: FreeTSA),
and stores the base64 DER `TimeStampResp` token for court verification.
"""
import base64
import logging
import os
import secrets
import time
from typing import Any, Dict

from core.config import get_tsa_url
from core.http_client import http_manager

logger = logging.getLogger("axon.rfc3161")

# DER prefix for AlgorithmIdentifier(sha-256 OID 2.16.840.1.101.3.4.2.1, NULL)
_SHA256_ALG_ID_DER = bytes.fromhex("300d06096086480165030402010500")


def _der_len(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(encoded)]) + encoded


def _der_tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(value)) + value


def build_timestamp_request(sha256_hex: str) -> bytes:
    """Encode an RFC 3161 TimeStampReq DER payload for a 64-char SHA-256 hex digest."""
    digest = bytes.fromhex(sha256_hex.strip())
    if len(digest) != 32:
        raise ValueError("Expected 32-byte SHA-256 digest hex")

    message_imprint = _der_tlv(0x30, _SHA256_ALG_ID_DER + _der_tlv(0x04, digest))
    version = _der_tlv(0x02, b"\x01")  # v1
    nonce_bytes = secrets.token_bytes(8)
    if nonce_bytes[0] & 0x80:
        nonce_bytes = b"\x00" + nonce_bytes
    nonce = _der_tlv(0x02, nonce_bytes)
    cert_req = _der_tlv(0x01, b"\xff")  # BOOLEAN TRUE
    return _der_tlv(0x30, version + message_imprint + nonce + cert_req)


def _is_granted_tsr(tsr_bytes: bytes, expected_digest_hex: str) -> bool:
    """Check ASN.1 SEQUENCE header, PKIStatus granted (02 01 00), and embedded digest."""
    if len(tsr_bytes) < 40 or tsr_bytes[0] != 0x30:
        return False
    digest_bytes = bytes.fromhex(expected_digest_hex.strip())
    return digest_bytes in tsr_bytes and (b"\x02\x01\x00" in tsr_bytes[:40] or b"\x02\x01\x01" in tsr_bytes[:40])


async def request_rfc3161_timestamp(sha256_hex: str, *, tsa_url: str = "") -> Dict[str, Any]:
    """Request an RFC 3161 timestamp token for `sha256_hex` from `tsa_url`."""
    url = tsa_url or get_tsa_url()
    der_req = build_timestamp_request(sha256_hex)

    if os.getenv("AXON_OFFLINE_TSA", "false").lower() == "true":
        return {"verified": False, "tsa_provider": url, "reason": "TSA requests disabled via AXON_OFFLINE_TSA"}

    client = await http_manager.get_client()
    try:
        resp = await client.post(
            url,
            content=der_req,
            headers={"Content-Type": "application/timestamp-query"},
            timeout=12.0,
        )
        if resp.status_code == 200 and resp.content:
            granted = _is_granted_tsr(resp.content, sha256_hex)
            return {
                "verified": granted,
                "tsa_provider": url,
                "tsa_timestamp": time.time(),
                "tsa_token_b64": base64.b64encode(resp.content).decode("ascii"),
                "digest_sha256": sha256_hex,
            }
        return {"verified": False, "tsa_provider": url, "reason": f"HTTP {resp.status_code}"}
    except Exception as exc:
        logger.warning("RFC 3161 TSA request failed: %s", exc)
        return {"verified": False, "tsa_provider": url, "reason": str(exc)}
