"""
Alert channels: console, Telegram, CSV
---------------------------------------
All alert types go through this module. The tracker and follower
call alert() and log_follow() — this module decides where to send them.
"""

import csv, logging, os, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
import requests

log = logging.getLogger("tracker.alerts")

# ── Config ─────────────────────────────────────────────────────────────────────
TELEGRAM_TOKEN   = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
CSV_DIR          = os.environ.get("CSV_DIR", "logs")
WHALE_CSV        = os.path.join(CSV_DIR, "whale_trades.csv")
FOLLOW_CSV       = os.path.join(CSV_DIR, "follow_trades.csv")

os.makedirs(CSV_DIR, exist_ok=True)

# ── CSV helpers ────────────────────────────────────────────────────────────────

WHALE_FIELDS = [
    "detected_at", "source", "platform", "market", "condition_id",
    "side", "outcome", "price_cents", "notional_usd", "market_url",
]

FOLLOW_FIELDS = [
    # Whale side
    "whale_timestamp", "whale_platform", "whale_market", "whale_side",
    "whale_price_cents", "whale_notional_usd",
    # Follow side
    "follow_triggered_at", "follow_platform", "follow_side",
    "follow_size_usd", "follow_price_cents",
    # Execution result
    "fill_timestamp", "fill_price_cents", "fill_size_usd",
    "order_id", "order_status", "notes",
]


def _ensure_csv(path: str, fields: list):
    if not Path(path).exists():
        with open(path, "w", newline="") as f:
            csv.DictWriter(f, fieldnames=fields).writeheader()


def _append_csv(path: str, fields: list, row: dict):
    _ensure_csv(path, fields)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writerow(row)


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


# ── Telegram ───────────────────────────────────────────────────────────────────

def _telegram(text: str):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "Markdown"},
            timeout=10,
        )
    except Exception as e:
        log.debug(f"Telegram send failed: {e}")


# ── Public API ────────────────────────────────────────────────────────────────

def alert_whale(trade: dict):
    """
    Fire all alert channels for a detected whale trade.
    trade must conform to the normalised schema from sources/*.
    """
    platform   = trade.get("platform", "?")
    market     = trade.get("market", "?")[:50]
    side       = trade.get("side", "?")
    price      = trade.get("price_cents", 0)
    notional   = trade.get("notional_usd", 0)
    url        = trade.get("market_url", "")

    # Console
    print(f"\n{'='*60}")
    print(f"  WHALE  {platform}  {side}  {price:.0f}¢  ${notional:,.0f}")
    print(f"  {market}")
    if url:
        print(f"  {url}")
    print(f"  {_now_iso()}")
    print(f"{'='*60}")

    # Telegram
    emoji   = "🟢" if side == "YES" else "🔴"
    msg = (
        f"{emoji} *WHALE TRADE*\n"
        f"*{platform}*  {side}  `{price:.0f}¢`  `${notional:,.0f}`\n"
        f"{market}\n"
        + (f"[Trade]({url})" if url else "")
    )
    _telegram(msg)

    # CSV
    _append_csv(WHALE_CSV, WHALE_FIELDS, {
        "detected_at":  _now_iso(),
        "source":       trade.get("source", ""),
        "platform":     platform,
        "market":       trade.get("market", ""),
        "condition_id": trade.get("condition_id", ""),
        "side":         side,
        "outcome":      trade.get("outcome", ""),
        "price_cents":  f"{price:.2f}",
        "notional_usd": f"{notional:.2f}",
        "market_url":   url,
    })
    log.info(f"Whale: {platform} {side} {price:.0f}c ${notional:,.0f} — {market[:40]}")


def alert_follow(whale: dict, result: dict):
    """
    Alert that a follow trade was triggered and log execution details.

    result keys expected:
      status, order_id, fill_price_cents, fill_size_usd, fill_timestamp, notes
    """
    platform  = whale.get("platform", "?")
    market    = whale.get("market", "?")[:50]
    side      = whale.get("side", "?")
    w_price   = whale.get("price_cents", 0)
    w_notional= whale.get("notional_usd", 0)

    status     = result.get("status", "?")
    order_id   = result.get("order_id", "")
    fill_price = result.get("fill_price_cents", 0)
    fill_size  = result.get("fill_size_usd", 0)
    fill_ts    = result.get("fill_timestamp", _now_iso())
    notes      = result.get("notes", "")

    # Console
    status_icon = "OK" if "ok" in status.lower() or "fill" in status.lower() else "ERR"
    print(f"\n  -> FOLLOW [{status_icon}]  {platform}  {side}  {fill_price:.0f}c  ${fill_size:.2f}")
    if notes:
        print(f"     {notes}")

    # Telegram
    icon = "✅" if status_icon == "OK" else "⚠️"
    _telegram(
        f"{icon} *FOLLOW EXECUTED*\n"
        f"{platform}  {side}  `{fill_price:.0f}¢`  `${fill_size:.2f}`\n"
        f"Status: `{status}`\n"
        f"{market}"
    )

    # CSV
    _append_csv(FOLLOW_CSV, FOLLOW_FIELDS, {
        "whale_timestamp":    whale.get("timestamp", ""),
        "whale_platform":     platform,
        "whale_market":       whale.get("market", ""),
        "whale_side":         side,
        "whale_price_cents":  f"{w_price:.2f}",
        "whale_notional_usd": f"{w_notional:.2f}",
        "follow_triggered_at":_now_iso(),
        "follow_platform":    platform,
        "follow_side":        side,
        "follow_size_usd":    f"{fill_size:.2f}",
        "follow_price_cents": f"{w_price:.2f}",
        "fill_timestamp":     fill_ts,
        "fill_price_cents":   f"{fill_price:.2f}",
        "fill_size_usd":      f"{fill_size:.2f}",
        "order_id":           order_id,
        "order_status":       status,
        "notes":              notes,
    })
    log.info(f"Follow {status}: {platform} {side} {fill_price:.0f}c ${fill_size:.2f}")


def alert_startup(source: str, min_notional: float, follow_enabled: bool):
    msg = (
        f"Whale tracker started\n"
        f"Source: {source}  |  Min: ${min_notional:,.0f}\n"
        f"Follow: {'ON' if follow_enabled else 'OFF'}"
    )
    print(f"\n{msg}\n{'='*60}")
    _telegram(f"🐋 {msg}")
