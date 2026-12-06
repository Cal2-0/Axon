import React, { useState } from 'react';
import { Link } from 'react-router-dom';

const TABS = {
  FEATURES: 'features',
  INSIDER: 'insider',
  ROADMAP: 'roadmap',
};

const WORKFLOW_STEPS = [
  { step: '01', title: 'Identify & Resolve', detail: 'Detect EVM, BTC, SOL, or TRON specs safely preserving Base58/hex formats' },
  { step: '02', title: 'Live SSE Pipeline', detail: 'Stream real-time scan steps with cooperative cancel & Redis caching' },
  { step: '03', title: 'Trace Value & Taint', detail: 'Run FIFO, Haircut, or Poison across native, ERC-20, DEX swaps & bridges' },
  { step: '04', title: 'Audit Contracts & Approvals', detail: 'Run L0 Sourcify, L3 Bytecode disassembler, L5 GoPlus & L6 Proxy slots' },
  { step: '05', title: 'Export Court Proof', detail: 'Sign PDF/JSON with Ed25519, RFC 3161 TSA, BSA s.63, Merkle & STIX 2.1' },
];

const FEATURE_CARDS = [
  {
    tag: 'SCORING ENGINE',
    badgeCls: 'bg-axon-cyan/10 text-axon-cyan border-axon-cyan/30',
    title: 'Multi-Chain L1–L5 Risk Scoring',
    summary: 'Deterministic 5-axis forensic assessment across Ethereum (7 EVM chains), Bitcoin UTXO, Solana SPL, and TRON TRC-20 without requiring external black boxes.',
    bullets: ['ERC-20 vs native ETH isolation', 'Exchange legitimacy dampener + dormancy floor', 'L5 deterministic cross-axis correlator'],
    route: '/wallet',
    cta: 'Open Wallet Investigation',
  },
  {
    tag: 'TAINT & SUBPOENA',
    badgeCls: 'bg-axon-purple/10 text-axon-purple border-axon-purple/30',
    title: 'FIFO, Haircut & Poison Taint Tracer',
    summary: 'Trace illicit proceeds hop-by-hop using FifoLedger lot queues, proportional Haircut dilution, or binary Poison with exchange subpoena off-ramp extraction.',
    bullets: ['Strict taint conservation invariant', 'Time playback slider & CSV flow export', 'Known-exchange circuit breaker -> Subpoena targets'],
    route: '/wallet',
    cta: 'Launch Taint Workspace',
  },
  {
    tag: 'SWAPS & BRIDGES',
    badgeCls: 'bg-axon-orange/10 text-axon-orange border-axon-orange/30',
    title: 'DEX Swaps & Cross-Chain Bridge Matcher',
    summary: 'Correlates Uniswap V2/V3/Universal, 1inch, 0x, CoW, Wormhole, Stargate/LayerZero, Across, Hop, THORChain, plus Tether & Circle freeze events.',
    bullets: ['Marks deterministic vs inferred hops clearly', '1:1 wrapped asset parity (WETH, stETH, WBTC)', 'Historical USD valuation @ transaction timestamp'],
    route: '/wallet',
    cta: 'Trace Cross-Chain Flows',
  },
  {
    tag: 'CONTRACT & APPROVALS',
    badgeCls: 'bg-axon-green/10 text-axon-green border-axon-green/30',
    title: 'Bytecode L0/L3/L5/L6 & Approval Revoke',
    summary: 'Combines Sourcify lookup (L0), a pure-Python PUSH1..32 EVM bytecode disassembler (L3), GoPlus security (L5), and EIP-1967 proxy slot inspection (L6).',
    bullets: ['No fake Slither/Mythril claims', 'Extracts drainer selectors (permit, setApprovalForAll)', 'Builds unsigned approve(spender, 0) revoke calldata'],
    route: '/contract',
    cta: 'Inspect Smart Contract',
  },
  {
    tag: 'COURT INTEGRITY',
    badgeCls: 'bg-axon-cyan/10 text-axon-cyan border-axon-cyan/30',
    title: 'Evidence Vault, Ed25519, TSA & BSA s.63',
    summary: 'Captures immutable raw provider payloads with SHA-256 digests, builds Merkle inclusion proofs, signs digests with Ed25519, and anchors via RFC 3161 TSA.',
    bullets: ['Hash-chained append-only AuditLog middleware', 'RFC 3161 FreeTSA DER TimeStampReq client', 'Downloadable BSA 2023 Section 63(4) certificate PDF'],
    route: '/verify',
    cta: 'Verify Report Hash',
  },
  {
    tag: 'CASES & WATCHLISTS',
    badgeCls: 'bg-axon-purple/10 text-axon-purple border-axon-purple/30',
    title: 'Case Dossiers, STIX 2.1 & Live Watchlists',
    summary: 'Organize multi-entity investigations, monitor addresses for outgoing sweeps or sanctioned counterparties, sync US Treasury OFAC SDN lists, and export STIX 2.1 / ZIP bundles.',
    bullets: ['13,518+ seeded malicious wallets & threat actors', 'RBAC roles (viewer -> admin), JWT & OIDC JWKS SSO', 'Python SDK (axon_py) & axon-verify CLI'],
    route: '/watchlists',
    cta: 'Open Watchlists',
  },
];

