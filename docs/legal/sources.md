# Data Sources, APIs & Licensing Matrix

| Source | Category | Method | Usage & Caveats |
|---|---|---|---|
| Etherscan v2 / Blockscout / Sourcify | Chain RPC & Verified Code | REST / JSON-RPC | Subject to per-plan rate limits; Sourcify data CC0/MIT |
| Alchemy | EVM JSON-RPC | RPC | Storage slots & balances; subject to compute-unit quota |
| Bitquery v2 | Cross-Chain GraphQL | OAuth2 GraphQL | Subject to streaming/points quota & Bitquery ToS |
| DefiLlama & Frankfurter | Historical USD & ECB FX | Public REST | Market reference prices; record source alongside USD amounts |
| US Treasury OFAC SDN | Sanctions Compliance | CSV (`sdn.csv`) | Public government sanctions list; dated ingest timestamp recorded |
| GoPlus Security | Token Risk Telemetry | REST | Third-party contract telemetry; verify against on-chain bytecode |
| Groq / xAI | Analyst Narrative Assist | LLM REST | Assistive summaries only — never authoritative attribution or legal evidence |
