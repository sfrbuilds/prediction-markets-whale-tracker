"""
Direct source: Kalshi + Polymarket APIs
----------------------------------------
Polls both exchanges directly — no third-party dependency.
Requires Kalshi RSA key and/or Polymarket wallet for execution.
For data collection only, no auth is needed on the public endpoints.
"""

import os, time, logging, hashlib, base64, json
from datetime import datetime, timezone
from typing import List
import requests

log = logging.getLogger("tracker.direct")

# ── Polymarket public data API ────────────────────────────────────────────────
POLY_DATA  = "https://data-api.polymarket.com"
POLY_DELAY = 0.35

# ── Kalshi public trade API ───────────────────────────────────────────────────
KALSHI_API = os.environ.get("KALSHI_API_BASE", "https://api.elections.kalshi.com/trade-api/v2")
KALSHI_KEY = os.environ.get("KALSHI_API_KEY_ID", "")
KALSHI_PEM = os.environ.get("KALSHI_PRIVATE_KEY", "")  # PEM text, newlines as \n
KALSHI_PEM_FILE = os.environ.get("KALSHI_PRIVATE_KEY_PATH", "")


def _safe_float(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _ts_iso(raw) -> str:
    try:
        f = float(raw)
        if f > 1e12:
            f /= 1000
        return datetime.fromtimestamp(f, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return str(raw or "")


# ── Polymarket ────────────────────────────────────────────────────────────────

def fetch_polymarket_whales(min_notional: float, limit: int = 200) -> List[dict]:
    """Poll Polymarket trades endpoint and filter by notional size."""
    try:
        r = requests.get(
            f"{POLY_DATA}/trades",
            params={"limit": limit},
            headers={"Accept": "application/json"},
            timeout=15,
        )
        r.raise_for_status()
        raw = r.json()
    except requests.RequestException as e:
        log.warning(f"Polymarket trades error: {e}")
        return []

    rows = raw if isinstance(raw, list) else raw.get("data", raw.get("trades", []))
    results = []
    for t in rows:
        notional = _safe_float(t.get("usdcSize") or t.get("amount") or 0)
        if notional < min_notional:
            continue
        price_raw = _safe_float(t.get("price") or 0)
        price_cents = round(price_raw * 100, 2) if price_raw <= 1 else price_raw

        results.append({
            "source":       "direct",
            "timestamp":    _ts_iso(t.get("timestamp") or t.get("createdAt")),
            "platform":     "POLYMARKET",
            "market":       str(t.get("title") or t.get("market") or t.get("conditionId") or ""),
            "condition_id": str(t.get("conditionId") or t.get("condition_id") or ""),
            "side":         str(t.get("side") or t.get("takerSide") or "").upper(),
            "outcome":      str(t.get("outcome") or t.get("side") or ""),
            "price_cents":  price_cents,
            "notional_usd": notional,
            "market_url":   str(t.get("market_url") or ""),
            "_key":         f"{_ts_iso(t.get('timestamp'))}|POLYMARKET|{notional:.0f}|{price_cents}",
        })
    return results


# ── Kalshi ────────────────────────────────────────────────────────────────────

def _kalshi_headers(method: str, path: str) -> dict:
    """Build RSA-PSS signed Kalshi auth headers (required for trade history)."""
    if not KALSHI_KEY:
        return {"Accept": "application/json"}

    pem = KALSHI_PEM.replace("\\n", "\n")
    if not pem and KALSHI_PEM_FILE:
        try:
            with open(KALSHI_PEM_FILE) as f:
                pem = f.read()
        except OSError:
            pass

    if not pem:
        return {"Accept": "application/json"}

    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.backends import default_backend

        ts_ms = str(int(time.time() * 1000))
        message = (ts_ms + method.upper() + path).encode()
        key = serialization.load_pem_private_key(pem.encode(), password=None,
                                                  backend=default_backend())
        sig = key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        sig_b64 = base64.b64encode(sig).decode()
        return {
            "Accept":                   "application/json",
            "KALSHI-ACCESS-KEY":        KALSHI_KEY,
            "KALSHI-ACCESS-SIGNATURE":  sig_b64,
            "KALSHI-ACCESS-TIMESTAMP":  ts_ms,
        }
    except Exception as e:
        log.debug(f"Kalshi auth failed: {e}")
        return {"Accept": "application/json"}


def fetch_kalshi_whales(min_notional: float, limit: int = 100) -> List[dict]:
    """
    Poll Kalshi public fills endpoint for recent large trades.
    Auth headers are included when credentials are available (for private fills).
    """
    path = "/trade-api/v2/trades"
    hdrs = _kalshi_headers("GET", path)
    try:
        r = requests.get(
            f"{KALSHI_API.rstrip('/trade-api/v2')}{path}",
            params={"limit": limit},
            headers=hdrs,
            timeout=15,
        )
        r.raise_for_status()
        raw = r.json()
    except requests.RequestException as e:
        log.warning(f"Kalshi trades error: {e}")
        return []

    trades = raw.get("trades", [])
    results = []
    for t in trades:
        yes_price = _safe_float(t.get("yes_price") or 0)
        count = _safe_float(t.get("count") or 0)
        # Kalshi prices are in cents (1-99), convert to dollar notional
        notional = (yes_price / 100) * count
        if notional < min_notional:
            continue
        results.append({
            "source":       "direct",
            "timestamp":    _ts_iso(t.get("created_time") or t.get("timestamp")),
            "platform":     "KALSHI",
            "market":       str(t.get("ticker") or t.get("market_ticker") or ""),
            "condition_id": str(t.get("ticker") or t.get("market_ticker") or ""),
            "side":         str(t.get("taker_side") or t.get("side") or "").upper(),
            "outcome":      str(t.get("taker_side") or ""),
            "price_cents":  yes_price,
            "notional_usd": notional,
            "market_url":   f"https://kalshi.com/markets/{t.get('ticker','')}",
            "_key":         f"{_ts_iso(t.get('created_time'))}|KALSHI|{notional:.0f}|{yes_price}",
        })
    return results


def fetch_whale_trades(min_notional: float = 20_000, limit: int = 100) -> List[dict]:
    """Fetch from both Kalshi and Polymarket, merge and return."""
    poly   = fetch_polymarket_whales(min_notional, limit)
    time.sleep(POLY_DELAY)
    kalshi = fetch_kalshi_whales(min_notional, limit)
    return poly + kalshi