const UPSTREAM_APIS = [
  { name: 'Etherscan v2', scope: 'EVM (7 chains)', auth: 'API Key Pool', role: 'Native, internal, ERC-20 txs, verified source, Approval logs, receipts' },
  { name: 'Alchemy JSON-RPC', scope: 'ETH Mainnet / L2s', auth: 'Path Key', role: 'Live ETH balance, eth_getCode runtime bytecode, EIP-1967 proxy slots' },
  { name: 'Bitquery v2 & v1', scope: 'Multi-Chain EVM', auth: 'OAuth2 / ory_at_', role: 'Indexed EVM.Transfers sender/receiver GraphQL fallback & evidence capture' },
  { name: 'GoPlus & Sourcify v2', scope: 'Smart Contracts', auth: 'Public REST', role: 'L0 independent contract verification & L5 honeypot/tax/privilege checks' },
  { name: 'Blockstream / Mempool', scope: 'Bitcoin UTXO', auth: 'Public REST', role: 'Redundant UTXO stats, tx history, fees & spend graphs' },
  { name: 'Helius / Solana RPC', scope: 'Solana SPL', auth: 'API Key / Public', role: 'Balances, SPL token accounts, ATA owner resolution, tx signatures' },
  { name: 'TronGrid', scope: 'TRON / TRC-20', auth: 'Optional Key', role: 'TRX balances, frozen energy, USDT TRC-20 trace normalization' },
  { name: 'DefiLlama & CoinGecko', scope: 'Pricing Oracle', auth: 'Public / Demo Key', role: '5-min spot cache & exact historical USD pricing cached in DB' },
  { name: 'Frankfurter / Open ER', scope: 'FX Rates', auth: 'Public REST', role: 'ECB historical & live USD -> INR conversion' },
  { name: 'Openchain 4byte', scope: 'Calldata Decoder', auth: 'Public REST', role: 'Batch 50-signature EVM calldata method decoder' },
  { name: 'Groq (qwen / gpt-oss)', scope: 'LLM Assist Only', auth: '3-Key Rotation', role: 'Narrative summaries & Adversarial synthesis (never authoritative verdict)' },
  { name: 'OFAC SDN & FreeTSA', scope: 'Sanctions & TSA', auth: 'Public CSV / DER', role: 'Treasury sanctions sync & RFC 3161 ASN.1 DER trusted timestamps' },
];

