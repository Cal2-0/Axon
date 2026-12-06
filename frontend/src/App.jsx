import React, { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter as Router, Routes, Route, NavLink, Navigate } from 'react-router-dom';
import { checkApiHealth, getIntelStats } from './api/axon';
import ErrorBoundary from './components/ErrorBoundary';

// Route-level code splitting to keep initial bundle lean
const Overview = lazy(() => import('./pages/Overview'));
const WalletInvestigation = lazy(() => import('./pages/WalletInvestigation'));
const ContractInvestigation = lazy(() => import('./pages/ContractInvestigation'));
const IntelligenceDatabases = lazy(() => import('./pages/IntelligenceDatabases'));
const AddressIntelligence = lazy(() => import('./pages/AddressIntelligence'));
const NotFound = lazy(() => import('./pages/NotFound'));
const BulkInvestigation = lazy(() => import('./pages/BulkInvestigation'));
const Cases = lazy(() => import('./pages/Cases'));
const CaseDashboard = lazy(() => import('./pages/CaseDashboard'));
const Logs = lazy(() => import('./pages/Logs'));
const DemoSamples = lazy(() => import('./pages/DemoSamples'));
const VerifyReport = lazy(() => import('./pages/VerifyReport'));
const Watchlists = lazy(() => import('./pages/Watchlists'));

function RouteLoader() {
  return (
    <div className="flex items-center justify-center h-64">
      <div className="flex items-center gap-3 text-axon-cyan font-mono text-xs tracking-widest uppercase">
        <span className="w-4 h-4 border-2 border-axon-cyan border-t-transparent rounded-full animate-spin" />
        Loading module...
      </div>
    </div>
  );
}

function AxonLogo({ size = 36 }) {
  return (
    <div className="relative" style={{ width: size, height: size }}>
      <svg viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-full h-full">
        <circle cx="24" cy="24" r="22" stroke="url(#logoGrad)" strokeWidth="1.5" opacity="0.4" />
        <circle cx="24" cy="24" r="18" fill="#0a0f1a" stroke="url(#logoGrad)" strokeWidth="0.8" opacity="0.6" />
        <path d="M14 12L24 24M24 24L34 36M24 24L34 12M24 24L14 36" stroke="url(#logoGrad)" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" />
        <line x1="14" y1="24" x2="10" y2="24" stroke="#22d3ee" strokeWidth="1" opacity="0.5" strokeLinecap="round" />
        <line x1="34" y1="24" x2="38" y2="24" stroke="#a78bfa" strokeWidth="1" opacity="0.5" strokeLinecap="round" />
        <line x1="24" y1="14" x2="24" y2="10" stroke="#22d3ee" strokeWidth="1" opacity="0.5" strokeLinecap="round" />
        <line x1="24" y1="34" x2="24" y2="38" stroke="#a78bfa" strokeWidth="1" opacity="0.5" strokeLinecap="round" />
        <circle cx="14" cy="12" r="1.5" fill="#22d3ee" opacity="0.8" />
        <circle cx="34" cy="12" r="1.5" fill="#a78bfa" opacity="0.8" />
        <circle cx="14" cy="36" r="1.5" fill="#a78bfa" opacity="0.8" />
        <circle cx="34" cy="36" r="1.5" fill="#22d3ee" opacity="0.8" />
        <circle cx="24" cy="24" r="2.5" fill="#22d3ee" opacity="0.9">
          <animate attributeName="opacity" values="0.9;0.4;0.9" dur="3s" repeatCount="indefinite" />
        </circle>
        <defs>
          <linearGradient id="logoGrad" x1="8" y1="8" x2="40" y2="40">
            <stop offset="0%" stopColor="#22d3ee" />
            <stop offset="50%" stopColor="#a78bfa" />
            <stop offset="100%" stopColor="#22d3ee" />
          </linearGradient>
        </defs>
      </svg>
    </div>
  );
}

