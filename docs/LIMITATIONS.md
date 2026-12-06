# AXON Known Limitations & Caveats

Investigators and reviewers must note the following boundaries before relying on AXON outputs in compliance or legal proceedings:

1. **Contract Static Checks Are Regex-Based (Not Slither/Mythril):**
   `regex_pattern_checks()` scans verified Solidity source text for known patterns (`delegatecall`, `tx.origin`, `selfdestruct`, `.call{`). It does not build a control-flow graph or prove exploitability, and cannot inspect unverified bytecode.
2. **Sampled History Windows:**
   Quick scans inspect recent transactions (`10`–`50` txs on EVM/TRON, up to `100` signatures on Solana); deep scans fetch up to `1,000` EVM transactions. Historical taint prior to the fetched window is not observed unless full history or Bitquery GraphQL is queried.
3. **EVM `eth_getTransactionCount` Outgoing Bias:**
   On EVM chains, `eth_getTransactionCount` counts outgoing nonce only; AXON compensates with `max(tx_count, len(tx_history))`.
4. **Heuristic Attribution & Privacy Mixers:**
   Common-input-ownership clustering skips detected CoinJoin transactions to avoid false merges, but peel-chain and mixer candidate links remain probabilistic heuristics unless corroborated by exchange KYC/subpoena records.
5. **Non-EVM Threat Feed Coverage:**
   GoPlus and Forta cover EVM tokens/contracts; BTC, Solana, and TRON rely primarily on chain-native data plus the local Threat DB.
6. **AI Analyst Synthesis:**
   LLM outputs (`Prosecution`, `Defense`, `Judge`) are non-deterministic, non-evidentiary aids and must never be cited as primary proof.