const ARCHITECTURE_MODULES = [
  {
    layer: 'Core Forensic Engines',
    path: 'backend/core/',
    items: [
      ['taint.py', 'FifoLedger deque queues, Haircut clean dilution, Poison binary spread, exchange subpoena circuit breaker'],
      ['swaps_bridges.py', '13 DEX routers, 15 bridges, paired swap legs, ±5% / <=3600s cross-chain matching, USDT/USDC freeze topics'],
      ['detectors.py', 'Peel chain, ping-pong layering, rapid cashout (<30m), dormancy spike (>=30d), poisoning, smurfing, Tornado windowing'],
      ['cluster_evidence.py', 'Union-Find connected components + NetworkX PageRank hub scores on shared gas/sweep evidence edges'],
      ['contract_bytecode.py', 'Pure-Python PUSH1..32 EVM bytecode disassembler, PUSH4 selector matcher & EIP-1967 proxy probe'],
      ['approvals.py', 'ERC-20 Approval / NFT ApprovalForAll scanner + ABI-encoded approve(spender, 0) calldata builder'],
      ['pricing.py', 'DefiLlama + CoinGecko historical USD price lookup, HistoricalPriceCache DB persistence & Frankfurter FX'],
    ],
  },
  {
    layer: 'Integrity, Security & Queue',
    path: 'backend/core/',
    items: [
      ['evidence_vault.py', 'RFC 8785-style canonical JSON, SHA-256 EvidenceObject persistence, binary Merkle root + inclusion proofs, Ed25519 sign/verify'],
      ['audit.py', 'Mutex-serialized (_AUDIT_WRITE_LOCK) append-only hash-chained AuditLog preventing concurrent prev_hash races'],
      ['rfc3161.py', 'Pure-Python ASN.1 DER TimeStampReq builder + FreeTSA/custom TSA HTTP verification client'],
      ['bsa63.py', 'ReportLab statutory Bharatiya Sakshya Adhiniyam 2023 s.63(4) certificate PDF generator'],
      ['auth.py', 'PBKDF2 passwords, HS256 JWT tokens, OIDC JWKS RS256 verification, scoped API keys, viewer..admin RBAC, org tenancy'],
      ['scan_jobs.py', 'Async SSE ScanJobManager with cooperative cancel & optional Redis 7 job state synchronization'],
      ['http_client.py', 'Event-loop-aware pooled httpx.AsyncClient with per-provider semaphores, throttles & circuit breakers'],
    ],
  },
  {
    layer: 'Chain Scorers, Exporters & CLI/SDK',
    path: 'backend/modules/ & packages/',
    items: [
      ['wallet_scorer.py / btc_scorer.py / sol_scorer.py / tron_scorer.py', '5-layer L1–L5 behavioral engines cleanly normalizing EVM, UTXO, Base58, and TRON 41-hex/T addresses'],
      ['contract_scanner.py & report_generator.py', 'Multi-layer contract risk correlator & ReportLab CoC PDF generator embedding signature + Merkle metadata'],
      ['export_stix.py & labels_sync.py', 'STIX 2.1 indicator/report bundles, Case Evidence ZIP archives, OFAC SDN CSV parser & Reactor/TRM CSV importer'],
      ['cli/axon_verify.py & axon_py/axon_client.py', 'Standalone integrity verification CLI and synchronous Python SDK client'],
    ],
  },
];