function TelemetryBar({ apiHealth, intelStats }) {
  const [clock, setClock] = useState(() => new Date().toISOString().slice(11, 19) + ' UTC');

  useEffect(() => {
    const timer = setInterval(() => {
      setClock(new Date().toISOString().slice(11, 19) + ' UTC');
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const healthValues = Object.values(apiHealth);
  const onlineCount = healthValues.filter(v => v === true).length;
  const totalApis = healthValues.length;
  const allChecking = healthValues.every(v => v === null);

  const metrics = [
    {
      label: 'PROVIDERS',
      value: allChecking ? 'CHECKING...' : `${onlineCount}/${totalApis} ONLINE`,
      color: allChecking ? 'text-axon-text-dim' : onlineCount >= 3 ? 'text-axon-green' : 'text-axon-orange',
    },
    {
      label: 'FLAGGED WALLETS',
      value: intelStats ? intelStats.malicious_wallets.toLocaleString() : '—',
      color: 'text-red-400',
    },
    {
      label: 'EXCHANGES',
      value: intelStats ? intelStats.exchange_wallets.toLocaleString() : '—',
      color: 'text-axon-cyan',
    },
    {
      label: 'MIXERS',
      value: intelStats ? intelStats.known_mixers.toLocaleString() : '—',
      color: 'text-axon-purple',
    },
    {
      label: 'THREAT ACTORS',
      value: intelStats ? intelStats.threat_actors.toLocaleString() : '—',
      color: 'text-axon-orange',
    },
  ];

  return (
    <div className="h-10 bg-axon-surface/60 backdrop-blur-sm border-b border-axon-border flex items-center px-4 gap-1 overflow-x-auto shrink-0" id="metrics-bar">
      <div className="flex items-center gap-1.5 mr-3">
        <span className={`w-1.5 h-1.5 rounded-full ${onlineCount > 0 ? 'bg-axon-green animate-pulse-slow' : 'bg-axon-text-dim'}`} />
        <span className="text-[10px] font-mono text-axon-text-dim uppercase tracking-wider">TELEMETRY</span>
      </div>
      <div className="flex items-center gap-5 flex-1">
        {metrics.map(m => (
          <div key={m.label} className="flex items-center gap-1.5 whitespace-nowrap">
            <span className="text-[10px] text-axon-text-dim font-mono">{m.label}</span>
            <span className={`text-[11px] font-mono font-bold ${m.color}`}>{m.value}</span>
          </div>
        ))}
      </div>
      <div className="flex items-center gap-2 text-[10px] text-axon-text-dim font-mono shrink-0">
        <span className="px-2 py-0.5 bg-axon-card border border-axon-border rounded text-axon-cyan">v3.0</span>
        <span>{clock}</span>
      </div>
    </div>
  );
}

function AppLayout() {
  const [apiHealth, setApiHealth] = useState({
    Etherscan: null,
    Alchemy: null,
    GoPlus: null,
    DefiLlama: null,
    Groq: null,
  });
  const [intelStats, setIntelStats] = useState(null);

  useEffect(() => {
    let active = true;
    const fetchTelemetry = async () => {
      try {
        const [health, stats] = await Promise.allSettled([checkApiHealth(), getIntelStats()]);
        if (!active) return;
        if (health.status === 'fulfilled') {
          setApiHealth(health.value);
        } else {
          setApiHealth({ Etherscan: false, Alchemy: false, GoPlus: false, DefiLlama: false, Groq: false });
        }
        if (stats.status === 'fulfilled') {
          setIntelStats(stats.value);
        }
      } catch (err) {
        console.error('Failed to fetch telemetry:', err);
      }
    };
    fetchTelemetry();
    const interval = setInterval(fetchTelemetry, 30000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, []);

  return (
    <div className="flex h-screen overflow-hidden animate-fade-in">
      {/* Sidebar */}
      <aside className="w-64 bg-axon-surface border-r border-axon-border flex flex-col z-20 shrink-0">
        <div className="p-5 border-b border-axon-border flex items-center gap-3">
          <AxonLogo size={40} />
          <div>
            <div className="flex items-center gap-1.5">
              <span className="text-xl font-extrabold tracking-[0.3em] text-white" style={{ fontFamily: "'Inter', system-ui, sans-serif" }}>AXON</span>
            </div>
            <div className="text-[9px] text-axon-text-dim font-mono tracking-[0.25em] uppercase mt-0.5">
              Blockchain Intel
            </div>
          </div>
        </div>

        <nav className="flex-1 p-4 space-y-1 overflow-y-auto" aria-label="Main navigation">
          <div className="text-[10px] font-bold text-axon-text-dim uppercase tracking-widest mb-2 px-3 pt-2">General</div>

          <NavLink to="/overview" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
            Overview & Insider
          </NavLink>

          <NavLink to="/demo" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0 text-purple-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z" />
            </svg>
            Demo Samples
          </NavLink>

          <div className="text-[10px] font-bold text-axon-text-dim uppercase tracking-widest mb-2 px-3 pt-5">Investigation</div>

          <NavLink to="/wallet" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 10h18M7 15h1m4 0h1m-7 4h12a3 3 0 003-3V8a3 3 0 00-3-3H6a3 3 0 00-3 3v8a3 3 0 003 3z" />
            </svg>
            Wallet Investigation
          </NavLink>

          <NavLink to="/contract" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4" />
            </svg>
            Contract Investigation
          </NavLink>

          <NavLink to="/bulk" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 6h16M4 10h16M4 14h16M4 18h16" />
            </svg>
            Bulk Scanner
          </NavLink>

          <NavLink to="/logs" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
            Investigation Logs
          </NavLink>

          <NavLink to="/verify" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0 text-axon-cyan" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
            </svg>
            Verify Report
          </NavLink>

          <div className="text-[10px] font-bold text-axon-text-dim uppercase tracking-widest mb-2 px-3 pt-5">Intelligence</div>

          <NavLink to="/intel" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 7v10c0 2.21 3.582 4 8 4s8-1.79 8-4V7M4 7c0 2.21 3.582 4 8 4s8-1.79 8-4M4 7c0-2.21 3.582-4 8-4s8 1.79 8 4m0 5c0 2.21-3.582 4-8 4s-8-1.79-8-4" />
            </svg>
            Intelligence Databases
          </NavLink>

          <NavLink to="/address-intelligence" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0 text-axon-cyan" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" />
            </svg>
            Address Reference
          </NavLink>

          <div className="text-[10px] font-bold text-axon-text-dim uppercase tracking-widest mb-2 px-3 pt-5">Workspace</div>

          <NavLink to="/cases" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4" />
            </svg>
            <span className="flex-1">Cases</span>
          </NavLink>

          <NavLink to="/watchlists" className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}>
            <svg className="w-4 h-4 shrink-0 text-axon-orange" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
            </svg>
            <span className="flex-1">Watchlists</span>
          </NavLink>
        </nav>

        <div className="p-4 border-t border-axon-border">
          <div className="text-[10px] text-axon-text-dim font-bold uppercase tracking-wider mb-2">API Systems Health</div>
          <div className="space-y-1.5">
            {Object.entries(apiHealth).map(([api, status]) => (
              <div key={api} className="flex items-center justify-between">
                <span className="text-xs font-mono text-axon-text-muted">{api}</span>
                <div className="flex items-center gap-1.5">
                  <span className={`text-[10px] font-mono ${
                    status === null ? 'text-axon-text-dim' :
                    status ? 'text-axon-green' : 'text-red-400'
                  }`}>
                    {status === null ? 'WAIT' : status ? 'ONLINE' : 'OFFLINE'}
                  </span>
                  <span className={`w-1.5 h-1.5 rounded-full ${
                    status === null ? 'bg-axon-text-dim animate-pulse' :
                    status ? 'bg-axon-green shadow-glow-green' : 'bg-red-500 shadow-glow-red'
                  }`} />
                </div>
              </div>
            ))}
          </div>
          <div className="mt-4 text-[9px] text-axon-text-dim font-mono text-center opacity-50">
            AXON v3.0
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col overflow-hidden">
        <TelemetryBar apiHealth={apiHealth} intelStats={intelStats} />

        <main className="flex-1 overflow-y-auto p-8 relative">
          <ErrorBoundary>
            <Suspense fallback={<RouteLoader />}>
              <Routes>
                <Route path="/" element={<Navigate to="/wallet" replace />} />
                <Route path="/overview" element={<Overview />} />
                <Route path="/demo" element={<DemoSamples />} />
                <Route path="/wallet" element={<WalletInvestigation />} />
                <Route path="/contract" element={<ContractInvestigation />} />
                <Route path="/bulk" element={<BulkInvestigation />} />
                <Route path="/logs" element={<Logs />} />
                <Route path="/verify" element={<VerifyReport />} />
                <Route path="/intel" element={<IntelligenceDatabases />} />
                <Route path="/address-intelligence" element={<AddressIntelligence />} />
                <Route path="/cases" element={<Cases />} />
                <Route path="/cases/:caseId" element={<CaseDashboard />} />
                <Route path="/watchlists" element={<Watchlists />} />
                <Route path="/graph" element={<Navigate to="/wallet" replace />} />
                <Route path="*" element={<NotFound />} />
              </Routes>
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

function App() {
  return (
    <Router>
      <AppLayout />
    </Router>
  );
}

export default App;
