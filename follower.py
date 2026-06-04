"""
Smart Money Follower
--------------------
When a whale trade is detected in the configured price range (default 10-30c),
optionally execute a market buy on the same side for a fixed USD size.

THIS IS FOR EDUCATIONAL AND RESEARCH PURPOSES ONLY.
Prediction market trading involves real financial risk.
Past whale trades are not indicative of future results.
Use --follow / FOLLOW_ENABLED=true at your own risk.

Execution backends:
  - Veynor API: uses /v1/trade/kalshi and /v1/trade/submit (requires Veynor key + stored creds)
  - Direct:     uses Kalshi RSA auth or Polymarket signing via veynor[trade] package

Set EXECUTION_BACKEND=veynor (default) or EXECUTION_BACKEND=direct in .env.
"""

import logging, os, time
from datetime import datetime, timezone
from typing import Optional
import requests

log = logging.getLogger("tracker.follower")

# ── Config ──────────────────────────────────────────────────────────────────────
FOLLOW_ENABLED    = os.environ.get("FOLLOW_ENABLED", "false").lower() == "true"
FOLLOW_PRICE_MIN  = float(os.environ.get("FOLLOW_PRICE_MIN", "0.10"))   # 10¢
FOLLOW_PRICE_MAX  = float(os.environ.get("FOLLOW_PRICE_MAX", "0.30"))   # 30¢
FOLLOW_SIZE_USD   = float(os.environ.get("FOLLOW_SIZE_USD",  "5.0"))    # $5 default
EXECUTION_BACKEND = os.environ.get("EXECUTION_BACKEND", "veynor").lower()

VEYNOR_API_URL = os.environ.get("VEYNOR_API_URL", "https://api.veynor.xyz/v1")
VEYNOR_API_KEY = os.environ.get("VEYNOR_API_KEY", "")


def is_followable(trade: dict) -> bool:
    """
    Return True if this whale trade meets the criteria for auto-following.

    Criteria:
      1. Price is in the configured range (default 10-30c) — betting on
         an unlikely outcome where a whale has conviction
      2. Side is YES or NO (not ambiguous)
    """
    price_cents = trade.get("price_cents", 0)
    price_frac  = price_cents / 100.0
    side        = trade.get("side", "").upper()

    in_range = FOLLOW_PRICE_MIN <= price_frac <= FOLLOW_PRICE_MAX
    has_side = side in ("YES", "NO")

    return in_range and has_side


def execute_follow(trade: dict) -> dict:
    """
    Execute a follow trade. Returns a result dict with execution details.
    Called only when FOLLOW_ENABLED=true and is_followable() returns True.
    """
    if EXECUTION_BACKEND == "veynor":
        return _execute_via_veynor(trade)
    else:
        return _execute_direct(trade)


# ── Veynor execution ──────────────────────────────────────────────────────────

def _execute_via_veynor(trade: dict) -> dict:
    """
    Execute via Veynor REST API.
    Requires:
      - VEYNOR_API_KEY
      - For Kalshi: stored credentials (POST /v1/credentials/kalshi once)
      - For Polymarket: signed order submission (more complex — see docs)
    """
    platform = trade.get("platform", "").upper()
    side     = trade.get("side", "").upper()
    price    = trade.get("price_cents", 0) / 100.0
    market   = trade.get("market", "")
    cond_id  = trade.get("condition_id", "")

    if not VEYNOR_API_KEY:
        return _err("VEYNOR_API_KEY not set")

    headers = {"X-API-Key": VEYNOR_API_KEY, "Content-Type": "application/json"}

    if platform == "KALSHI":
        # Kalshi: size in contracts. Estimate count from dollar size and price.
        # At price P per contract, $N buys approximately N/P contracts.
        count = max(1, round(FOLLOW_SIZE_USD / max(price, 0.01)))
        payload = {
            "ticker":     market,          # Kalshi uses ticker as market ID
            "action":     "buy",
            "side":       side,
            "count":      count,
            "order_type": "market",
        }
        try:
            r = requests.post(f"{VEYNOR_API_URL}/trade/kalshi",
                              headers=headers, json=payload, timeout=15)
            data = r.json()
            if r.ok and data.get("success"):
                return {
                    "status":          "filled",
                    "order_id":        str(data.get("order_id", "")),
                    "fill_price_cents":trade.get("price_cents", 0),
                    "fill_size_usd":   FOLLOW_SIZE_USD,
                    "fill_timestamp":  datetime.now(tz=timezone.utc).isoformat(),
                    "notes":           f"Kalshi market buy {count} contracts",
                }
            return _err(data.get("error") or data.get("summary") or str(data))
        except Exception as e:
            return _err(str(e))

    elif platform == "POLYMARKET":
        # Polymarket: requires pre-signed EIP-712 order — not handled here automatically.
        # Use the veynor[trade] package or sign externally and POST to /v1/trade/submit.
        # Returning a manual instruction for now.
        return {
            "status":          "manual_required",
            "order_id":        "",
            "fill_price_cents":0,
            "fill_size_usd":   0,
            "fill_timestamp":  "",
            "notes":           (
                f"Polymarket follow requires EIP-712 signing. "
                f"Use: veynor trade buy {cond_id} --amount {FOLLOW_SIZE_USD}"
            ),
        }

    return _err(f"Unknown platform: {platform}")


