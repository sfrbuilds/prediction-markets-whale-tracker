"""
Veynor API source
-----------------
Polls /v1/whale-trades and returns normalised trade dicts.
Register a free API key at veynor.xyz/agents.
"""

import os, time, logging
from datetime import datetime, timezone
from typing import List, Dict, Optional
import requests

log = logging.getLogger("tracker.veynor")

BASE     = os.environ.get("VEYNOR_API_URL", "https://api.veynor.xyz/v1")
API_KEY  = os.environ.get("VEYNOR_API_KEY", "")
DELAY    = 0.5   # seconds between retries


def _headers() -> dict:
    return {"X-API-Key": API_KEY, "Accept": "application/json"}


def fetch_whale_trades(min_notional: float = 20_000, limit: int = 50) -> List[dict]:
    """
    Fetch recent whale trades from the Veynor API.
    Returns a list of normalised trade dicts.
    """
    if not API_KEY:
        raise RuntimeError("VEYNOR_API_KEY not set. Register free at veynor.xyz/agents")

    try:
        r = requests.get(
            f"{BASE}/whale-trades",
            headers=_headers(),
            params={"min_notional": int(min_notional), "limit": limit, "platform": "all"},
            timeout=15,
        )
        r.raise_for_status()
        raw = r.json()
    except requests.RequestException as e:
        log.warning(f"Veynor API error: {e}")
        return []

    trades = raw.get("trades", raw) if isinstance(raw, dict) else raw
    if not isinstance(trades, list):
        return []

    return [_normalise(t) for t in trades if _notional(t) >= min_notional]


def _notional(t: dict) -> float:
    try:
        return float(t.get("notional") or t.get("usdcSize") or 0)
    except (TypeError, ValueError):
        return 0.0


def _normalise(t: dict) -> dict:
    """Map Veynor trade fields to the common schema used by the tracker."""
    ts_raw = t.get("timestamp") or t.get("createdAt") or 0
    try:
        ts_f = float(ts_raw)
        if ts_f > 1e12:
            ts_f /= 1000
        ts_iso = datetime.fromtimestamp(ts_f, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        ts_iso = str(ts_raw)

    price_raw = t.get("price") or 0
    try:
        price_cents = round(float(price_raw) * 100, 2)
    except (TypeError, ValueError):
        price_cents = 0.0

    platform = str(t.get("platform") or "").upper()
    return {
        "source":       "veynor",
        "timestamp":    ts_iso,
        "platform":     platform,
        "market":       str(t.get("market_name") or t.get("market") or t.get("title") or ""),
        "condition_id": str(t.get("condition_id") or t.get("asset_id") or ""),
        "side":         str(t.get("side") or "").upper(),
        "outcome":      str(t.get("outcome") or t.get("side") or ""),
        "price_cents":  price_cents,
        "notional_usd": _notional(t),
        "market_url":   str(t.get("market_url") or t.get("url") or ""),
        # Unique fingerprint for deduplication
        "_key":         f"{ts_iso}|{platform}|{_notional(t):.0f}|{price_cents}",
    }
