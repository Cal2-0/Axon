# AXON Behavioral Detectors Specification (`plan.md` §5.7, Appendix A)

Every detector computes deterministic or bounded heuristic features over chronologically ordered `NormalizedTransfer` objects (`ts`, `block`, `log_index`) and attaches false-positive caveats:

| Detector | Key Parameters | Basis | Known False Positives |
|---|---|---|---|
| `peel_chain` | `>= 5` consecutive outgoing tranches, gap `<= 72h`, diminishing residual amounts | Heuristic | Exchange batch payouts, DAO payroll streams |
| `layering_pingpong` | Bidirectional `A -> B` and `B -> A` transfers `>= 3` times | Heuristic | AMM arbitrage bots, market-maker rebalancing |
| `rapid_cashout` | First inbound transfer -> known Exchange/CEX outflow within `<= 1800s` (30 min) | Deterministic counterparty match | HFT/arbitrage bridge bots |
| `dormancy_spike` | Inter-tx inactivity gap `>= 30 days` followed by `>= 3` exits inside `24h` | Heuristic | Institutional cold-wallet treasury rotation |
| `address_poisoning` | Inbound `<= 1e-5` transfer from non-self look-alike (`prefix[:4]` & `suffix[-4:]` match) | Deterministic | Intentional vanity test txs |
| `smurfing_fan_in` | `>= 8` distinct inbound senders funneling into `<= 3` consolidation exits | Heuristic | Merchant checkout aggregation, NFT mint treasuries |
| `common_gas_funder` | Initial native inflow `0 < amt <= 0.05` funding target gas | Deterministic gas origin | Public faucets or exchange withdrawal gas |
| `tornado_pool_window` | Matching denomination (`±5%`) within `7d` window; returns `anonymity_set_size` | Probabilistic | Equal-size unrelated withdrawals inside pool |
