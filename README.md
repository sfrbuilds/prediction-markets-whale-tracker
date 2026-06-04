# Prediction Markets Whale Tracker

Monitor Kalshi and Polymarket for large trades in real time. Alerts via console, Telegram, and CSV. Optionally follows whale trades automatically with the smart money follower.

> **Disclaimer:** The smart money follower executes real trades with real money. This tool is for educational and research purposes only. Prediction market trading involves real financial risk. Past whale trades are not indicative of future results.

---

## What it does

1. **Polls** both Kalshi and Polymarket every 30 seconds for trades above your configured threshold (default: $20,000 notional)
2. **Alerts** every new whale trade to console, Telegram, and a CSV log
3. **Optionally follows** whale bets in the 10-30 cent range with a fixed dollar amount per trade

---

## Quick start

```bash
git clone https://github.com/sfrbuilds/prediction-markets-whale-tracker
cd prediction-markets-whale-tracker
pip install -r requirements.txt
cp .env.example .env   # fill in your keys
python3 tracker.py
```

Out of the box this uses the [Veynor API](https://veynor.xyz) as the data source. Veynor aggregates whale trades from both Kalshi and Polymarket into a single feed, already normalised and cross-venue. Every 30 seconds the tracker polls the feed and alerts on any new trades above your threshold. Output looks like this:

```
============================================================
  WHALE  KALSHI  NO ENGLAND  89c  $44,650
  Will the England Win the 2026 Men's World Cup?
  https://kalshi.com/markets/kxmenworldcup/...
  2026-06-04T19:33:09Z
============================================================
  WHALE  POLYMARKET  YES  18c  $31,200
  US-Iran permanent peace deal by June 15
  https://polymarket.com/event/...
  2026-06-04T19:33:41Z
============================================================
```

Get a free Veynor API key at [veynor.xyz/agents](https://veynor.xyz/agents).

---

## Usage

```bash
# Monitor only (no trading) — Veynor source, default $20K threshold
python3 tracker.py

# Use direct Kalshi + Polymarket APIs (no Veynor key needed)
python3 tracker.py --source direct

# Change the whale threshold
python3 tracker.py --min-notional 50000

# Enable smart money follower (executes real trades)
python3 tracker.py --follow

# Follow with $10 per trade, 5-25 cent range
python3 tracker.py --follow --follow-size 10 --follow-min 0.05 --follow-max 0.25

# Everything together
python3 tracker.py --source veynor --min-notional 25000 --follow --follow-size 5
```

---

## Data sources

### Veynor API (default, recommended)

The simplest setup. One API call returns whale trades from both Kalshi and Polymarket, already normalised and aggregated.

```bash
# .env
SOURCE=veynor
VEYNOR_API_KEY=vey_sk_your_key_here
```

Get a free key at [veynor.xyz/agents](https://veynor.xyz/agents). The free tier includes whale feed access.

### Direct APIs (no third-party dependency)

Hits Kalshi and Polymarket directly. No Veynor account needed for data collection. For execution, you'll need your own API credentials.

```bash
# .env
SOURCE=direct
```

---

## Smart money follower

When enabled, the follower automatically buys the same side as any whale trade that meets these criteria:

- Trade size >= `MIN_NOTIONAL` (default $20,000)
- Market price between `FOLLOW_PRICE_MIN` and `FOLLOW_PRICE_MAX` (default 10-30 cents)

The logic: a whale putting $20K+ into a market priced at 10-30 cents has real conviction on an outcome the broader market considers unlikely. The follower bets alongside them for a fixed small amount.

**This is not financial advice.** Use at your own risk.

### Enable the follower

```bash
# .env
FOLLOW_ENABLED=true
FOLLOW_PRICE_MIN=0.10     # only follow bets at 10c or above
FOLLOW_PRICE_MAX=0.30     # only follow bets at 30c or below
FOLLOW_SIZE_USD=5.0       # $5 per follow trade
EXECUTION_BACKEND=veynor  # or "direct"
```

Or via CLI (prompts for confirmation):

```bash
python3 tracker.py --follow --follow-size 5
```

### Execution backends

**Veynor** (default): uses the Veynor REST API for order execution. Register your Kalshi credentials with Veynor once:

```bash
curl -X POST https://api.veynor.xyz/v1/credentials/kalshi \
  -H "X-API-Key: vey_sk_your_key" \
  -H "Content-Type: application/json" \
  -d '{"kalshi_key_id": "your-uuid", "private_key": "-----BEGIN RSA PRIVATE KEY-----\n..."}'
```

**Direct**: uses Kalshi RSA-PSS signed orders or Polymarket via the `veynor[trade]` package.

```bash
pip install veynor[trade]

# .env
EXECUTION_BACKEND=direct
KALSHI_API_KEY_ID=your-key-id
KALSHI_PRIVATE_KEY_PATH=/path/to/kalshi_key.pem
POLYMARKET_PRIVATE_KEY=0x...
POLYMARKET_ADDRESS=0x...
```

---

## Alerts

### Console

All whale trades print to stdout in real time:

```
============================================================
  WHALE  POLYMARKET  YES  18c  $45,200
  US-Iran permanent peace deal by June 15
  https://polymarket.com/event/...
  2026-06-04T18:31:00+00:00
============================================================
```

### Telegram

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.

Create a bot at [t.me/BotFather](https://t.me/BotFather), then get your chat ID from [t.me/userinfobot](https://t.me/userinfobot).

### CSV logs

Two files written to `./logs/` (configurable via `CSV_DIR`):

**whale_trades.csv** — every detected whale trade:

| detected_at | source | platform | market | condition_id | side | price_cents | notional_usd | market_url |
|-------------|--------|----------|--------|--------------|------|-------------|--------------|------------|

**follow_trades.csv** — whale trade + your executed follow:

| whale_timestamp | whale_market | whale_side | whale_price_cents | whale_notional_usd | follow_triggered_at | follow_side | follow_size_usd | fill_price_cents | fill_size_usd | order_id | order_status | notes |
|-----------------|--------------|------------|-------------------|--------------------|---------------------|-------------|-----------------|------------------|---------------|----------|--------------|-------|

---

## Running continuously (server)

```bash
# Create a screen session or use nohup
nohup python3 tracker.py >> logs/tracker_stdout.log 2>&1 &

# Or with systemd (see below)
```

**Cron for daily restart** (optional):

```cron
0 6 * * * pkill -f tracker.py; cd /path/to/tracker && python3 tracker.py >> logs/tracker_stdout.log 2>&1 &
```

---

## Parameters reference

| Flag | .env key | Default | Description |
|------|----------|---------|-------------|
| `--source` | `SOURCE` | `veynor` | Data source: `veynor` or `direct` |
| `--min-notional` | `MIN_NOTIONAL` | `20000` | Whale threshold in USD |
| `--interval` | `POLL_INTERVAL` | `30` | Poll interval in seconds |
| `--follow` | `FOLLOW_ENABLED` | `false` | Enable smart money follower |
| `--follow-min` | `FOLLOW_PRICE_MIN` | `0.10` | Min price to follow (fraction) |
| `--follow-max` | `FOLLOW_PRICE_MAX` | `0.30` | Max price to follow (fraction) |
| `--follow-size` | `FOLLOW_SIZE_USD` | `5.0` | USD per follow trade |
| | `EXECUTION_BACKEND` | `veynor` | `veynor` or `direct` |
| | `TELEGRAM_BOT_TOKEN` | | Telegram bot token |
| | `TELEGRAM_CHAT_ID` | | Telegram chat ID |
| | `CSV_DIR` | `logs` | Directory for CSV output |

---

## License

MIT. For educational and research purposes. Not financial advice.
