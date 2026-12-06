// src/api/axon.js — Unified, timeout-aware API client for Axon Backend
export const API_BASE =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  'https://axon-backend-rf6y.onrender.com';

const DEFAULT_TIMEOUT_MS = 30000;
const SCAN_TIMEOUT_MS = 120000;

function getAuthHeaders() {
  const envKey = import.meta.env.VITE_AXON_API_KEY;
  const storedKey = typeof window !== 'undefined' ? window.localStorage.getItem('axon_api_key') : null;
  const jwtToken = typeof window !== 'undefined' ? window.localStorage.getItem('axon_jwt_token') : null;
  const headers = {};
  const apiKey = envKey || storedKey;
  if (apiKey) headers['X-API-Key'] = apiKey;
  if (jwtToken) headers['Authorization'] = `Bearer ${jwtToken}`;
  return headers;
}

async function request(path, options = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  const headers = {
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    ...getAuthHeaders(),
    ...(options.headers || {}),
  };

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
      signal: options.signal || controller.signal,
    });

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const errJson = await response.json();
        detail = errJson?.detail || errJson?.message || detail;
      } catch {
        // Non-JSON error body
      }
      throw new Error(detail);
    }

    return response.json();
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s`, { cause: err });
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export const checkApiHealth = () => request('/health/apis', {}, 15000);

export const scanContract = (address, caseId = null, depth = 'quick', chainId = '1') =>
  request(
    '/scan/contract',
    {
      method: 'POST',
      body: JSON.stringify({ address, depth, case_id: caseId, chain_id: chainId }),
    },
    SCAN_TIMEOUT_MS
  );

export const scanWallet = (address, caseId = null, depth = 'quick') =>
  request(
    '/scan/wallet',
    {
      method: 'POST',
      body: JSON.stringify({ address, depth, case_id: caseId }),
    },
    SCAN_TIMEOUT_MS
  );

export const scanDeepDive = (entityType, evidenceContext) =>
  request(
    '/scan/deep-dive',
    {
      method: 'POST',
      body: JSON.stringify({ entity_type: entityType, evidence_context: evidenceContext }),
    },
    SCAN_TIMEOUT_MS
  );

export const getGraph = (address, hops = 2) =>
  request(`/graph/${encodeURIComponent(address)}?hops=${hops}`);

export const getCrossChainHoldings = (address) =>
  request(`/scan/wallet/${encodeURIComponent(address)}/cross-chain-holdings`, {}, 45000);

export const analyzeAddressFormat = (address) =>
  request(`/scan/chain-resolution/${encodeURIComponent(address)}`);

export const resolveChain = analyzeAddressFormat;

export const getIntelWallets = (query = '', page = 1, limit = 50, category = '', threat = '') => {
  const params = new URLSearchParams({ q: query, page, limit, category, threat });
  return request(`/intel/wallets?${params}`);
};

export const getIntelExchanges = (query = '') => {
  const params = new URLSearchParams({ q: query });
  return request(`/intel/exchanges?${params}`);
};

export const getIntelMixers = (query = '') => {
  const params = new URLSearchParams({ q: query });
  return request(`/intel/mixers?${params}`);
};

export const getIntelThreats = (query = '') => {
  const params = new URLSearchParams({ q: query });
  return request(`/intel/threats?${params}`);
};

export const getIntelBridges = (query = '') => {
  const params = new URLSearchParams({ q: query });
  return request(`/intel/bridges?${params}`);
};

export const getIntelStats = () => request('/intel/stats');

export const getAddressFormats = (query = '', family = '', supported = '') => {
  const params = new URLSearchParams();
  if (query) params.set('q', query);
  if (family) params.set('family', family);
  if (supported) params.set('supported', supported);
  return request(`/address-formats/?${params}`);
};

export const bulkScan = (addresses, caseId = null) =>
  request(
    '/scan/bulk',
    {
      method: 'POST',
      body: JSON.stringify({ addresses, case_id: caseId }),
    },
    SCAN_TIMEOUT_MS
  );

export const createCase = (title, description = '', priority = 'P2', category = 'General', assignedTo = '', tags = []) =>
  request('/cases/', {
    method: 'POST',
    body: JSON.stringify({ title, description, priority, category, assigned_to: assignedTo, tags }),
  });

export const listCases = () => request('/cases/');

export const getCase = (caseId) => request(`/cases/${caseId}`);

export const updateCase = (caseId, data) =>
  request(`/cases/${caseId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });

export const deleteCase = (caseId) =>
  request(`/cases/${caseId}`, { method: 'DELETE' });

export const addCaseNote = (caseId, content) =>
  request(`/cases/${caseId}/notes`, {
    method: 'POST',
    body: JSON.stringify({ content }),
  });

export const linkCaseEntity = (caseId, investigationLogId, notes = '') =>
  request(`/cases/${caseId}/entities`, {
    method: 'POST',
    body: JSON.stringify({ investigation_log_id: investigationLogId, notes }),
  });

