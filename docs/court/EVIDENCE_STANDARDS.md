# AXON Evidence Standards & Legal Chain-of-Custody

AXON v3 aligns electronic evidence capture and reporting with:
1. **ISO/IEC 27037 & ISO/IEC 27042**: Immutable capture of raw upstream API responses (`evidence_objects`) before normalization, identified by SHA-256 request & response hashes.
2. **RFC 8785 Canonical JSON & SHA-256 Merkle Trees**: Deterministic serialization (`canonical_json`), per-scan evidence Merkle roots, and per-item inclusion proofs (`GET /verify/{report_id}/proof/{evidence_id}`).
3. **Ed25519 Signatures**: Detached cryptographic signatures over canonical report SHA-256 digests (`key_id` & public key DER embedded cleanly in `report_metadata`).
4. **RFC 3161 Trusted Timestamping**: Standards-compliant DER `TimeStampReq` (`POST /verify/{report_id}/timestamp`) anchored via FreeTSA or commercial TSA.
5. **Bharatiya Sakshya Adhiniyam (BSA), 2023 Section 63(4)**: Auto-populated statutory certificate generator (`GET /verify/{report_id}/bsa63`) containing SHA-256, Merkle root, Ed25519 key ID, and TSA proof. *Always verify final statutory wording with qualified legal counsel prior to court submission.*
