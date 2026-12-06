# AXON v3.0 — Technical Deep Dive & Architecture Manual

This document is the complete engineering reference for every external API, algorithm, cryptographic primitive, backend module, database table, REST/SSE endpoint, and frontend component in AXON v3.0.

---

## Table of Contents
1. [Runtime Architecture & Request Pipeline](#1-runtime-architecture--request-pipeline)
2. [External APIs & Upstream Data Sources](#2-external-apis--upstream-data-sources)
3. [Core Algorithms, Formulas & Forensic Techniques](#3-core-algorithms-formulas--forensic-techniques)
4. [Evidence Integrity, Cryptography & Court Standards](#4-evidence-integrity-cryptography--court-standards)
5. [Authentication, OIDC, RBAC & Multi-Tenancy](#5-authentication-oidc-rbac--multi-tenancy)
6. [Backend Module Reference (File-by-File)](#6-backend-module-reference-file-by-file)
7. [Frontend Architecture & Page Modules](#7-frontend-architecture--page-modules)
8. [Database Schema (22 Tables & Alembic)](#8-database-schema-22-tables--alembic)
9. [Complete HTTP & SSE API Catalog](#9-complete-http--sse-api-catalog)
10. [Deployment & Verification Topology](#10-deployment--verification-topology)

---

## 1. Runtime Architecture & Request Pipeline

AXON separates **deterministic evidence collection**, **forensic scoring/tracing**, **AI narrative synthesis**, and **immutable persistence**:

1. **Ingress & Middleware Stack ([`backend/main.py`](../backend/main.py)):**
   - **CORS Middleware:** Restricts browser origins to configured localhost Vite ports and production web deployments.
   - **API Key Gate (`api_key_auth`):** Enforces constant-time HMAC comparison (`hmac.compare_digest`) against `AXON_API_KEY` when set, leaving telemetry/health/OpenAPI public.
   - **Hash-Chained Audit Middleware (`hash_chained_audit_middleware`):** Intercepts all `POST`, `PUT`, `PATCH`, and `DELETE` requests, resolves actor identity via `X-Actor` header or authenticated `ActorContext` (`Bearer JWT` / scoped DB `X-API-Key`), and appends a tamper-evident `AuditLog` row serialized by `_AUDIT_WRITE_LOCK`.
   - **Rate Limiter ([`backend/limiter.py`](../backend/limiter.py)):** Backed by `slowapi` (`200/minute` default).
2. **Async HTTP Transport Layer ([`backend/core/http_client.py`](../backend/core/http_client.py)):**
   - Shared `HttpClientManager` manages a pooled `httpx.AsyncClient` bound dynamically per active asyncio event loop (`_sync_loop()`), eliminating closed-loop errors across reload/test boundaries.
   - Per-provider **asyncio semaphores**, **minimum request spacing throttles**, **circuit breakers** (trips open after `5` consecutive HTTP `>=500` / network failures with `30s` cooldown), and **exponential backoff with jitter** on HTTP `429` and transient failures.
3. **Resilient Sync-in-Async Persistence ([`backend/database/db.py`](../backend/database/db.py)):**
   - Dual SQLite / PostgreSQL (`psycopg2` + `asyncpg`) engine with `pool_pre_ping=True`, `run_sync()` threadpool wrapper for blocking ORM writes inside async route handlers, automatic additive schema patching (`_ensure_v3_columns()`), and versioned **Alembic** migrations ([`backend/migrations/`](../backend/migrations/env.py)).

---

## 2. External APIs & Upstream Data Sources

Every upstream integration sits inside `HttpClientManager` or a `ChainDataProvider` adapter. All active keys are managed centrally in [`backend/core/config.py`](../backend/core/config.py).

| Provider | Endpoint(s) Used | Auth Scheme | Purpose in AXON | Rate Limit / Fallback Strategy |
|---|---|---|---|---|
| **Etherscan v2** | `api.etherscan.io/v2/api` (`chainid=1,10,56,137,8453,42161,43114`) | Query `apikey` (pool rotation) | Native txs (`txlist`), ERC-20 (`tokentx`), Internal txs (`txlistinternal`), Contract `getsourcecode`, Approval `getLogs`, `eth_getTransactionReceipt` | Semaphore=2, 0.25s min interval, multi-key rotation, falls back to Bitquery v2 |
| **Alchemy JSON-RPC** | `{chain}-mainnet.g.alchemy.com/v2/{key}` | Path API key | Live ETH balance, EIP-1967/Beacon storage slots (`eth_getStorageAt`), runtime bytecode (`eth_getCode`), block height (`eth_blockNumber`) | Direct JSON-RPC post, falls back to Etherscan balance |
| **Bitquery v2 & v1** | `streaming.bitquery.io/graphql` (v2) / `graphql.bitquery.io` (v1) / `oauth2.bitquery.io/oauth2/token` | `ory_at_...` Bearer, OAuth2 `client_credentials`, or v1 `X-API-KEY` | Indexed `EVM.Transfers` (`Sender`/`Receiver` split) cross-chain ingestion (`eth`, `bsc`, `matic`, `arbitrum`, `optimism`, `base`) & fallback | Auto-exchanges & caches OAuth2 token (`expires_in - 60s`); writes raw responses to `EvidenceObject` |
| **GoPlus Security** | `api.gopluslabs.io/api/v1/token_security/{chain_id}` | Public REST | Token honeypot, buy/sell tax, mintable, pauseable, proxy, blacklisted, owner privilege checks | Semaphore=3, L5 contract risk axis |
| **Sourcify v2** | `sourcify.dev/server/v2/contract/{chain_id}/{address}` | Public REST | Layer L0 independent smart contract verification lookup | 6s timeout, zero retries |
| **Blockstream & Mempool.space** | `blockstream.info/api`, `mempool.space/api` | Public REST | Bitcoin address `chain_stats`, UTXO tx history, fees & spend graphs | Automatic failover Blockstream -> Mempool.space -> Blockchain.info `rawaddr` |
| **Helius / Solana RPC** | `mainnet.helius-rpc.com/?api-key={key}` or public Solana mainnet RPC | Query key (optional) | Solana `getAccountInfo`, `getBalance`, `getTokenAccountsByOwner`, `getSignaturesForAddress`, `getTransaction` | Falls back to public Solana RPC if `HELIUS_API_KEY` omitted |
| **TronGrid** | `api.trongrid.io/v1/accounts/{addr}`, `/transactions`, `/transactions/trc20` | `TRON-PRO-API-KEY` header (optional) | TRX balance, frozen energy bandwidth, TRC-20 USDT (`TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t`) flows | Semaphore=3, public fallback when unauthenticated |
| **DefiLlama Coins** | `coins.llama.fi/prices/current/...` & `/prices/historical/{ts}/...` | Public REST (no key) | Live batch prices (5m cache) & exact transaction-timestamp historical USD pricing | Primary price oracle -> CoinGecko -> DB `HistoricalPriceCache` -> spot/peg fallback |
| **CoinGecko** | `api.coingecko.com/api/v3/simple/price` & `/coins/{id}/history` | Optional `x-cg-demo-api-key` | Secondary live & historical USD token pricing | Fallback behind DefiLlama |
| **Frankfurter / Open ER-API** | `open.er-api.com/v6/latest/USD`, `api.frankfurter.app/{date}` | Public REST | Live INR FX conversion + historical ECB USD->INR rate at tx date | 1h live FX cache, safe fallback `84.5` |
| **Openchain (4byte)** | `api.openchain.xyz/signature-database/v1/lookup` | Public REST | Decodes unknown 4-byte EVM calldata function selectors in batches of 50 | Built-in `COMMON_SIGS` cache avoids lookups for ERC-20/Uniswap signatures |
| **Groq** | `api.groq.com/openai/v1/chat/completions`, `/openai/v1/models` | Bearer API Key pool (`GROQ_API_KEY_1..3`) | Fast analyst-assist narrative synthesis & Adversarial Prosecution/Defense/Judge synthesis (`qwen/qwen3.8-27b`, `openai/gpt-oss-120b`) | Rotates up to 3 keys; falls back to xAI (if enabled) or OpenRouter |
| **OpenRouter / xAI** | `openrouter.ai/api/v1/chat/completions`, `api.x.ai/v1/chat/completions` | Bearer API Key (optional) | Tertiary/secondary LLM fallbacks | Skipped unless key present (`xAI` gated by `AXON_ENABLE_XAI=true` for telemetry) |
| **OSINT Feeds** | `reddit.com/search.json`, `api.github.com/search/...`, DuckDuckGo (`duckduckgo-search`) | Optional `GITHUB_TOKEN` | Public web/forum mentions, GitHub repo/issue references | Fallback from code search to public issue search if no GitHub token |
| **US Treasury OFAC SDN** | `treasury.gov/ofac/downloads/sdn.csv` | Public CSV | Extracts sanctioned ETH/BTC/TRON digital currency addresses into DB | Deduplicates & sets `sanctioned=True`, `confidence=95` |
| **FreeTSA / RFC 3161 TSA** | `freetsa.org/tsr` (configurable `AXON_TSA_URL`) | `application/timestamp-query` | Generates cryptographically signed DER timestamp tokens (`TimeStampResp`) | Graceful error reporting; opt-out toggle `AXON_OFFLINE_TSA=true` |
| **OIDC Identity Provider** | Configured `OIDC_JWKS_URL` + `OIDC_ISSUER` | RSA/JWKS RS256 ID tokens | Validates enterprise SSO tokens (Keycloak/Auth0/Okta) into AXON session JWTs | Returns `501` until `OIDC_*` env vars configured |

---

## 3. Core Algorithms, Formulas & Forensic Techniques

### 3.1 Multi-Chain Address Normalization & Classification (`coin_identifier.py` + `core/address_utils.py`)
- Detects EVM (`0x[a-fA-F0-9]{40}` with EIP-55 mixed-case validation), Bitcoin (P2PKH `1...`, P2SH `3...`, Bech32/Bech32m Taproot `bc1q`/`bc1p` via checksum/hrp checks), Solana (Base58 32–44 byte Ed25519 keys, explicitly avoiding misclassifying Bech32/Cardano `addr1`/Cosmos `cosmos1`/Litecoin `ltc1`), and TRON (`T...` Base58Check + `41...` 42-char hex conversion via Base58Check encoding).
- EVM addresses normalize lowercase; Base58 chains preserve exact case.

### 3.2 5-Layer Behavioral Wallet Scoring Engine (`wallet_scorer.py`, `btc_scorer.py`, `sol_scorer.py`, `tron_scorer.py`)
Every scan calculates five orthogonal risk axes without requiring any database hit (`L1–L3` are purely behavioral; `L4` adds attribution; `L5` correlates):
- **L1 — Behavioral Telemetry:** Transaction velocity, burstiness, dormancy-then-drain (`_compute_dormancy_persistence`), zero-value address poisoning, ERC-20 vs native separation (explicitly fixed to prevent ERC-20 integer units like USDT `10^6` from inflating ETH value counters).
- **L2 — Graph Topology:** Fan-out dispersion, star hub concentration, bounded multi-hop BFS reachability to known exchanges/mixers (`fund_tracer.py`).
- **L3 — Economic Signals:** USD volume scaling via live/historical pricing, net inflow/outflow retention ratio, peel-chain / pass-through velocity.
- **L4 — Attribution Intelligence:** Exact case-normalized matching against `MaliciousWallet` (`13,518`), `AttributionRecord`, `ExchangeWallet` (acts as legitimacy dampener for verified retail deposit patterns unless mixed), `KnownMixer`, plus OSINT signals.
- **L5 — Deterministic Cross-Axis Correlator (`core/scoring.py::compute_l5_correlator`):**
  - Base score = `round(0.25 * (L1 + L2 + L3 + L4))`.
  - Amplification bonuses when orthogonal axes exceed `25`: `+8` (2 axes), `+15` (3 axes), `+25` (4 axes); floor `>= 85` if `L4 >= 80` and `(L1 >= 30 or L2 >= 30)`.
  - Risk tiers (`risk_label`): `80–100 CRITICAL`, `60–79 HIGH`, `40–59 MEDIUM`, `20–39 LOW`, `0–19 MINIMAL`.

### 3.3 Multi-Model Taint Propagation Engine (`core/taint.py`)
Operates deterministically on chronologically sorted `NormalizedTransfer` objects (`ts, block, log_index`) with taint conservation (`sum(tainted_out) <= initial_seed`) verified by Hypothesis property tests:
1. **`Poison`:** Binary spread (`1.0` taint on any output if sender holds any taint) — fast worst-case triage.
2. **`Haircut`:** Proportional balance dilution (`out_taint = amount * (sender_tainted / sender_total)`). Tracks clean external inflows into intermediate wallets so mixed balances dilute accurately without generating untainted graph noise.
3. **`FIFO` (`FifoLedger`):** Double-ended `collections.deque` of `[amount, taint_fraction, origin_tx]` lots consumed strictly oldest-first — aligns with common forensic accounting & exchange compliance expectations.
- **Attribution Circuit Breaker:** When taint reaches an attributed Exchange/Service (`is_known == True`), forwarding terminates cleanly and emits a structured **`subpoena_targets`** record (exchange name, deposit address, hop depth, tx hash, asset, tainted amount, taint %, timestamp).

### 3.4 Swaps, Cross-Chain Bridges & Behavioral Detectors (`core/swaps_bridges.py`, `core/detectors.py`)
- **DEX Swap Pairing:** Groups transfers sharing `tx_hash`, matches against 13+ router addresses (Uniswap V2/V3/Universal, 1inch v5/v6, 0x, CoW GPv2Settlement, SushiSwap, PancakeSwap, Balancer V2, Curve) and wrapped 1:1 equivalents (`WETH/stETH/mETH <-> ETH`, `WBTC <-> BTC`), generating synthetic `swap_leg` transitions tagged `inferred` (swaps) or `deterministic` (1:1 wraps).
- **Bridge Matching:** Tracks 15 bridge contracts (Wormhole, Stargate, LayerZero v1/v2, Across v2/v3, Hop, THORChain, Arbitrum Inbox, Optimism/Base Portals, LI.FI Diamond, Socket) and matches unpaired cross-chain deposits/releases within `<= 3600s` and `±5%` amount tolerance with confidence decay.
- **Stablecoin Freeze Topics:** Indexes USDT `AddedBlackList` (`0x42e160...`), `DestroyedBlackFunds` (`0x61e6e6...`), and USDC `Blacklisted` (`0xffa4e6...`) topic0 hashes.
- **8 Behavioral Detectors & Tornado Windowing:** Parameterized thresholds (`peel_chain`, `layering_pingpong`, `rapid_cashout <= 1800s`, `dormancy_spike >= 30d`, `address_poisoning`, `smurfing_fan_in`, `common_gas_funder`, and probabilistic `tornado_pool_window` reporting explicit `anonymity_set_size` and dated sanctions caveat).

### 3.5 Multi-Evidence Clustering (`core/cluster_evidence.py`)
Builds weighted typed links `(addr)-[:LINKED{heuristic, confidence, evidence_ref}]->(addr)` for **shared initial gas funders** (`confidence=0.78`) and **common sweep consolidation hubs** (`confidence=0.72`), merges deterministic components with path-compressed **Union-Find**, and computes structural centrality with **NetworkX `nx.pagerank`**.

### 3.6 Multi-Layer Contract Engine (`L0/L3/L5/L6`) & Token Approvals (`core/contract_bytecode.py`, `core/approvals.py`)
- **L0 Sourcify:** Independent verification lookup against Sourcify v2 API.
- **L3 EVM Bytecode Disassembler (`analyze_evm_bytecode`):** Walks EVM runtime bytecode byte-by-byte while skipping exact `PUSH1` (`0x60`) .. `PUSH32` (`0x7f`) immediate operand strides so literal constants (e.g., `0xff * 32`) **never** trigger false-positive opcode matches. Extracts `PUSH4` dispatch selectors (`permit`, `approve`, `setApprovalForAll`, `mint`, `pause`, `addBlackList`, `multicall`, `upgradeTo`), counts `SELFDESTRUCT` (`0xff`), `DELEGATECALL` (`0xf4`), `CREATE2` (`0xf5`), `ORIGIN` (`0x32`), `CALL`, `SSTORE`, and computes `bytecode_sha256`.
- **L5 GoPlus + Static Pattern Rules (`regex_pattern_checks`):** Checks token traps alongside honest Solidity regex rules (`tx.origin`, unchecked `.call`, `selfdestruct`, floating pragma).
- **L6 Proxy Storage Slots (`inspect_proxy_slots`):** Queries EIP-1967 implementation (`0x360894...`), admin (`0xb53127...`), and beacon (`0xa3f0ad...`) slots via Alchemy `eth_getStorageAt`.
- **Token Approval Risk Scanner (`scan_wallet_approvals`):** Scans ERC-20 `Approval` (`0x8c5be1...`) & NFT `ApprovalForAll` (`0x17307e...`) logs, detects unlimited approvals (`>= 2^200`), cross-checks spender labels, and constructs exact ABI-encoded **unsigned revoke calldata** (`0x095ea7b3...` / `0xa22cb465...`).

---

## 4. Evidence Integrity, Cryptography & Court Standards

1. **Canonical Serialization & Evidence Vault (`core/evidence_vault.py`):**
   - `canonical_json` enforces deterministic sorted-key compact JSON (`separators=(",", ":")`).
   - `record_evidence` persists upstream provider payloads alongside `request_hash` and `response_sha256`.
   - `compute_merkle_root` and `compute_merkle_proof` / `verify_merkle_proof` build binary SHA-256 Merkle trees and verifiable sibling inclusion proofs.
2. **Ed25519 Digital Signatures:**
   - Signs canonical `report_hash` with Curve Ed25519 (RFC 8032 via `PyCryptodome`), loading private key from `AXON_ED25519_PRIVATE_KEY` (KMS/env) or auto-generating `.axon_signing_key.pem` locally, embedding `key_id`, `public_key_hex`, and `signature_hex` into `report_metadata`.
3. **RFC 3161 Trusted Timestamping (`core/rfc3161.py`):**
   - Pure-Python ASN.1 DER encoder builds valid `TimeStampReq` (SHA-256 OID `2.16.840.1.101.3.4.2.1`, random positive integer nonce, `certReq=TRUE`), posts `application/timestamp-query` to FreeTSA/configured TSA, validates granted PKIStatus & digest match, and stores the base64 `TimeStampResp` on `VerificationReport`.
4. **BSA 2023 Section 63(4) Certificates (`core/bsa63.py`):**
   - Renders court-formatted electronic record certificates via ReportLab pre-populated with report ID, entity address, SHA-256 hash, Merkle root, Ed25519 key ID, and RFC 3161 TSA timestamp metadata.
5. **Hash-Chained Append-Only Audit Trail (`core/audit.py`):**
   - Chains every mutating HTTP action with `row_hash = sha256(prev_hash || "|" || canonical_json(payload))` from 64-zero `GENESIS_HASH`, serialized with `_AUDIT_WRITE_LOCK` to prevent concurrent `prev_hash` race conditions. `/logs/audit/verify` recomputes the entire chain from genesis to detect row mutations or deletions.

---

## 5. Authentication, OIDC, RBAC & Multi-Tenancy

Implemented in [`backend/core/auth.py`](../backend/core/auth.py) and [`backend/routers/auth.py`](../backend/routers/auth.py):
- **Role Hierarchy (`ROLE_ORDER`):** `viewer (1) < analyst (2) < lead (3) < admin (4)` enforced via `require_role(min_role)`.
- **Credential Flows:**
  - Local registration/login (`/auth/register`, `/auth/login`) using `pbkdf2_hmac("sha256", ..., 120_000)` passwords and HS256 JWT tokens (`iss="axon-v3"`).
  - Enterprise **OIDC SSO** (`/auth/oidc/exchange`) validating RS256 ID tokens against `OIDC_JWKS_URL`, `OIDC_ISSUER`, and `OIDC_CLIENT_ID`.
  - **Scoped Org API Keys** (`/auth/api-keys`) stored as SHA-256 hashes (`ak_...`, prefix `axon_...`) with revocation & last-used tracking.
- **Organization Isolation:** `Organization`, `User`, `ApiKeyRecord`, `Case`, `CaseGraph`, `WatchlistRule`, `WatchlistAlert`, `EvidenceObject`, `VerificationReport`, and `AuditLog` carry `org_id` tenant scoping. Single-user local mode remains seamlessly usable when `AXON_AUTH_REQUIRED=false`.

---

## 6. Backend Module Reference (File-by-File)

### `backend/core/`
| File | Responsibility |
|---|---|
| `address_utils.py` | Multi-chain address normalization (`EVM`, `BTC`, `SOL`, `TRON`), TRON `41...` <-> `T...` Base58Check, XML escape, safe explorer URLs |
| `approvals.py` | ERC-20 `Approval` / NFT `ApprovalForAll` log scanner & unsigned `approve(0)` revoke calldata builder |
| `audit.py` | Mutex-serialized `_AUDIT_WRITE_LOCK` hash-chained append-only audit writer & genesis-to-head verifier |
| `auth.py` | `ActorContext`, PBKDF2 passwords, HS256 JWTs, OIDC JWKS verification, API key hash auth, `require_role` RBAC |
| `bsa63.py` | Bharatiya Sakshya Adhiniyam (BSA) 2023 s.63(4) electronic record certificate PDF generator |
| `cluster_evidence.py` | Union-Find entity clustering + gas/sweep evidence edges + NetworkX PageRank hub scoring |
| `config.py` | Env var accessors (`ETHERSCAN`, `ALCHEMY`, `GROQ` pools, `BITQUERY` token & OAuth2 creds, `JWT`, `OIDC`, `REDIS`, `TSA`) |
| `contract_bytecode.py` | L0 Sourcify lookup, L3 `PUSH1..32` EVM disassembler + selector/opcode detector, L6 EIP-1967 proxy slot inspection |
| `detectors.py` | 7 behavioral heuristics + Tornado Cash probabilistic pool-window matcher |
| `evidence_vault.py` | Canonical JSON, SHA-256 `EvidenceObject` persistence, Merkle root + inclusion proofs, Ed25519 sign/verify |
| `http_client.py` | Loop-aware pooled `httpx.AsyncClient` with semaphores, throttles, circuit breakers & retries |
| `labels_sync.py` | US Treasury OFAC SDN CSV extractor, Reactor/TRM/Maltego CSV parser, DB label upsert |
| `pricing.py` | DefiLlama + CoinGecko live (5m) & historical USD pricing, `HistoricalPriceCache`, OpenER/Frankfurter INR FX |
| `rfc3161.py` | Pure-Python ASN.1 DER `TimeStampReq` builder & HTTP TSA client |
| `scan_jobs.py` | Async SSE `ScanJobManager` with cooperative cancellation and optional Redis state sync |
| `scoring.py` | L5 cross-axis correlator, canonical `report_hash` & `attach_report_metadata` (Merkle + Ed25519), DB artifact persistence |
| `swaps_bridges.py` | 13 DEX router swaps, 15 bridge contracts, deterministic/heuristic cross-chain pairing, USDT/USDC freeze topics |
| `taint.py` | `FifoLedger` + `trace_taint_from_transfers` (`poison`, `haircut`, `fifo`) + exchange subpoena circuit breaker |

### `backend/providers/`
- `base.py`: `ChainDataProvider` Protocol & canonical `NormalizedTransfer` dataclass (`native|erc20|internal|utxo|swap_leg|bridge_leg|contract_call`).
- `etherscan_provider.py`: Etherscan v2 native/ERC-20/internal adapter + `get_logs` + `get_tx_receipt` + vault capture.
- `bitquery_provider.py`: Bitquery v2 OAuth2 (`client_credentials` + `ory_at_` bearer) & v1 adapter converting `EVM.Transfers` into `NormalizedTransfer`.

### `backend/modules/`
- `wallet_scorer.py`, `btc_scorer.py`, `sol_scorer.py`, `tron_scorer.py`: Chain-specific L1–L5 behavioral forensic pipelines.
- `contract_scanner.py`: Contract verification, GoPlus L5, bytecode L0/L3/L6, DeFi calldata correlation & dual-agent scoring.
- `ai_analyst.py`: Multi-provider Groq (`qwen/qwen3.8-27b`, `openai/gpt-oss-120b`) -> xAI -> OpenRouter analyst-assist synthesis & Adversarial Debate mode.
- `coin_identifier.py`, `cross_chain.py`, `address_format_reference.py`: Strict address format parser, 7-chain EVM + BTC/SOL/TRX holdings fetcher, global address specification reference DB.
- `defi_decoder.py`: Method ID decoder backed by local `COMMON_SIGS` + Openchain batch API.
- `fund_tracer.py`, `transaction_graph.py`, `clustering.py`: Bounded BFS tracer, cached/live topology graph builder, bulk multi-wallet similarity clustering.
- `intel_lookup.py`, `scraper.py`, `osint_scraper.py`: Unified DB attribution resolver (`MaliciousWallet`, `AttributionRecord`, `ExchangeWallet`, `KnownMixer`), public intel scrapers, Reddit/GitHub/DuckDuckGo OSINT.
- `report_generator.py`, `export_stix.py`: ReportLab court PDFs (Wallet, Contract, Master Case), STIX 2.1 bundle generator, Case Evidence ZIP packager.
- `api_health.py`: Live async telemetry probe across Etherscan, Alchemy, GoPlus, DefiLlama, Groq, Bitquery (and gated xAI).

### `backend/cli/` & `packages/axon_py/`
- `backend/cli/axon_verify.py`: Standalone `axon-verify` CLI checking canonical SHA-256 hashes & server verification records.
- `packages/axon_py/axon_client.py`: Synchronous Python SDK (`AxonClient`) for automated investigations and taint pipelines.

---

## 7. Frontend Architecture & Page Modules

Built with **React 19**, **Vite 8**, **React Router v7** (route-level `React.lazy` code splitting), **Tailwind CSS**, **D3 / d3-sankey**, **Recharts**, and **jsPDF**.

| Page / Component | Route / Role | Key Capabilities |
|---|---|---|
| [`App.jsx`](../frontend/src/App.jsx) | Root Shell | Top live telemetry strip (`PROVIDERS`, DB stats, UTC clock, `v3.0`), sidebar navigation & health status |
| [`axon.js`](../frontend/src/api/axon.js) | Unified API Client | Timeout-aware `fetch`, `X-API-Key` + `Authorization: Bearer` headers, `EventSource` SSE helper |
| [`WalletInvestigation.jsx`](../frontend/src/pages/WalletInvestigation.jsx) | `/wallet` | SSE progress bar + Cancel, 5-layer breakdown, **Multi-Model Taint Workspace** (`FIFO`/`Haircut`/`Poison`, time playback slider, CSV export, Subpoena Targets, Behavioral Alerts), **Token Approval Risk & Revoke**, D3 Graph, CoC PDF |
| [`ContractInvestigation.jsx`](../frontend/src/pages/ContractInvestigation.jsx) | `/contract` | Sourcify L0, EVM Bytecode L3, EIP-1967 Proxy L6, GoPlus checks, ABI/Source viewer, DeFi interactions |
| [`Watchlists.jsx`](../frontend/src/pages/Watchlists.jsx) | `/watchlists` | Create/delete watchlist rules (`outgoing_tx`, `exchange_mixer`, `sanctioned`), on-demand evaluation, webhook URLs, SHA-256 alert feed |
| [`VerifyReport.jsx`](../frontend/src/pages/VerifyReport.jsx) | `/verify` | Hash verifier, Ed25519 signature status, Evidence Merkle Root display, **RFC 3161 TSA request**, **BSA 2023 s.63 PDF download** |
| [`Cases.jsx`](../frontend/src/pages/Cases.jsx) & [`CaseDashboard.jsx`](../frontend/src/pages/CaseDashboard.jsx) | `/cases`, `/cases/:id` | Multi-entity case lifecycle, timeline, AI Master Dossier, **STIX 2.1 JSON** & **Evidence ZIP Bundle** exports |
| [`BulkInvestigation.jsx`](../frontend/src/pages/BulkInvestigation.jsx) | `/bulk` | Batch multi-address scanning & clustering matrix |
| [`IntelligenceDatabases.jsx`](../frontend/src/pages/IntelligenceDatabases.jsx) & [`AddressIntelligence.jsx`](../frontend/src/pages/AddressIntelligence.jsx) | `/intel`, `/address-intelligence` | Search 13.5k+ malicious wallets, exchanges, mixers, threat actors & global address specs |
| [`Logs.jsx`](../frontend/src/pages/Logs.jsx), [`DemoSamples.jsx`](../frontend/src/pages/DemoSamples.jsx), [`Overview.jsx`](../frontend/src/pages/Overview.jsx) | `/logs`, `/demo`, `/overview` | Searchable scan history, sample showcase, architecture overview |
| Shared Components | `frontend/src/components/` | `GraphView.jsx` (D3 force graph), `TemporalHeatmap.jsx`, `SmartAddressInput.jsx`, `ForensicReport.jsx`, `ContractForensicReport.jsx`, `ScoreCard.jsx`, `RiskBadge.jsx`, `IssueList.jsx`, `ErrorBoundary.jsx` |

---

## 8. Database Schema (22 Tables & Alembic)

Defined in [`backend/database/models.py`](../backend/database/models.py) and managed via Alembic ([`0001_axon_v3_baseline.py`](../backend/migrations/versions/0001_axon_v3_baseline.py)):

- **Intelligence & Reference:** `malicious_wallets`, `exchange_wallets`, `known_mixers`, `threat_actors`, `attribution_records`, `candidate_entities`, `address_formats`, `historical_price_cache`
- **Investigations & Cases:** `investigation_log`, `cases`, `case_entities`, `case_notes`, `case_graphs`
- **Monitoring:** `watchlist_rules`, `watchlist_alerts`
- **Evidence Integrity & Audit:** `evidence_objects`, `verification_reports`, `audit_log`
- **Multi-Tenancy & Auth:** `organizations`, `users`, `api_keys`

---

## 9. Complete HTTP & SSE API Catalog

| Group | Method & Path | Purpose |
|---|---|---|
| **System** | `GET /health`, `GET /health/apis` | Service version & upstream API connectivity status |
| **Auth & RBAC** | `POST /auth/register`, `POST /auth/login`, `POST /auth/oidc/exchange`, `GET /auth/me`, `GET/POST /auth/users`, `GET/POST/DELETE /auth/api-keys` | Local JWT auth, OIDC verification, org user management, scoped API keys |
| **Scanning & Tracing** | `POST /scan/wallet`, `POST /scan/contract`, `POST /scan/bulk`, `POST /scan/deep-dive` | Synchronous wallet, contract, batch & LLM deep-dive scans |
| **SSE Jobs** | `POST /scan/jobs`, `GET /scan/jobs/{job_id}`, `GET /scan/jobs/{job_id}/events`, `DELETE /scan/jobs/{job_id}` | Async background scans with real-time SSE events & cancellation |
| **Taint & Approvals** | `POST /scan/trace/taint`, `POST /scan/trace/full`, `GET /scan/approvals/{address}` | Poison/Haircut/FIFO taint tracing, swap/bridge/detector/clustering pipeline, ERC-20 approval scanner |
| **Cross-Chain & Graph** | `GET /scan/wallet/{address}/cross-chain-holdings`, `GET /scan/chain-resolution/{address}`, `GET /scan/trace/{address}`, `GET /graph/{address}`, `GET /scan/report/{report_id}/pdf` | Multi-chain balance fetch, format detection, BFS trace, graph JSON, signed CoC PDF |
| **Evidence & Verify** | `GET /verify/{report_id}`, `POST /verify/check`, `POST /verify/{report_id}/timestamp`, `GET /verify/{report_id}/proof/{evidence_id}`, `GET /verify/{report_id}/bsa63` | Integrity verification, Ed25519 check, RFC 3161 TSA anchoring, Merkle proof, BSA 2023 s.63 PDF |
| **Watchlists** | `GET/POST /watchlists`, `DELETE /watchlists/{rule_id}`, `POST /watchlists/{rule_id}/evaluate`, `GET /watchlists/alerts`, `POST /watchlists/alerts/{alert_id}/ack` | Address monitoring rules, live evaluation, webhook dispatch & hashed alert ack |
| **Cases** | `GET/POST /cases/`, `GET/PATCH/DELETE /cases/{id}`, `POST /cases/{id}/notes`, `POST /cases/{id}/entities`, `DELETE /cases/{id}/entities/{log_id}`, `GET /cases/{id}/logs`, `GET /cases/{id}/timeline`, `POST /cases/{id}/master-report`, `GET /cases/{id}/pdf`, `GET/POST /cases/{id}/graphs`, `GET /cases/{id}/export/stix`, `GET /cases/{id}/export/bundle` | Full forensic case lifecycle, saved versioned graphs, STIX 2.1 bundle & ZIP evidence archive |
| **Intelligence** | `GET /intel/wallets`, `/exchanges`, `/mixers`, `/threats`, `/stats`, `POST /intel/sync/ofac`, `POST /intel/import`, `GET /intel/candidates`, `POST /intel/candidates/{id}/approve|reject` | Paginated DB search, OFAC SDN sync, CSV import, human-in-loop review queue |
| **Logs & Formats** | `GET /investigations/history|search`, `GET /logs/search`, `GET /logs/audit`, `GET /logs/audit/verify`, `GET /address-formats/` | Historical logs, tamper-evident audit chain export & verification, address specs |

---

## 10. Deployment & Verification Topology

- **Docker Compose ([`infra/docker-compose.yml`](../infra/docker-compose.yml)):** Orchestrates `timescale/timescaledb:latest-pg16` (host port `5433`), `redis:7-alpine` (`6379`), `chrislusf/seaweedfs:latest` S3 storage (`9000`/`8333`), FastAPI `api` (`8001`), and React `web` (`5173`).
- **Verification Suite:**
  - `backend/tests/test_core_utils.py`: Normalization, TRON hex-to-Base58, XML escaping, demo gating, risk bands, coin identification.
  - `backend/tests/test_forensic_engines.py`: ERC-20/ETH separation, USDT verified contract regression, non-EVM preservation, DeFi signature decoding.
  - `backend/tests/test_pdf_and_api.py`: PDF XML safety across report types, API auth, cases, logs & `/verify`.
  - `backend/tests/test_v3_foundation.py`: `FifoLedger`, Haircut/Poison, Merkle + Ed25519 signing, AuditLog tampering, Bitquery/xAI adapters, SSE jobs & taint routes.
  - `backend/tests/test_v3_all_sprints.py`: 50-parallel AuditLog concurrency test, Hypothesis taint conservation/non-negative property tests, Bybit 2025 Lazarus golden case, `PUSH1..32` bytecode disassembler, RFC 3161 DER, BSA s.63 PDF, STIX 2.1, ZIP archive, OFAC CSV, JWT RBAC & watchlists.
