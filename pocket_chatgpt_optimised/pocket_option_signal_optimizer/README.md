# Pocket Option Signal Entry Optimizer

Receives trade signals (pair, direction, expiry) from Telegram and, instead
of entering the instant a signal arrives, watches a few seconds of live
tick data to avoid entering right at the peak of a random micro-spike (on a
BUY) or the bottom of a random micro-dip (on a SELL).

> **Read this before you trade real money.** Fixed-time/binary options are
> a high-risk, zero-sum product, and on most platforms — including Pocket
> Option — the broker is your counterparty, not a neutral exchange. This
> tool filters out some execution noise; it cannot create edge that isn't
> already in your signal source, and it cannot guarantee wins. It is not
> financial advice. Automated trading may also be restricted by Pocket
> Option's Terms of Service — check before enabling live execution.

## Architecture

```
Telegram channel                 Live tick feed (mock or WS)
       |                                    |
       v                                    v
telegram_listener.py  --Signal-->  entry_optimizer.py --TradeDecision--> broker/*.py
 (Telethon + regex)      |          (micro-structure          |         (MockExecutor or
                          |           reversal state           |          PlaywrightExecutor)
                          |           machine)                 |
                          +----------- orchestrator.py ---------+
                                (sequences the pipeline,
                                 isolates per-signal errors)
```

Every stage is behind a small interface (`PriceFeed`, `BrokerExecutor`) so
you can swap implementations — synthetic feed for dev, real feed in
production; mock executor for dev, browser-automation executor for
production — via `.env`, with no code changes elsewhere.

### `src/entry_optimizer.py` — the core idea

- Buffers ticks in a rolling window and tracks the local extreme (minimum
  for BUY, maximum for SELL) — this is the "top of the spike" / "bottom of
  the dip" the problem statement describes.
- Once price moves off that extreme by more than a configurable noise
  threshold for `MIN_CONFIRMATION_TICKS` consecutive ticks, that's treated
  as a confirmed reversal and the bot enters immediately — near the bottom
  of a BUY pullback, or the top of a SELL bounce.
- Two safety valves prevent indefinite waiting: `MAX_WAIT_SECONDS` (hard
  cap on optimization time) and `MIN_SECONDS_BEFORE_EXPIRY` (never eat into
  the safety margin before the candle closes). Either one forces an
  immediate entry at the best price seen so far.

This is a heuristic noise filter, not a predictive model.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# edit .env — at minimum nothing is required to run against the mock feed
# and mock executor (the defaults), which is the recommended first step.

# Only needed if you enable PlaywrightExecutor (USE_MOCK_EXECUTOR=false):
playwright install chromium
```

Run the test suite:

```bash
pytest -v
```

Run the bot:

```bash
python main.py
```

## Going from mock to real

1. **Price feed**: `USE_MOCK_PRICE_FEED=false` requires a real tick-stream
   websocket you're authorized to use, plus a `message_parser` function
   mapping its JSON schema to `src.models.Tick` — wire it up in
   `main.py::build_price_feed`. See `src/price_feed.py` docstrings.
2. **Broker execution**: `USE_MOCK_EXECUTOR=false` switches to
   `PlaywrightExecutor`, which drives Pocket Option's actual web UI via a
   headless browser. Its CSS selectors are placeholders — open the site's
   devtools yourself and update the `SEL_*` constants in
   `src/broker/playwright_executor.py` before this will work. Validate
   thoroughly on `USE_DEMO_ACCOUNT=true` before ever setting it to `false`.
3. **Telegram**: fill in `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` (from
   https://my.telegram.org) and `TELEGRAM_CHAT_ID`. If your signal
   provider's message format differs from the built-in patterns, override
   `SIGNAL_REGEX` in `.env` — see `src/telegram_listener.py::SignalParser`
   for example formats it already handles.

## Configuration reference

All tunables live in `.env` (see `.env.example` for the full annotated
list) and are loaded through `src/config.py` — nothing else in the
codebase reads environment variables directly.

| Variable | Purpose |
|---|---|
| `MAX_WAIT_SECONDS` | Hard ceiling on optimizer wait time |
| `MIN_CONFIRMATION_TICKS` | Consecutive favorable ticks required to confirm a reversal |
| `NOISE_THRESHOLD_PIPETTES` | Minimum price move (in pipettes) treated as signal, not noise |
| `OPTIMIZER_LOOKBACK_TICKS` | Rolling window size for local extreme detection |
| `MIN_SECONDS_BEFORE_EXPIRY` | Safety margin: never optimize into this close to expiry |
| `TRADE_AMOUNT` | Stake per trade |
| `USE_DEMO_ACCOUNT` | Keep trades on Pocket Option's practice balance |

## Project layout

```
main.py                          # entry point / dependency wiring
src/
  config.py                      # env-var loading, typed config objects
  models.py                      # Signal, Tick, TradeDecision, etc.
  logger_setup.py                # loguru configuration
  telegram_listener.py           # Telethon listener + regex signal parser
  price_feed.py                  # PriceFeed interface, Mock + WebSocket impls
  entry_optimizer.py             # the core micro-structure timing logic
  orchestrator.py                # sequences signal -> optimize -> execute
  broker/
    base.py                      # BrokerExecutor interface
    mock_executor.py             # logs trades, no real account touched
    playwright_executor.py       # real browser-automation executor (needs your selectors)
tests/
  test_entry_optimizer.py        # deterministic reversal/timeout/safety tests
  test_signal_parser.py          # signal text parsing tests
```
