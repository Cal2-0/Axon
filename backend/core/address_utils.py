"""
Canonical blockchain address normalization, Tron hex conversion, and XML escaping.
"""
import re
from typing import Any, Optional
from urllib.parse import urlparse
from xml.sax.saxutils import escape as _xml_escape

import base58

_HEX_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_BECH32_BTC_RE = re.compile(r"^(bc1|tb1)[a-zA-HJ-NP-Z0-9]{25,87}$", re.IGNORECASE)
_TRON_HEX_RE = re.compile(r"^(0x)?41[a-fA-F0-9]{40}$")


def normalize_address(address: str, chain: Optional[str] = None) -> str:
    """
    Normalize a blockchain address without corrupting case-sensitive encodings.

    - EVM (`0x...`) and Bech32 (`bc1...` / `tb1...`) are lowercased.
    - Base58Check / Base58 addresses (BTC P2PKH/P2SH, Solana, TRON) keep exact case.
    """
    if not address:
        return ""
    cleaned = address.strip()
    chain_upper = (chain or "").upper()

    if chain_upper in ("EVM", "ETH", "BSC", "POLYGON", "ARB", "OPTIMISM", "BASE") or _HEX_ADDR_RE.match(cleaned):
        return cleaned.lower()

    if _BECH32_BTC_RE.match(cleaned):
        return cleaned.lower()

    if chain_upper == "TRON" and _TRON_HEX_RE.match(cleaned):
        return tron_hex_to_base58(cleaned)

    return cleaned


def tron_hex_to_base58(hex_address: str) -> str:
    """
    Convert a TRON 21-byte hex address (e.g., `41a614f803b6fd780986a42c78ec9c7f77e6ded13c`)
    into its canonical Base58Check `T...` representation.
    Returns the original string unchanged if conversion fails.
    """
    if not hex_address:
        return ""
    cleaned = hex_address.strip()
    if cleaned.startswith("T") and len(cleaned) == 34:
        return cleaned
    if cleaned.startswith("0x") or cleaned.startswith("0X"):
        cleaned = cleaned[2:]
    if len(cleaned) == 40:
        cleaned = "41" + cleaned
    if not re.fullmatch(r"41[a-fA-F0-9]{40}", cleaned):
        return hex_address
    try:
        raw = bytes.fromhex(cleaned)
        return base58.b58encode_check(raw).decode("ascii")
    except Exception:
        return hex_address


def escape_xml(value: Any) -> str:
    """Escape dynamic text before interpolating into ReportLab Paragraph XML."""
    if value is None:
        return ""
    text = str(value)
    # Strip ASCII control characters except tab/newline/CR so XML parser never chokes
    text = "".join(ch for ch in text if ch in ("\t", "\n", "\r") or ord(ch) >= 32)
    return _xml_escape(text, entities={'"': "&quot;", "'": "&apos;"})


def safe_explorer_url(url: str) -> str:
    """Allow only http/https explorer URLs; return empty string otherwise."""
    if not url or not isinstance(url, str):
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url.strip()
    return ""


def truncate_address(address: str, head: int = 8, tail: int = 6) -> str:
    """Shorten an address safely for UI/PDF display."""
    if not address or len(address) <= head + tail + 3:
        return address or ""
    return f"{address[:head]}...{address[-tail:]}"
