# AXON Methodology

**Engine:** AXON Behavioral Forensic Engine (`v2.1` / `v3.0-alpha`)

## 1. Core Design Principles
1. **Deterministic scoring first:** Risk scores (`0–100`) are computed exclusively from deterministic heuristics, graph topology, economic signals, and threat database lookups.
2. **LLM output is non-evidentiary:** AI narratives (Groq / xAI / OpenRouter) never modify scores and are labeled as analyst-assist interpretations.
3. **Traceability & reproducibility:** Every scan persists a canonical SHA-256 hash over sorted JSON, raw upstream responses in the Evidence Vault, and an Ed25519 signature.

## 2. Wallet 5-Layer Model (`wallet_scorer.py`)
| Layer | Weight | Signals Evaluated |
|---|---|---|
| **L1 — Behavioral Telemetry** | 30% | Transaction rhythm, bot timing, round denominations, UTXO CoinJoin/consolidation, TRC-20/SOL fee anomalies |
| **L2 — Graph Topology** | 25% | Fan-out/fan-in ratios, star topology, 1-hop malicious/mixer/exchange counterparty contamination |
| **L3 — Economic Signals** | 20% | Velocity spikes, peel chains, dormancy-then-spike gaps, pass-through ratios |
| **L4 — Attribution Intelligence** | 15% | Threat corpus matches (`MaliciousWallet`, `KnownMixer`, `ExchangeWallet`), OFAC flags, Forta alerts |
| **L5 — Cross-Axis Correlator** | 10% | Deterministic amplification when multiple orthogonal axes fire together; exchange-overlap suppression when `L4 < 70` |

### Risk Bands
- `80–100`: **CRITICAL**
- `60–79`: **HIGH**
- `40–59`: **MEDIUM**
- `20–39`: **LOW**
- `0–19`: **MINIMAL**

## 3. Taint Propagation Models (`core/taint.py`)
When tracing outgoing value from a source address (`POST /scan/trace/taint`):
- **Poison:** Any transaction touching tainted funds taints 100% of eligible outputs (fast triage, over-inclusive).
- **Haircut:** Taint propagates proportionally (`out_taint = out_amount * (tainted_in / total_in)`).
- **FIFO:** Tracks coin lots in arrival order (`collections.deque`) and debits oldest lots first, preserving provenance while guaranteeing `sum(out_taint) <= sum(in_taint)`.

## 4. Contract 5-Axis Model (`contract_scanner.py`)
- **A1 (15%):** Verification status, GoPlus honeypot/sell-restriction/self-destruct flags.
- **A2 (15%):** Upgradeable proxy, buy/sell taxes, mintable/blacklist/hidden-owner privileges.
- **A3 (20%):** Deposit uniformity (mixer CV), drain ratio, transaction volume.
- **A4 (15%):** Interacting counterparty topology & mixer/malicious overlap.
- **A5 (35%):** Protocol reputation corpus, Forta alerts, verified exploit/sanctions categorization.
- Verified source code undergoes regex pattern scanning (`regex_pattern_checks`) — explicitly not full compiler AST/symbolic verification.