export const removeCaseEntity = (caseId, logId) =>
  request(`/cases/${caseId}/entities/${logId}`, { method: 'DELETE' });

export const getCaseTimeline = (caseId) => request(`/cases/${caseId}/timeline`);

export const searchLogs = (query = '', page = 1, perPage = 25, entityType = '', riskLevel = '') => {
  const params = new URLSearchParams({ q: query, page, per_page: perPage });
  if (entityType) params.set('entity_type', entityType);
  if (riskLevel) params.set('risk_level', riskLevel);
  return request(`/logs/search?${params}`);
};

export const getCaseLogs = (caseId) => request(`/cases/${caseId}/logs`);

export const generateMasterReport = (caseId) =>
  request(`/cases/${caseId}/master-report`, { method: 'POST' }, SCAN_TIMEOUT_MS);

export const verifyReportById = (reportId) =>
  request(`/verify/${encodeURIComponent(reportId)}`);

export const verifyReportPayload = (reportId, payload = null, submittedHash = null) =>
  request('/verify/check', {
    method: 'POST',
    body: JSON.stringify({ report_id: reportId, payload, submitted_hash: submittedHash }),
  });

export const startScanJob = (address, kind = 'wallet', depth = 'quick', caseId = null, chainId = '1') =>
  request('/scan/jobs', {
    method: 'POST',
    body: JSON.stringify({ address, kind, depth, case_id: caseId, chain_id: chainId }),
  });

export const cancelScanJob = (jobId) =>
  request(`/scan/jobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' });

export const runTaintTrace = (address, model = 'fifo', maxHops = 3, chain = 'ETH') =>
  request(
    '/scan/trace/taint',
    {
      method: 'POST',
      body: JSON.stringify({ address, model, max_hops: maxHops, chain }),
    },
    SCAN_TIMEOUT_MS
  );

export const runFullTaintTrace = (address, model = 'fifo', maxHops = 3, chain = 'ETH') =>
  request(
    '/scan/trace/full',
    {
      method: 'POST',
      body: JSON.stringify({ address, model, max_hops: maxHops, chain }),
    },
    SCAN_TIMEOUT_MS
  );

export const getWalletApprovals = (address, chain = 'ETH') =>
  request(`/scan/approvals/${encodeURIComponent(address)}?chain=${encodeURIComponent(chain)}`, {}, SCAN_TIMEOUT_MS);

export const timestampReport = (reportId) =>
  request(`/verify/${encodeURIComponent(reportId)}/timestamp`, { method: 'POST' });

export const listWatchlists = () => request('/watchlists');
export const createWatchlist = (payload) =>
  request('/watchlists', { method: 'POST', body: JSON.stringify(payload) });
export const deleteWatchlist = (ruleId) =>
  request(`/watchlists/${encodeURIComponent(ruleId)}`, { method: 'DELETE' });
export const evaluateWatchlist = (ruleId) =>
  request(`/watchlists/${encodeURIComponent(ruleId)}/evaluate`, { method: 'POST' }, SCAN_TIMEOUT_MS);
export const listWatchlistAlerts = () => request('/watchlists/alerts');
export const ackWatchlistAlert = (alertId) =>
  request(`/watchlists/alerts/${encodeURIComponent(alertId)}/ack`, { method: 'POST' });

export const loginUser = (email, password) =>
  request('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) });
export const registerUser = (email, password, name = '') =>
  request('/auth/register', { method: 'POST', body: JSON.stringify({ email, password, name }) });
export const getMe = () => request('/auth/me');

export const exportCaseStix = (caseId) => request(`/cases/${caseId}/export/stix`);
export const saveCaseGraph = (caseId, name, stateJson) =>
  request(`/cases/${caseId}/graphs`, {
    method: 'POST',
    body: JSON.stringify({ name, state_json: stateJson }),
  });

export const syncOfacFeed = () => request('/intel/sync/ofac', { method: 'POST' }, SCAN_TIMEOUT_MS);

export const streamScanJobEvents = (jobId, { onEvent, onComplete, onError }) => {
  const es = new EventSource(`${API_BASE}/scan/jobs/${encodeURIComponent(jobId)}/events`);
  es.onmessage = (evt) => {
    try {
      const data = JSON.parse(evt.data);
      if (onEvent) onEvent(data);
      if (data.step === 'complete' && data.result) {
        es.close();
        if (onComplete) onComplete(data.result);
      } else if (data.status === 'error' || data.status === 'cancelled') {
        es.close();
        if (onError) onError(new Error(data.detail || 'Scan stopped'));
      }
    } catch (e) {
      console.error('SSE parse error:', e);
    }
  };
  es.onerror = () => {
    es.close();
    if (onError) onError(new Error('Live telemetry stream disconnected'));
  };
  return () => es.close();
};
