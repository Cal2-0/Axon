"""
Live cryptocurrency price & FX oracle with 5-minute TTL caching.

Primary: DefiLlama (`coins.llama.fi`) — fast, free, no API key required.
Secondary: CoinGecko (`/api/v3/simple/price`) — supports optional demo/pro key.
FX: open.er-api.com for USD -> INR conversion.
"""
import asyncio
import logging
import time
from typing import Dict, Optional, Tuple

from core.config import get_coingecko_key
from core.http_client import http_manager

logger = logging.getLogger("axon.pricing")

TTL_SECONDS = 300.0

_LLAMA_IDS: Dict[str, str] = {
    "ETH": "coingecko:ethereum",
    "BTC": "coingecko:bitcoin",
    "SOL": "coingecko:solana",
    "TRX": "coingecko:tron",
    "BNB": "coingecko:binancecoin",
    "POL": "coingecko:matic-network",
    "MATIC": "coingecko:matic-network",
    "AVAX": "coingecko:avalanche-2",
    "USDT": "coingecko:tether",
    "USDC": "coingecko:usd-coin",
}

_CG_IDS: Dict[str, str] = {
    "ETH": "ethereum",
    "BTC": "bitcoin",
    "SOL": "solana",
    "TRX": "tron",
    "BNB": "binancecoin",
    "POL": "matic-network",
    "MATIC": "matic-network",
    "AVAX": "avalanche-2",
    "USDT": "tether",
    "USDC": "usd-coin",
}

_LAST_RESORT_USD: Dict[str, float] = {
    "USDT": 1.0,
    "USDC": 1.0,
    "ETH": 3000.0,
    "BTC": 80000.0,
    "SOL": 150.0,
    "TRX": 0.25,
    "BNB": 600.0,
    "POL": 0.40,
    "MATIC": 0.40,
    "AVAX": 30.0,
}

_price_cache: Dict[str, Tuple[float, float, str]] = {}  # symbol -> (price, ts, source)
_hist_price_cache: Dict[Tuple[str, int], Tuple[float, str]] = {}  # (symbol, day_ts) -> (price, source)
_fx_cache: Optional[Tuple[float, float]] = None  # (usd_to_inr, ts)
_lock = asyncio.Lock()

_STABLECOINS = {"USDT", "USDC", "DAI", "TUSD", "BUSD", "FDUSD", "PYUSD"}
_WRAPPED_EQ = {"WETH": "ETH", "STETH": "ETH", "METH": "ETH", "CMETH": "ETH", "WBTC": "BTC", "WSOL": "SOL"}


async def get_native_prices(symbols: Optional[list] = None) -> Dict[str, float]:
    """Fetch live USD prices for native symbols with 5-min cache and dual-provider fallback."""
    target = [s.upper() for s in (symbols or ["ETH", "BTC", "SOL", "TRX"])]
    now = time.monotonic()

    missing = [
        sym for sym in target
        if sym not in _price_cache or (now - _price_cache[sym][1]) > TTL_SECONDS
    ]

    if missing:
        async with _lock:
            now = time.monotonic()
            missing = [
                sym for sym in target
                if sym not in _price_cache or (now - _price_cache[sym][1]) > TTL_SECONDS
            ]
            if missing:
                await _refresh_prices(missing)

    result: Dict[str, float] = {}
    for sym in target:
        cached = _price_cache.get(sym)
        if cached:
            result[sym] = cached[0]
        else:
            result[sym] = _LAST_RESORT_USD.get(sym, 0.0)
    return result


async def get_token_usd_price(symbol: str) -> Tuple[float, str]:
    """Return `(usd_price, source_name)` for a single asset symbol."""
    sym = (symbol or "ETH").upper()
    prices = await get_native_prices([sym])
    cached = _price_cache.get(sym)
    if cached:
        return cached[0], cached[2]
    return prices.get(sym, 0.0), "fallback"


async def _refresh_prices(symbols: list) -> None:
    now = time.monotonic()
    remaining = list(symbols)

    # 1. DefiLlama (batch, no API key needed)
    llama_keys = [_LLAMA_IDS[s] for s in remaining if s in _LLAMA_IDS]
    if llama_keys:
        url = f"https://coins.llama.fi/prices/current/{','.join(set(llama_keys))}"
        data = await http_manager.get_json(url, provider="defillama", timeout=8.0, retries=1)
        coins = (data or {}).get("coins", {}) if isinstance(data, dict) else {}
        for sym in list(remaining):
            lid = _LLAMA_IDS.get(sym)
            if lid and lid in coins and isinstance(coins[lid].get("price"), (int, float)):
                _price_cache[sym] = (float(coins[lid]["price"]), now, "defillama")
                remaining.remove(sym)

    if not remaining:
        return

    # 2. CoinGecko fallback
    cg_ids = [_CG_IDS[s] for s in remaining if s in _CG_IDS]
    if cg_ids:
        headers = {}
        cg_key = get_coingecko_key()
        if cg_key:
            headers["x-cg-demo-api-key"] = cg_key
        data = await http_manager.get_json(
            "https://api.coingecko.com/api/v3/simple/price",
            provider="coingecko",
            headers=headers or None,
            params={"ids": ",".join(set(cg_ids)), "vs_currencies": "usd"},
            timeout=8.0,
            retries=1,
        )
        if isinstance(data, dict):
            for sym in list(remaining):
                cid = _CG_IDS.get(sym)
                if cid and cid in data and isinstance(data[cid].get("usd"), (int, float)):
                    _price_cache[sym] = (float(data[cid]["usd"]), now, "coingecko")
                    remaining.remove(sym)

    # 3. Preserve stale cached price if available, otherwise last-resort constant
    for sym in remaining:
        if sym in _price_cache:
            old_price, _, _ = _price_cache[sym]
            _price_cache[sym] = (old_price, now, "stale-cache")
            logger.debug("Reusing stale price for %s: %.2f", sym, old_price)
        else:
            fallback = _LAST_RESORT_USD.get(sym, 0.0)
            _price_cache[sym] = (fallback, now, "fallback")
            logger.warning("Using fallback USD price for %s: %.2f", sym, fallback)


