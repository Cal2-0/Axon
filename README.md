# AXON v3.0 — Reproducible Multi-Chain Blockchain Forensics & Evidence Platform

> **Open, auditable, cryptographically verifiable cryptocurrency tracing and investigative case management for cyber-crime units, forensic labs, CERTs, compliance teams, and smart-contract auditors.**

[![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-blue?logo=python)](https://www.python.org/)
[![FastAPI 0.115](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react)](https://react.dev/)
[![PostgreSQL 16 + TimescaleDB](https://img.shields.io/badge/Postgres-16%20%2B%20TimescaleDB-336791?logo=postgresql)](https://www.postgresql.org/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker)](https://docs.docker.com/compose/)

---

## What AXON Does

AXON takes a suspect wallet address, smart contract, or case lead and produces a **reproducible forensic dossier** combining:

1. **Multi-Chain Behavioral Scoring (L1–L5)** across **Ethereum / 7 EVM chains**, **Bitcoin (UTXO)**, **Solana (SPL + ATA owner resolution)**, and **TRON (TRX + TRC-20 USDT + hex/Base58Check normalization)**.
2. **Multi-Model Taint Propagation** (`FIFO`, `Haircut`, and `Poison`) with clean-inflow dilution handling, attribution circuit breaking at known exchanges, and court-ready **Subpoena Off-Ramp Target** tables.
3. **DEX Swap, Cross-Chain Bridge & Stablecoin Freeze Tracing** covering Uniswap V2/V3/Universal Router, 1inch, 0x, CoW, Sushi, PancakeSwap, Curve, Balancer, Wormhole, Stargate/LayerZero, Across, Hop, THORChain, Arbitrum/Optimism/Base portals, plus Tether/Circle blacklist event signatures.
4. **Multi-Layer Smart Contract Inspection (`L0`, `L3`, `L5`, `L6`)** combining Sourcify verification (`L0`), a pure-Python `PUSH1..PUSH32`-aware EVM bytecode disassembler & drainer selector detector (`L3`), GoPlus token security (`L5`), EIP-1967/Beacon proxy storage-slot probing via Alchemy JSON-RPC (`L6`), and static Solidity regex checks — *without claiming external Slither/Mythril binaries ran unless explicitly integrated*.
5. **Wallet Token Approval Risk & Unsigned Revoke Builder**: Scans ERC-20 `Approval` and NFT `ApprovalForAll` logs, scores spender risk, and generates unsigned `approve(spender, 0)` revoke calldata.
6. **Forensic Evidence Vault & Court Integrity**: Captures raw upstream provider payloads (`EvidenceObject`) with canonical SHA-256 digests, builds **Merkle roots & inclusion proofs**, signs reports with **Ed25519**, anchors digests via **RFC 3161 Trusted Timestamping (FreeTSA/custom TSA)**, maintains an append-only **hash-chained `AuditLog`**, and renders **Bharatiya Sakshya Adhiniyam (BSA) 2023 Section 63(4)** certificates, **ReportLab PDFs**, **STIX 2.1 threat bundles**, and **Case Evidence ZIP archives**.
7. **Live SSE Scan Pipeline, Watchlists & Intelligence Feeds**: Streams scan stages over Server-Sent Events (`EventSource`), evaluates on-chain watchlist alert rules with webhook delivery, imports Reactor/TRM/Maltego CSVs, and syncs **US Treasury OFAC SDN** digital-currency lists over `13,518` seeded flagged entities, `31` exchanges, `20` mixers/bridges, and `13` threat actor profiles.

---

## Architecture Overview

```
┌────────────────────────────────────────────────────────────────────────────┐
│ Web Client (React 19, Vite, Tailwind, D3 Graph, Recharts, SSE EventSource) │
└──────────────────────────────────────┬─────────────────────────────────────┘
                                       │ HTTPS / REST / SSE
┌──────────────────────────────────────▼─────────────────────────────────────┐
│ FastAPI API Gateway (AXON v3.0.0)                                          │
│ • Auth: HS256 JWT, OIDC JWKS SSO, Scoped API Keys, RBAC (viewer..admin)    │
│ • Hash-Chained Audit Middleware (_AUDIT_WRITE_LOCK) + slowapi Rate Limits  │
└──────┬──────────────────────────────┬──────────────────────────────────────┘
       │                              │
       ▼                              ▼
┌────────────────────┐     ┌─────────────────────────────────────────────────┐
│ Forensic Engines   │     │ Data, Queue & Vault Layer                       │
│ • L1-L5 Scorers    │     │ • SQLite (local) / PostgreSQL 16 + Alembic (22) │
│ • Taint (FIFO/H/P) │     │ • Redis 7 (SSE job state cache + pub/sub)       │
│ • Swaps & Bridges  │     │ • EvidenceVault (SHA-256 + Merkle + Ed25519)    │
│ • Bytecode L0/3/6  │     │ • RFC 3161 TSA (FreeTSA) + SeaweedFS S3 storage │
│ • 8 Detectors + CL │     └─────────────────────────────────────────────────┘
│ • AI Narrative     │
│   (Analyst Assist) │──► Providers: Etherscan v2, Alchemy, Bitquery v2,
└────────────────────┘    Blockstream, Mempool.space, Helius, TronGrid, GoPlus,
                          DefiLlama, CoinGecko, Frankfurter, Sourcify, Groq
```

---

## Quick Start

### Option A: Local Development (Windows / macOS / Linux)

**Backend:**
```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate  |  Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Add ETHERSCAN_API_KEY, ALCHEMY_API_KEY, GROQ_API_KEY, BITQUERY_API_KEY, etc.
# Local SQLite override if DATABASE_URL points to a remote Postgres:
uvicorn main:app --host 127.0.0.1 --port 8001 --reload
```

**Frontend:**
```bash
cd frontend
npm install
npx vite --host 127.0.0.1 --port 5173
```

Open **http://127.0.0.1:5173/** (UI) and **http://127.0.0.1:8001/docs** (Swagger OpenAPI).

### Option B: Full Docker Stack (PostgreSQL 16 + TimescaleDB + Redis 7 + S3)

```bash
docker compose -f infra/docker-compose.yml up -d --build
# Run Alembic migrations against Postgres (mapped on host 5433 by default):
DATABASE_URL=postgresql://axon:axon_dev_password@127.0.0.1:5433/axon_intel alembic upgrade head
```

---

## Python SDK & Verifier CLI

- **Standalone Verifier CLI (`axon-verify`):**
  ```bash
  python backend/cli/axon_verify.py AXON-W-171892341 --server http://127.0.0.1:8001
  python backend/cli/axon_verify.py path/to/exported-report.json --server http://127.0.0.1:8001
  ```
- **Python SDK (`packages/axon_py/axon_client.py`):**
  ```python
  from packages.axon_py.axon_client import AxonClient

  client = AxonClient("http://127.0.0.1:8001")
  trace = client.trace_taint("0x47666fab8bd0ac7003bce3f5c3585383f09486e2", model="fifo", max_hops=3)
  ```

---

## Verification & Test Coverage

All automated verification checks ran cleanly on commit `14dbcc9` / `v3.0.0`:
- **Backend (`pytest tests -v`):** **25 passed** — covering unit utilities, EVM/BTC/SOL/TRON scorers, 50-parallel `AuditLog` concurrency stress test, Hypothesis property tests (taint conservation & non-negative FIFO balances), Bybit 2025 Lazarus golden-case regression, EVM `PUSH1..PUSH32` bytecode disassembly, Merkle proofs + Ed25519 signing + RFC 3161 DER builder + BSA s.63 PDF + STIX 2.1 + Case ZIP, OFAC SDN parser, JWT/RBAC auth, watchlists, and Bitquery v2 adapter (`live verified`).
- **Frontend:** `npm run lint` (`eslint src`, 0 errors) & `npm run build` (`vite build`, 2,835 modules).
- **Database Migrations:** `alembic upgrade head` verified cleanly on both SQLite and live Docker PostgreSQL 16 (22 tables).

---

## Documentation Index

| Document | Purpose |
|---|---|
| [docs/TECHNICAL_DEEP_DIVE.md](docs/TECHNICAL_DEEP_DIVE.md) | Complete module-by-module engineering reference, external APIs, math/algorithms, schemas & routes |
| [docs/METHODOLOGY.md](docs/METHODOLOGY.md) | Scoring formulas, risk bands, Poison/Haircut/FIFO taint equations & confidence bounds |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Forensic caveats, probabilistic attribution bounds & known false-positive conditions |
| [docs/detectors/DETECTORS.md](docs/detectors/DETECTORS.md) | Parameter thresholds & FP notes for all 8 behavioral & mixer detectors |
| [docs/court/EVIDENCE_STANDARDS.md](docs/court/EVIDENCE_STANDARDS.md) | ISO/IEC 27037, RFC 8785, Ed25519, RFC 3161 & BSA 2023 s.63 alignment |
| [docs/API_KEYS_SETUP.md](docs/API_KEYS_SETUP.md) | Step-by-step instructions for obtaining Bitquery v2, Groq, Etherscan, Alchemy, Helius & TSA keys |
| [docs/legal/sources.md](docs/legal/sources.md) | Upstream data source attribution & licensing matrix |
| [CHANGELOG.md](CHANGELOG.md) | Version history (`v2.1` -> `v3.0`) |

---

## Honest Scope & Operational Caveats
- **LLM Output is Analyst-Assist Only:** Groq / OpenRouter / optional xAI outputs accompany deterministic metrics and never generate authoritative risk verdicts or court attribution.
- **No Fake Slither/Mythril Execution:** Contract static analysis reports deterministic `L0` Sourcify, `L3` bytecode disassembly, `L5` GoPlus, `L6` EIP-1967 proxy inspection, and Solidity source regex checks transparently.
- **Serverless vs Container Hosting:** Full SSE scan jobs, persistent SQLite/file keys, and multi-provider deep traces require a container/VM host (Render/Railway/Fly/Docker). See [infra/docker-compose.yml](infra/docker-compose.yml) and [render.yaml](render.yaml).
