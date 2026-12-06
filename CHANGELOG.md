# AXON Changelog

## v3.0-alpha (2026-12-06)
- **Honesty & Docs:** Added `docs/METHODOLOGY.md`, `docs/LIMITATIONS.md`, `CHANGELOG.md`; renamed `_simulate_slither_analysis` to `regex_pattern_checks`; corrected Threat DB counts in `README.md`.
- **Provider Adapter Layer (`backend/providers/`):** Added `ChainDataProvider` interface, `BitqueryProvider` (`BITQUERY_API_KEY`), and `xAI` Grok fallback (`XAI_API_KEY`) in `ai_analyst.py` + `/health/apis`.
- **Unified Transfer & Taint Engine (`backend/core/taint.py`):** Added `NormalizedTransfer`, `Poison`, `Haircut`, and `FIFO` taint engines with conservation guarantees and `POST /scan/trace/taint`.
- **Evidence Vault, Ed25519 Signing & Audit Chain (`backend/core/evidence_vault.py`, `backend/core/audit.py`):** Added immutable `EvidenceObject` persistence, Merkle root calculation, Ed25519 report signing + verification, and hash-chained `AuditLog` middleware.
- **Async Scan Jobs & SSE (`backend/core/scan_jobs.py`):** Added `POST /scan/jobs`, `GET /scan/jobs/{job_id}/events` (SSE), `DELETE /scan/jobs/{job_id}` cancellation, and live frontend progress bar.
- **DevOps:** Added `infra/docker-compose.yml` (FastAPI, Postgres/Timescale, Redis, MinIO, Frontend).

## v2.1 (2026-12-06)
- Extracted `backend/core/` (`config`, `address_utils`, `http_client`, `pricing`, `scoring`).
- Fixed ERC-20 vs native ETH math in `wallet_scorer.py`, Base58 case preservation across BTC/SOL/TRON, Tron `41...` hex normalization, `AXON_DEMO_MODE` gating, ReportLab XML escaping, and router N+1/Postgres JSON cast bugs.
- Re-enabled ESLint (`0` errors), added route-level `React.lazy` code splitting and Vite vendor chunks (reducing entry bundle from 1,007 kB to 19.45 kB).
- Added offline `pytest` suite (`tests/`).