async def get_usd_to_inr_rate() -> float:
    """Return live USD -> INR FX rate with 1-hour cache and safe fallback."""
    global _fx_cache
    now = time.monotonic()
    if _fx_cache and (now - _fx_cache[1]) < 3600.0:
        return _fx_cache[0]

    data = await http_manager.get_json(
        "https://open.er-api.com/v6/latest/USD",
        provider="default",
        timeout=6.0,
        retries=1,
    )
    if isinstance(data, dict):
        rate = (data.get("rates") or {}).get("INR")
        if isinstance(rate, (int, float)) and rate > 0:
            _fx_cache = (float(rate), now)
            return float(rate)

    return _fx_cache[0] if _fx_cache else 84.5


async def get_historical_usd_price(symbol: str, ts: int, db=None) -> Dict:
    """
    Resolve USD price at historical timestamp `ts` with DefiLlama historical API,
    CoinGecko daily history fallback, optional DB cache, and stablecoin pegs.
    """
    raw_sym = (symbol or "ETH").upper().strip()
    sym = _WRAPPED_EQ.get(raw_sym, raw_sym)
    if sym in _STABLECOINS:
        return {"usd_price": 1.0, "source": "stablecoin-peg", "price_ts": ts}

    day_ts = int(ts) - (int(ts) % 86400) if ts and ts > 0 else 0
    if day_ts <= 0:
        spot, src = await get_token_usd_price(sym)
        return {"usd_price": spot, "source": f"spot:{src}", "price_ts": int(time.time())}

    if (sym, day_ts) in _hist_price_cache:
        p, src = _hist_price_cache[(sym, day_ts)]
        return {"usd_price": p, "source": src, "price_ts": day_ts}

    if db is not None:
        try:
            from database.models import HistoricalPriceCache
            row = (
                db.query(HistoricalPriceCache)
                .filter(HistoricalPriceCache.asset_key == sym, HistoricalPriceCache.day_ts == day_ts)
                .first()
            )
            if row:
                _hist_price_cache[(sym, day_ts)] = (float(row.usd_price), f"cache:{row.source}")
                return {"usd_price": float(row.usd_price), "source": f"cache:{row.source}", "price_ts": day_ts}
        except Exception:
            pass

    price_val: Optional[float] = None
    source_name = "fallback"

    llama_id = _LLAMA_IDS.get(sym)
    if llama_id:
        url = f"https://coins.llama.fi/prices/historical/{day_ts}/{llama_id}"
        data = await http_manager.get_json(url, provider="defillama", timeout=8.0, retries=1)
        coins = (data or {}).get("coins", {}) if isinstance(data, dict) else {}
        entry = coins.get(llama_id) or {}
        if isinstance(entry.get("price"), (int, float)) and entry["price"] > 0:
            price_val = float(entry["price"])
            source_name = "defillama-historical"

    if price_val is None and sym in _CG_IDS:
        date_str = time.strftime("%d-%m-%Y", time.gmtime(day_ts))
        headers = {}
        cg_key = get_coingecko_key()
        if cg_key:
            headers["x-cg-demo-api-key"] = cg_key
        data = await http_manager.get_json(
            f"https://api.coingecko.com/api/v3/coins/{_CG_IDS[sym]}/history",
            provider="coingecko",
            headers=headers or None,
            params={"date": date_str, "localization": "false"},
            timeout=8.0,
            retries=0,
        )
        usd = (((data or {}).get("market_data") or {}).get("current_price") or {}).get("usd") if isinstance(data, dict) else None
        if isinstance(usd, (int, float)) and usd > 0:
            price_val = float(usd)
            source_name = "coingecko-history"

    if price_val is None:
        spot, src = await get_token_usd_price(sym)
        price_val = spot
        source_name = f"spot-fallback:{src}"

    _hist_price_cache[(sym, day_ts)] = (price_val, source_name)
    if db is not None and source_name in ("defillama-historical", "coingecko-history"):
        try:
            from database.models import HistoricalPriceCache
            db.add(HistoricalPriceCache(asset_key=sym, day_ts=day_ts, usd_price=price_val, source=source_name, fetched_at=time.time()))
            db.commit()
        except Exception:
            pass

    return {"usd_price": price_val, "source": source_name, "price_ts": day_ts}


async def get_historical_fx_rate(ts: int, quote: str = "INR") -> Dict:
    """Resolve historical USD -> `quote` FX rate at UTC date `ts` with live fallback."""
    q = quote.upper()
    if ts and ts > 0:
        date_str = time.strftime("%Y-%m-%d", time.gmtime(ts))
        data = await http_manager.get_json(
            f"https://api.frankfurter.app/{date_str}",
            provider="default",
            params={"from": "USD", "to": q},
            timeout=6.0,
            retries=0,
        )
        rate = ((data or {}).get("rates") or {}).get(q) if isinstance(data, dict) else None
        if isinstance(rate, (int, float)) and rate > 0:
            return {"rate": float(rate), "quote": q, "date": date_str, "source": "frankfurter-ecb"}

    live = await get_usd_to_inr_rate()
    return {"rate": live, "quote": q, "date": time.strftime("%Y-%m-%d", time.gmtime()), "source": "live-fallback"}
