# AXON API Keys & Secrets Setup Guide

To maximize AXON v3 throughput, multi-chain coverage, and failover reliability, configure the following environment variables in `backend/.env` (or in your deployment Vault / Docker secrets).

> **CRITICAL:** Never commit `backend/.env` or `backend/.axon_signing_key.pem` to git. Rotate all development keys before any production deployment.

---

## 1. Required / Strongly Recommended Keys

### Bitquery v2 (Cross-Chain GraphQL & Tracing)
Bitquery retired legacy v1 `BQY...` keys in favor of v2 OAuth2 tokens (`ory_at_...` or `client_credentials`).
1. Sign up at https://account.bitquery.io/auth/signup and log into **https://ide.bitquery.io/** or **https://account.bitquery.io/user/api_v2/access_tokens**.
2. Create an Application to obtain your **Client ID** and **Client Secret** (or copy an OAuth Access Token starting with `ory_at_...`).
3. Add to `backend/.env`:
   - **Recommended (auto-refreshes via `oauth2.bitquery.io/oauth2/token`):**
     ```env
     BITQUERY_CLIENT_ID=your_client_id
     BITQUERY_CLIENT_SECRET=your_client_secret
     ```
   - OR paste a direct token:
     ```env
     BITQUERY_API_KEY=ory_at_your_token_here
     ```

### xAI Grok (`XAI_API_KEY`) — Secondary AI Fallback
1. Sign up / log in at **https://console.x.ai/**.
2. Open **API Keys -> Create API Key** (free promotional or pay-as-you-go billing must be enabled for requests to succeed).
3. Add to `backend/.env`:
   ```env
   XAI_API_KEY=xai-your-key-here
   ```

### Groq (`GROQ_API_KEY` / `GROQ_API_KEY_1..3`) — Primary AI Narrative Synthesis
1. Log in at **https://console.groq.com/keys**.
2. Create one or more keys and verify enabled models (`qwen/qwen3.8-27b`, `openai/gpt-oss-120b`) in **Limits / Models**.
3. Set `GROQ_API_KEY=...` (plus optional `GROQ_API_KEY_2`, `GROQ_API_KEY_3` for pool rotation).

### Etherscan v2 (`ETHERSCAN_API_KEY`, `ETHERSCAN_API_KEY_2`)
1. Register at **https://etherscan.io/myapikey** (one v2 key works across Ethereum, BSC, Polygon, Arbitrum, Optimism, Base, Avalanche).

### Alchemy (`ALCHEMY_API_KEY`) — EVM RPC, EIP-1967 Proxy Slots & Balances
1. Log in at **https://dashboard.alchemy.com/** -> **Create App (Ethereum Mainnet)** -> **API Key**.

---

## 2. Optional Chain & Integrity Keys

| Variable | Provider | Where to Get It | Purpose |
|---|---|---|---|
| `HELIUS_API_KEY` | Helius | https://dev.helius.xyz/ | Solana enhanced transaction history |
| `TRONGRID_API_KEY` | TronGrid | https://www.trongrid.io/ | High-rate TRON / TRC-20 USDT tracing |
| `COINGECKO_API_KEY` | CoinGecko Demo | https://www.coingecko.com/en/api | Fallback historical token pricing |
| `OPENROUTER_API_KEY` | OpenRouter | https://openrouter.ai/keys | Tertiary LLM fallback (requires credits) |
| `AXON_JWT_SECRET` | Self-generated | `python -c "import secrets; print(secrets.token_hex(32))"` | Persistent JWT signing secret across restarts |
| `AXON_ED25519_PRIVATE_KEY` | Self-generated PEM | Export from `backend/.axon_signing_key.pem` into Vault/KMS | Persistent court-report Ed25519 signing key |
| `AXON_TSA_URL` | FreeTSA / DigiCert | Defaults to `https://freetsa.org/tsr` | RFC 3161 trusted timestamping authority |
| `AXON_AUTH_REQUIRED` | Server toggle | Set `true` in team/agency deployments | Enforces Bearer JWT or DB API Key on API routes |
