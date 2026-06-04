#!/usr/bin/env python3
"""
Prediction Markets Whale Tracker
==================================
Monitors Kalshi and Polymarket for large trades (default: >= $20K notional).
Alerts via console, Telegram, and CSV.
Optionally follows whale trades automatically (smart money follower).

DISCLAIMER: This tool is for educational and research purposes only.
Prediction market trading involves real financial risk. The smart money
follower executes real trades. Use at your own risk.

SETUP
-----
  pip install requests python-dotenv
  cp .env.example .env   # fill in your keys
  python3 tracker.py

QUICK START
-----------
  # Monitor only (no trading)
  python3 tracker.py

  # Use Veynor API as data source (default, easiest)
  python3 tracker.py --source veynor

  # Use direct Kalshi + Polymarket APIs
  python3 tracker.py --source direct

  # Enable smart money follower (executes real trades)
  python3 tracker.py --follow

  # Custom thresholds
  python3 tracker.py --min-notional 50000 --follow --follow-size 10

  # Higher whale bar, focus on crypto markets
  python3 tracker.py --min-notional 100000 --follow-min 0.05 --follow-max 0.25
"""

import argparse, logging, os, sys, time
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()

# ── Logging ────────────────────────────────────────────────────────────────────
os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(name)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/tracker.log"),
    ],
)
log = logging.getLogger("tracker")

# ── Deduplication ──────────────────────────────────────────────────────────────
_seen: set = set()


def is_new(trade: dict) -> bool:
    key = trade.get("_key", "")
    if key in _seen:
        return False
    _seen.add(key)
    # Keep memory bounded — drop oldest entries when set grows large
    if len(_seen) > 10_000:
        oldest = list(_seen)[:5_000]
        for k in oldest:
            _seen.discard(k)
    return True


# ── Main loop ──────────────────────────────────────────────────────────────────

def run(
    source:        str   = "veynor",
    min_notional:  float = 20_000,
    poll_interval: int   = 30,
    follow:        bool  = False,
    follow_min:    float = None,
    follow_max:    float = None,
    follow_size:   float = None,
):
    """
    Main polling loop.

    Parameters
    ----------
    source        : "veynor" or "direct"
    min_notional  : minimum trade size in USD to count as a whale
    poll_interval : seconds between polls
    follow        : enable smart money follower
    follow_min    : override FOLLOW_PRICE_MIN (fraction, e.g. 0.10)
    follow_max    : override FOLLOW_PRICE_MAX (fraction, e.g. 0.30)
    follow_size   : override FOLLOW_SIZE_USD
    """
    import alerts, follower

    # Apply CLI overrides to env-based follower config
    if follow:
        os.environ["FOLLOW_ENABLED"] = "true"
    if follow_min is not None:
        os.environ["FOLLOW_PRICE_MIN"] = str(follow_min)
        follower.FOLLOW_PRICE_MIN = follow_min
    if follow_max is not None:
        os.environ["FOLLOW_PRICE_MAX"] = str(follow_max)
        follower.FOLLOW_PRICE_MAX = follow_max
    if follow_size is not None:
        os.environ["FOLLOW_SIZE_USD"] = str(follow_size)
        follower.FOLLOW_SIZE_USD = follow_size

    follow_enabled = os.environ.get("FOLLOW_ENABLED", "false").lower() == "true"

    # Load data source
    if source == "veynor":
        from sources.veynor import fetch_whale_trades
    elif source == "direct":
        from sources.direct import fetch_whale_trades
    else:
        log.error(f"Unknown source: {source}. Use 'veynor' or 'direct'.")
        sys.exit(1)

    alerts.alert_startup(source, min_notional, follow_enabled)

    log.info(f"Polling every {poll_interval}s | min_notional=${min_notional:,.0f}")
    if follow_enabled:
        log.info(
            f"Smart money follower ON | "
            f"price range {follower.FOLLOW_PRICE_MIN*100:.0f}-{follower.FOLLOW_PRICE_MAX*100:.0f}c | "
            f"size ${follower.FOLLOW_SIZE_USD:.2f}"
        )

    while True:
        try:
            trades = fetch_whale_trades(min_notional=min_notional)
            new_trades = [t for t in trades if is_new(t)]

            for trade in new_trades:
                alerts.alert_whale(trade)

                if follow_enabled and follower.is_followable(trade):
                    log.info(f"Following whale: {trade.get('platform')} {trade.get('side')} {trade.get('price_cents'):.0f}c")
                    result = follower.execute_follow(trade)
                    alerts.alert_follow(trade, result)

        except KeyboardInterrupt:
            print("\nStopped.")
            break
        except Exception as e:
            log.error(f"Poll error: {e}", exc_info=True)

        time.sleep(poll_interval)


# ── CLI ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Prediction market whale tracker with optional smart money follower.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 tracker.py                                  # monitor only, Veynor source
  python3 tracker.py --source direct                  # monitor, direct APIs
  python3 tracker.py --follow                         # enable smart money follower
  python3 tracker.py --follow --follow-size 10        # follow with $10 per trade
  python3 tracker.py --min-notional 50000             # only whales >= $50K
  python3 tracker.py --follow --follow-min 0.05 --follow-max 0.20

DISCLAIMER: --follow executes real trades with real money. Use at your own risk.
        """,
    )
    parser.add_argument(
        "--source", choices=["veynor", "direct"], default="veynor",
        help="Data source: 'veynor' (Veynor API, easiest) or 'direct' (Kalshi + Polymarket APIs). Default: veynor",
    )
    parser.add_argument(
        "--min-notional", type=float, default=float(os.environ.get("MIN_NOTIONAL", 20_000)),
        metavar="USD",
        help="Minimum trade size in USD to trigger an alert (default: 20000, configurable via MIN_NOTIONAL in .env)",
    )
    parser.add_argument(
        "--interval", type=int, default=int(os.environ.get("POLL_INTERVAL", 30)),
        metavar="SECS",
        help="Polling interval in seconds (default: 30)",
    )
    parser.add_argument(
        "--follow", action="store_true",
        help="Enable smart money follower (executes real trades — use at your own risk)",
    )
    parser.add_argument(
        "--follow-min", type=float, default=None, metavar="PRICE",
        help="Minimum price to follow (fraction, e.g. 0.10 for 10c). Default: 0.10",
    )
    parser.add_argument(
        "--follow-max", type=float, default=None, metavar="PRICE",
        help="Maximum price to follow (fraction, e.g. 0.30 for 30c). Default: 0.30",
    )
    parser.add_argument(
        "--follow-size", type=float, default=None, metavar="USD",
        help="USD amount to spend per follow trade. Default: 5.0",
    )
    args = parser.parse_args()

    if args.follow:
        print("\n" + "!" * 60)
        print("  SMART MONEY FOLLOWER ENABLED")
        print("  This will execute REAL trades with REAL money.")
        print("  For educational and research purposes only.")
        print("!" * 60 + "\n")
        confirm = input("Type YES to confirm: ").strip()
        if confirm != "YES":
            print("Aborted.")
            sys.exit(0)

    run(
        source=args.source,
        min_notional=args.min_notional,
        poll_interval=args.interval,
        follow=args.follow,
        follow_min=args.follow_min,
        follow_max=args.follow_max,
        follow_size=args.follow_size,
    )


if __name__ == "__main__":
    main()