# ── Direct execution ──────────────────────────────────────────────────────────

def _execute_direct(trade: dict) -> dict:
    """
    Execute directly against Kalshi API or Polymarket CLOB.
    Kalshi: uses RSA-PSS signed orders (requires KALSHI_API_KEY_ID + private key).
    Polymarket: uses veynor[trade] PolymarketTrader if installed.
    """
    platform = trade.get("platform", "").upper()

    if platform == "KALSHI":
        return _execute_kalshi_direct(trade)
    elif platform == "POLYMARKET":
        return _execute_polymarket_direct(trade)
    return _err(f"Unknown platform: {platform}")


def _execute_kalshi_direct(trade: dict) -> dict:
    """Direct Kalshi execution via RSA-PSS signed REST order."""
    key_id   = os.environ.get("KALSHI_API_KEY_ID", "")
    pem_text = os.environ.get("KALSHI_PRIVATE_KEY", "").replace("\\n", "\n")
    pem_file = os.environ.get("KALSHI_PRIVATE_KEY_PATH", "")
    if not pem_text and pem_file:
        try:
            with open(pem_file) as f:
                pem_text = f.read()
        except OSError:
            pass

    if not key_id or not pem_text:
        return _err("KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY required for direct Kalshi execution")

    market = trade.get("market", "")
    side   = trade.get("side", "YES")
    price  = trade.get("price_cents", 0) / 100.0
    count  = max(1, round(FOLLOW_SIZE_USD / max(price, 0.01)))

    try:
        import time as _time, base64 as _b64, uuid as _uuid
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.backends import default_backend

        base = os.environ.get("KALSHI_API_BASE", "https://api.elections.kalshi.com")
        endpoint = "/trade-api/v2/portfolio/orders"
        ts_ms    = str(int(_time.time() * 1000))
        message  = (ts_ms + "POST" + endpoint).encode()
        key      = serialization.load_pem_private_key(pem_text.encode(), password=None,
                                                       backend=default_backend())
        sig      = _b64.b64encode(key.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode()

        headers = {
            "Content-Type":             "application/json",
            "KALSHI-ACCESS-KEY":        key_id,
            "KALSHI-ACCESS-SIGNATURE":  sig,
            "KALSHI-ACCESS-TIMESTAMP":  ts_ms,
        }
        body = {
            "ticker":          market,
            "action":          "buy",
            "type":            "market",
            "side":            side.lower(),
            "count":           count,
            "client_order_id": str(_uuid.uuid4()),
        }
        r = requests.post(f"{base}{endpoint}", headers=headers, json=body, timeout=15)
        data = r.json()
        if r.ok:
            order = data.get("order", data)
            return {
                "status":          order.get("status", "submitted"),
                "order_id":        str(order.get("order_id") or order.get("id") or ""),
                "fill_price_cents":trade.get("price_cents", 0),
                "fill_size_usd":   FOLLOW_SIZE_USD,
                "fill_timestamp":  datetime.now(tz=timezone.utc).isoformat(),
                "notes":           f"Kalshi direct {count} contracts",
            }
        return _err(data.get("error") or str(data))
    except ImportError:
        return _err("pip install cryptography required for direct Kalshi execution")
    except Exception as e:
        return _err(str(e))


def _execute_polymarket_direct(trade: dict) -> dict:
    """Polymarket execution via veynor[trade] package."""
    try:
        from veynor import PolymarketTrader
        trader  = PolymarketTrader()
        cond_id = trade.get("condition_id", "")
        result  = trader.market_buy(cond_id, amount_usdc=FOLLOW_SIZE_USD)
        return {
            "status":          "filled",
            "order_id":        str(result.get("id") or ""),
            "fill_price_cents":trade.get("price_cents", 0),
            "fill_size_usd":   FOLLOW_SIZE_USD,
            "fill_timestamp":  datetime.now(tz=timezone.utc).isoformat(),
            "notes":           "Polymarket direct via veynor[trade]",
        }
    except ImportError:
        return {
            "status":          "manual_required",
            "order_id":        "",
            "fill_price_cents":0,
            "fill_size_usd":   0,
            "fill_timestamp":  "",
            "notes":           "pip install veynor[trade] for direct Polymarket execution",
        }
    except Exception as e:
        return _err(str(e))


def _err(msg: str) -> dict:
    log.warning(f"Follow execution error: {msg}")
    return {
        "status":          "error",
        "order_id":        "",
        "fill_price_cents":0,
        "fill_size_usd":   0,
        "fill_timestamp":  datetime.now(tz=timezone.utc).isoformat(),
        "notes":           msg,
    }