export default function Overview() {
  const [activeTab, setActiveTab] = useState(TABS.FEATURES);

  return (
    <div className="max-w-6xl mx-auto space-y-8 animate-fade-in pb-16">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 border-b border-axon-border pb-6">
        <div>
          <div className="flex items-center gap-3 mb-2">
            <span className="px-3 py-1 text-xs font-mono font-bold tracking-widest text-axon-cyan bg-axon-cyan/10 border border-axon-cyan/30 rounded-full">
              AXON v3.0 SYSTEM GUIDE
            </span>
            <span className="px-2.5 py-1 text-[10px] font-mono text-axon-green bg-axon-green/10 border border-axon-green/30 rounded-full">
              25 TESTS PASSING · 22 SCHEMA TABLES
            </span>
          </div>
          <h1 className="text-4xl font-extrabold text-white tracking-tight">
            Platform Overview & Technical Insider
          </h1>
          <p className="text-axon-text-muted mt-2 text-base max-w-3xl">
            Open, reproducible cryptocurrency tracing and court-defensible evidence generation — split clearly into an investigator feature guide and a full technical architecture reference.
          </p>
        </div>
        <div className="flex gap-2 shrink-0">
          <Link to="/wallet" className="axon-button axon-button-primary px-4 py-2 text-xs font-bold">
            Start Investigation
          </Link>
          <Link to="/verify" className="axon-button px-4 py-2 text-xs border-axon-border text-axon-text-muted hover:text-white">
            Verify Report
          </Link>
        </div>
      </div>

      {/* Primary Two-Part Switcher + Roadmap */}
      <div className="flex flex-wrap gap-2 p-1.5 bg-axon-card/40 border border-axon-border rounded-xl max-w-3xl">
        <button
          type="button"
          onClick={() => setActiveTab(TABS.FEATURES)}
          className={`flex-1 min-w-[180px] py-3 px-4 text-sm font-semibold rounded-lg transition-all flex items-center justify-center gap-2 ${
            activeTab === TABS.FEATURES
              ? 'bg-axon-cyan/15 text-axon-cyan border border-axon-cyan/30 shadow-glow-cyan'
              : 'text-axon-text-muted hover:text-white hover:bg-axon-card'
          }`}
        >
          <span>🧭</span> About AXON & Features
        </button>
        <button
          type="button"
          onClick={() => setActiveTab(TABS.INSIDER)}
          className={`flex-1 min-w-[180px] py-3 px-4 text-sm font-semibold rounded-lg transition-all flex items-center justify-center gap-2 ${
            activeTab === TABS.INSIDER
              ? 'bg-axon-purple/15 text-axon-purple border border-axon-purple/30'
              : 'text-axon-text-muted hover:text-white hover:bg-axon-card'
          }`}
        >
          <span>⚙️</span> Technical Full Insider
        </button>
        <button
          type="button"
          onClick={() => setActiveTab(TABS.ROADMAP)}
          className={`flex-1 min-w-[160px] py-3 px-4 text-sm font-semibold rounded-lg transition-all flex items-center justify-center gap-2 ${
            activeTab === TABS.ROADMAP
              ? 'bg-axon-green/15 text-axon-green border border-axon-green/30'
              : 'text-axon-text-muted hover:text-white hover:bg-axon-card'
          }`}
        >
          <span>🗺️</span> v3 Status & Roadmap
        </button>
      </div>

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* TAB 1: ABOUT AXON & FEATURES (WHAT IS AXON)                           */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === TABS.FEATURES && (
        <div className="space-y-8 animate-fade-in">
          {/* End-to-End Investigator Workflow */}
          <div className="glass-panel p-6 space-y-5">
            <div>
              <h2 className="text-xl font-bold text-white flex items-center gap-2">
                <span className="w-1.5 h-5 bg-axon-cyan rounded-full" />
                What is AXON & How an Investigation Flows
              </h2>
              <p className="text-sm text-axon-text-muted mt-1">
                Built for cyber cells, forensic labs, compliance analysts, and smart-contract responders: every score links back to deterministic on-chain metrics and raw hashed API payloads rather than black-box guesses.
              </p>
            </div>
            <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-3">
              {WORKFLOW_STEPS.map((s) => (
                <div key={s.step} className="bg-axon-bg border border-axon-border rounded-xl p-4">
                  <div className="text-[11px] font-mono font-bold text-axon-cyan mb-1">STEP {s.step}</div>
                  <div className="font-bold text-white text-sm mb-1">{s.title}</div>
                  <p className="text-xs text-axon-text-muted leading-relaxed">{s.detail}</p>
                </div>
              ))}
            </div>
          </div>

          {/* 6 Feature Suites */}
          <div className="grid md:grid-cols-2 gap-6">
            {FEATURE_CARDS.map((f) => (
              <div key={f.title} className="glass-panel p-6 flex flex-col justify-between gap-4 hover:border-axon-border-light transition-colors">
                <div className="space-y-3">
                  <span className={`inline-block px-2.5 py-0.5 text-[10px] font-mono font-bold rounded border ${f.badgeCls}`}>
                    {f.tag}
                  </span>
                  <h3 className="text-lg font-bold text-white">{f.title}</h3>
                  <p className="text-sm text-axon-text-muted leading-relaxed">{f.summary}</p>
                  <ul className="space-y-1.5 pt-1">
                    {f.bullets.map((b) => (
                      <li key={b} className="text-xs font-mono text-axon-text-dim flex items-start gap-2">
                        <span className="text-axon-cyan mt-0.5">▸</span>
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className="pt-2 border-t border-axon-border/50">
                  <Link to={f.route} className="text-xs font-mono font-bold text-axon-cyan hover:underline">
                    {f.cta} →
                  </Link>
                </div>
              </div>
            ))}
          </div>

          {/* Honest Safeguards Banner */}
          <div className="p-5 rounded-xl border border-axon-orange/30 bg-axon-orange/5 space-y-2">
            <div className="text-xs font-mono font-bold uppercase tracking-wider text-axon-orange">
              Forensic Non-Negotiables
            </div>
            <div className="grid md:grid-cols-3 gap-4 text-xs text-axon-text-muted">
              <div><strong className="text-white">LLM is Assist-Only:</strong> Groq/xAI/OpenRouter narratives summarize deterministic outputs and never decide risk verdicts.</div>
              <div><strong className="text-white">Inferred vs Deterministic Tagged:</strong> Swaps and probabilistic mixer/bridge heuristics are marked explicitly alongside deterministic tx hops.</div>
              <div><strong className="text-white">Zero Simulated Compilers:</strong> Contract checks clearly show Sourcify L0, Bytecode L3, GoPlus L5 & EIP-1967 L6 without faking Slither/Mythril output.</div>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* TAB 2: TECHNICAL FULL INSIDER                                          */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === TABS.INSIDER && (
        <div className="space-y-8 animate-fade-in">
          {/* Runtime Stack Summary */}
          <div className="glass-panel p-6 space-y-4">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="w-1.5 h-5 bg-axon-purple rounded-full" />
              System Topology & Stack
            </h2>
            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs font-mono">
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4">
                <div className="text-axon-cyan font-bold mb-1">API & Async Layer</div>
                <div className="text-white">FastAPI 0.115 + Python 3.13</div>
                <div className="text-axon-text-dim mt-1">SSE streams, slowapi limits, pooled httpx semaphores & circuit breakers</div>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4">
                <div className="text-axon-purple font-bold mb-1">Database & Migrations</div>
                <div className="text-white">PostgreSQL 16 + Alembic</div>
                <div className="text-axon-text-dim mt-1">22 ORM tables; safe SQLite fallback when remote DB unreachable</div>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4">
                <div className="text-axon-orange font-bold mb-1">Cryptography & Proof</div>
                <div className="text-white">Ed25519 · Merkle · RFC 3161</div>
                <div className="text-axon-text-dim mt-1">Canonical JSON, mutex-locked AuditLog hash chain, BSA s.63 PDFs</div>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4">
                <div className="text-axon-green font-bold mb-1">Infra & Export</div>
                <div className="text-white">Docker · Redis 7 · S3 · STIX</div>
                <div className="text-axon-text-dim mt-1">TimescaleDB + SeaweedFS S3, STIX 2.1 bundles, Evidence ZIP, SDK/CLI</div>
              </div>
            </div>
          </div>

          {/* Mathematical / Algorithmic Formulas */}
          <div className="glass-panel p-6 space-y-4">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="w-1.5 h-5 bg-axon-cyan rounded-full" />
              Forensic Algorithms & Invariants
            </h2>
            <div className="grid md:grid-cols-2 gap-4 text-xs">
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4 space-y-2">
                <div className="font-mono font-bold text-axon-cyan">L1–L5 Deterministic Correlator</div>
                <p className="text-axon-text-muted">Equal-weighted base <code>round(0.25 * (L1 + L2 + L3 + L4))</code> amplified when orthogonal axes exceed 25 (<code>+8</code> at 2 axes, <code>+15</code> at 3, <code>+25</code> at 4), with minimum <code>85</code> floor when high-confidence attribution (<code>L4 &gt;= 80</code>) aligns with behavioral telemetry.</p>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4 space-y-2">
                <div className="font-mono font-bold text-axon-purple">FifoLedger & Haircut Conservation</div>
                <p className="text-axon-text-muted">`FifoLedger` tracks `(amount, taint_fraction, origin_tx)` lots strictly oldest-first. `Haircut` credits external clean liquidity into intermediate totals so dilution is exact while enforcing `sum(tainted_out) {'<='} initial_seed`.</p>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4 space-y-2">
                <div className="font-mono font-bold text-axon-orange">PUSH1..PUSH32 Bytecode Disassembler</div>
                <p className="text-axon-text-muted">Walks EVM bytecode skipping exact `op - 0x5f` immediate operand bytes so constant data (`0xff * 32`) never creates false `SELFDESTRUCT` or `DELEGATECALL` hits while extracting `PUSH4` selectors.</p>
              </div>
              <div className="bg-axon-bg border border-axon-border rounded-lg p-4 space-y-2">
                <div className="font-mono font-bold text-axon-green">Merkle, Ed25519, RFC 3161 & Audit Chain</div>
                <p className="text-axon-text-muted">Each report binds payload SHA-256 + sorted evidence Merkle root + Ed25519 signature + optional DER `TimeStampResp`. Mutating endpoints serialize via `_AUDIT_WRITE_LOCK` onto `row_hash = sha256(prev_hash | payload)`.</p>
              </div>
            </div>
          </div>

          {/* All Upstream APIs Table */}
          <div className="glass-panel p-6 space-y-4">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="w-1.5 h-5 bg-axon-orange rounded-full" />
              Upstream APIs & Data Sources ({UPSTREAM_APIS.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs font-mono">
                <thead>
                  <tr className="border-b border-axon-border text-left text-axon-text-dim uppercase">
                    <th className="py-2 pr-4">Provider</th>
                    <th className="py-2 pr-4">Coverage</th>
                    <th className="py-2 pr-4">Auth</th>
                    <th className="py-2 pr-4">Role in AXON</th>
                  </tr>
                </thead>
                <tbody>
                  {UPSTREAM_APIS.map((api) => (
                    <tr key={api.name} className="border-b border-axon-border/40">
                      <td className="py-2.5 pr-4 font-bold text-white whitespace-nowrap">{api.name}</td>
                      <td className="py-2.5 pr-4 text-axon-cyan whitespace-nowrap">{api.scope}</td>
                      <td className="py-2.5 pr-4 text-axon-purple whitespace-nowrap">{api.auth}</td>
                      <td className="py-2.5 pr-4 text-axon-text-muted font-sans">{api.role}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Backend Modules Breakdown */}
          <div className="glass-panel p-6 space-y-6">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="w-1.5 h-5 bg-axon-green rounded-full" />
              Backend Modules Directory
            </h2>
            {ARCHITECTURE_MODULES.map((group) => (
              <div key={group.layer} className="space-y-3">
                <div className="flex items-center justify-between border-b border-axon-border pb-2">
                  <span className="text-sm font-bold text-white">{group.layer}</span>
                  <span className="text-[11px] font-mono text-axon-text-dim">{group.path}</span>
                </div>
                <div className="grid md:grid-cols-2 gap-3">
                  {group.items.map(([fname, desc]) => (
                    <div key={fname} className="bg-axon-bg border border-axon-border/70 rounded-lg p-3">
                      <div className="font-mono text-xs font-bold text-axon-cyan mb-1">{fname}</div>
                      <div className="text-xs text-axon-text-muted leading-relaxed">{desc}</div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════════ */}
      {/* TAB 3: v3 STATUS & ROADMAP                                             */}
      {/* ══════════════════════════════════════════════════════════════════════ */}
      {activeTab === TABS.ROADMAP && (
        <div className="glass-panel p-6 space-y-6 animate-fade-in">
          <div>
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="w-1.5 h-5 bg-axon-green rounded-full" />
              AXON v3 Delivery Matrix
            </h2>
            <p className="text-sm text-axon-text-muted mt-1">
              Transparent view of shipped v3 capabilities versus future heavy on-prem/ML extensions.
            </p>
          </div>
          <div className="space-y-4">
            {[
              {
                title: 'v3.0 Foundation, Infra & Auth',
                status: 'SHIPPED',
                color: 'text-axon-green bg-axon-green/10 border-axon-green/30',
                items: [
                  'PostgreSQL 16 + TimescaleDB + Alembic (22 tables) with resilient SQLite fallback',
                  'Docker Compose stack (api, web, postgres, redis, SeaweedFS S3)',
                  'HS256 JWT, OIDC JWKS SSO exchange, scoped API keys, RBAC & org tenancy',
                  'Mutex-locked hash-chained AuditLog verified against 50 parallel concurrent writes',
                ],
              },
              {
                title: 'v3.0 Forensic Tracing, Bytecode & Evidence Integrity',
                status: 'SHIPPED',
                color: 'text-axon-green bg-axon-green/10 border-axon-green/30',
                items: [
                  'Poison, Haircut & FIFO taint models + Hypothesis property tests + Bybit 2025 golden case',
                  'DEX swap & bridge matchers + historical DefiLlama/CoinGecko USD + Frankfurter INR FX',
                  'L0 Sourcify, L3 PUSH1..32 bytecode disassembler, L5 GoPlus, L6 EIP-1967 proxy & Approval Revoke',
                  'Ed25519 signatures, Merkle inclusion proofs, RFC 3161 FreeTSA, BSA 2023 s.63 PDF, STIX 2.1, Case ZIP, SDK & CLI',
                ],
              },
              {
                title: 'Optional Enterprise / On-Prem Extensions',
                status: 'EXTENSIBLE ADD-ONS',
                color: 'text-axon-cyan bg-axon-cyan/10 border-axon-cyan/30',
                items: [
                  'Isolated Docker sandboxes for full Solidity compiler AST Slither, Mythril SMT & Foundry Anvil buy/sell simulation',
                  'Dedicated Neo4j / Memgraph projection & WebGL Sigma.js 10k-node graph canvas',
                  'Time-split benchmarked LightGBM / GraphSAGE ML scoring pipeline via MLflow',
                  'Manifest V3 browser extension & self-hosted Electrs Bitcoin / local Ollama air-gapped LLM mode',
                ],
              },
            ].map((phase) => (
              <div key={phase.title} className="bg-axon-bg border border-axon-border rounded-xl p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-base font-bold text-white">{phase.title}</h3>
                  <span className={`px-2.5 py-0.5 text-[10px] font-mono font-bold rounded border ${phase.color}`}>{phase.status}</span>
                </div>
                <ul className="space-y-1.5">
                  {phase.items.map((it) => (
                    <li key={it} className="text-xs text-axon-text-muted flex items-start gap-2">
                      <span className="text-axon-cyan">▪</span>
                      <span>{it}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
