// Multi-chain deterministic syntax validation & badge helper

export function isValidAddress(addr) {
  if (!addr || typeof addr !== 'string') return false;
  const trimmed = addr.trim();
  if (/^0x[0-9a-fA-F]{40}$/.test(trimmed)) return true; // EVM
  if (/^(bc1|[13])[a-zA-HJ-NP-Z0-9]{25,59}$/i.test(trimmed)) return true; // BTC
  if (/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(trimmed)) return true; // TRON
  if (/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(trimmed) && !trimmed.startsWith('0x') && !trimmed.startsWith('bc1')) return true; // SOL
  return false;
}

export function getNetworkBadge(addr) {
  if (!addr) return null;
  const trimmed = addr.trim();
  if (/^0x[0-9a-fA-F]{40}$/.test(trimmed)) return { name: 'EVM', color: 'bg-blue-500/20 text-blue-400' };
  if (/^(bc1|[13])[a-zA-HJ-NP-Z0-9]{25,59}$/i.test(trimmed)) return { name: 'BTC', color: 'bg-orange-500/20 text-orange-400' };
  if (/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(trimmed)) return { name: 'TRON', color: 'bg-red-500/20 text-red-400' };
  if (/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(trimmed) && !trimmed.startsWith('0x') && !trimmed.startsWith('bc1')) return { name: 'SOL', color: 'bg-purple-500/20 text-purple-400' };
  return { name: 'UNKNOWN', color: 'bg-gray-500/20 text-gray-400' };
}
