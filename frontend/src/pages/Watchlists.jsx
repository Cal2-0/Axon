import React, { useEffect, useState } from 'react';
import {
  ackWatchlistAlert,
  createWatchlist,
  deleteWatchlist,
  evaluateWatchlist,
  listWatchlistAlerts,
  listWatchlists,
} from '../api/axon';

export default function Watchlists() {
  const [rules, setRules] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [evaluatingId, setEvaluatingId] = useState(null);
  const [form, setForm] = useState({
    address: '',
    chain: 'ETH',
    label: '',
    rule_type: 'outgoing_tx',
    threshold_usd: 1000,
    webhook_url: '',
  });
  const [msg, setMsg] = useState('');

  const refreshWatchlists = async () => {
    try {
      const [r, a] = await Promise.all([listWatchlists(), listWatchlistAlerts()]);
      setRules(r || []);
      setAlerts(a || []);
    } catch (e) {
      setMsg(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    Promise.all([listWatchlists(), listWatchlistAlerts()])
      .then(([r, a]) => {
        if (!active) return;
        setRules(r || []);
        setAlerts(a || []);
      })
      .catch((e) => {
        if (active) setMsg(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!form.address.trim()) return;
    setMsg('');
    try {
      await createWatchlist(form);
      setForm({ ...form, address: '', label: '' });
      await refreshWatchlists();
    } catch (err) {
      setMsg(err.message);
    }
  };

  const handleEvaluate = async (ruleId) => {
    setEvaluatingId(ruleId);
    setMsg('');
    try {
      const res = await evaluateWatchlist(ruleId);
      setMsg(`Evaluated ${res.checked_transfers} transfers — ${res.new_alerts.length} new alert(s).`);
      await refreshWatchlists();
    } catch (err) {
      setMsg(err.message);
    } finally {
      setEvaluatingId(null);
    }
  };

  const handleDelete = async (ruleId) => {
    await deleteWatchlist(ruleId);
    await refreshWatchlists();
  };

  const handleAck = async (alertId) => {
    await ackWatchlistAlert(alertId);
    await refreshWatchlists();
  };

  return (
    <div className="max-w-6xl mx-auto space-y-8 animate-fade-in pb-16">
      <div className="border-b border-axon-border pb-6">
        <span className="px-3 py-1 text-xs font-mono font-bold tracking-widest text-axon-cyan bg-axon-cyan/10 border border-axon-cyan/30 rounded-full">
          MONITORING & ALERTS
        </span>
        <h1 className="text-3xl font-extrabold text-white mt-3">Watchlists & Evidence Alerts</h1>
        <p className="text-axon-text-muted text-sm mt-1">
          Track suspect wallets for outgoing sweeps, exchange/mixer touches, or sanctioned counterparty activity. Every alert is SHA-256 hashed.
        </p>
      </div>

      {msg && (
        <div className="p-3 rounded-lg border border-axon-cyan/30 bg-axon-cyan/10 text-axon-cyan text-xs font-mono">
          {msg}
        </div>
      )}

      <form onSubmit={handleCreate} className="glass-panel p-6 space-y-4">
        <div className="text-xs font-bold uppercase tracking-wider text-axon-text-dim">Create Watchlist Rule</div>
        <div className="grid md:grid-cols-3 gap-4">
          <input
            type="text"
            value={form.address}
            onChange={(e) => setForm({ ...form, address: e.target.value })}
            placeholder="0x... or TRON / BTC address"
            className="bg-axon-input border border-axon-border rounded-lg px-3 py-2 text-sm font-mono text-white"
            required
          />
          <input
            type="text"
            value={form.label}
            onChange={(e) => setForm({ ...form, label: e.target.value })}
            placeholder="Case or actor label (e.g. Bybit Drainer)"
            className="bg-axon-input border border-axon-border rounded-lg px-3 py-2 text-sm text-white"
          />
          <select
            value={form.rule_type}
            onChange={(e) => setForm({ ...form, rule_type: e.target.value })}
            className="bg-axon-input border border-axon-border rounded-lg px-3 py-2 text-sm font-mono text-white"
          >
            <option value="outgoing_tx">Any Outgoing Transfer</option>
            <option value="exchange_mixer">Touches Known Exchange / Mixer</option>
            <option value="sanctioned">Touches Sanctioned Entity</option>
          </select>
        </div>
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <input
            type="url"
            value={form.webhook_url}
            onChange={(e) => setForm({ ...form, webhook_url: e.target.value })}
            placeholder="Optional Slack / Webhook URL"
            className="flex-1 min-w-[240px] bg-axon-input border border-axon-border rounded-lg px-3 py-2 text-xs font-mono text-white"
          />
          <button type="submit" className="axon-button axon-button-primary px-5 py-2 text-xs font-bold">
            + Add Watchlist Rule
          </button>
        </div>
      </form>

      <div className="glass-panel p-6">
        <h2 className="text-sm font-bold uppercase tracking-wider text-white mb-4">Active Rules ({rules.length})</h2>
        {loading ? (
          <div className="text-xs font-mono text-axon-text-dim">Loading...</div>
        ) : rules.length === 0 ? (
          <div className="text-xs font-mono text-axon-text-dim">No watchlist rules configured yet.</div>
        ) : (
          <div className="space-y-3">
            {rules.map((r) => (
              <div key={r.id} className="bg-axon-bg border border-axon-border rounded-lg p-4 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="font-bold text-white text-sm">{r.label} <span className="text-[10px] font-mono px-2 py-0.5 bg-axon-cyan/10 text-axon-cyan rounded ml-2">{r.rule_type}</span></div>
                  <div className="font-mono text-xs text-axon-text-muted mt-1">{r.address} ({r.chain})</div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={evaluatingId === r.id}
                    onClick={() => handleEvaluate(r.id)}
                    className="axon-button px-3 py-1.5 text-xs bg-axon-cyan/10 border-axon-cyan/40 text-axon-cyan hover:bg-axon-cyan hover:text-black"
                  >
                    {evaluatingId === r.id ? 'Checking...' : 'Evaluate Now'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(r.id)}
                    className="axon-button px-3 py-1.5 text-xs bg-red-500/10 border-red-500/30 text-red-400"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="glass-panel p-6">
        <h2 className="text-sm font-bold uppercase tracking-wider text-white mb-4">Alert Feed ({alerts.length})</h2>
        {alerts.length === 0 ? (
          <div className="text-xs font-mono text-axon-text-dim">No alerts triggered yet.</div>
        ) : (
          <div className="space-y-3">
            {alerts.map((a) => (
              <div key={a.id} className="bg-axon-bg border border-axon-border rounded-lg p-4 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 text-[10px] font-mono font-bold bg-red-500/20 text-red-400 rounded">{a.severity}</span>
                    <span className="text-sm font-semibold text-white">{a.summary}</span>
                  </div>
                  <div className="text-[11px] font-mono text-axon-text-dim mt-1">
                    Tx: {a.tx_hash} · Evidence SHA-256: {a.evidence_hash.slice(0, 16)}...
                  </div>
                </div>
                {!a.acknowledged ? (
                  <button type="button" onClick={() => handleAck(a.id)} className="axon-button px-3 py-1 text-xs border-axon-green/40 text-axon-green">
                    Acknowledge
                  </button>
                ) : (
                  <span className="text-[10px] font-mono text-axon-green">ACKNOWLEDGED</span>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
