# Mario Scalp Bot

Research project: fast, small-profit "candle scalping" on gold (XAUUSD) and EURUSD. **MT5 DEMO ONLY. Not financial advice.**
Separate from "Mario Trading AI". Full project brief: `docs/PROJECT_PROMPT.md`.

## Status
- Phase 1 (honest backtester): DONE. Phase 2 (entry ideas + capped grid research): DONE (below). Phase 3 (MT5 demo runner): not started, and not justified yet.

## Phase 1 results (past data, after spread + slippage + swap, fixed 0.01 lot, parameters chosen on first 70% only)
Rule tested: green candle -> buy, red -> sell, one trade at a time, with a hard stop, a take profit and a time exit.

| Market | Variants | Out-of-sample average per trade | Profit factor |
|---|---|---|---|
| XAUUSD 15m (2024-2026) | plain / trend / session / both | -$1.10 to -$1.26 | 0.64-0.67 |
| EURUSD 5m (2025-2026) | plain / trend / session / both | -$0.11 to -$0.28 | 0.63-0.81 |

Win rates were 55-80% but every variant lost money after costs. High win rate is not profit.
Conclusion so far: the plain candle-colour idea has no edge. Next experiments must add a real reason to enter (see docs).

## Phase 2 results
**Entry ideas** (same costs, 70/30 split, out-of-sample average per trade at 0.01 lot):
| Idea | Gold 15m | EURUSD 5m |
|---|---|---|
| Buy dips in a trend (SMA50/200 + RSI) | -$0.72 to -$0.96 (PF 0.71-0.77) | -$0.12 to -$0.18 (PF 0.73-0.76) |
| Fade a spike candle (>2-3x ATR) | -$1.35 to -$1.76 (PF 0.54-0.62) | -$0.07 to -$0.17 (PF 0.74-0.82) |
| Follow a spike candle | -$1.66 to -$1.81 (PF 0.53-0.56) | -$0.12 to -$0.20 (PF 0.63-0.66) |
None had a positive out-of-sample result.

**Capped buy-only grid on gold** (`python -m scalp_lab.grid --data data/XAUUSD_M15.csv`, $1000, 0.01 base lot, swap + margin stop-out included):
- Small-step capped grids (3 USD step, 4-6 levels) show large paper gains ($6.5k-$15k) but with **61-79% drawdowns**.
- Wider steps (5-8 USD) were **wiped out 2-9 times**.
- Equity peaked at end of 2025 and gave a lot back in 2026 when gold fell. Buy-only grids profit from a rising gold market (2024-2025), so this is not evidence of an edge. Fills are optimistic.
Conclusion: do not build the live runner yet.

## Seconds-level tick test (4.7 h of gold on a demo account)
Spread $0.15; average move 1s $0.15, 2s $0.23, 5s $0.38, 10s $0.55. Follow-the-last-second and fade-the-last-second both lost about one spread per trade (-$0.145 to -$0.155). Needed hit rate to break even: ~64% at 10s, ~70% at 5s, ~83% at 2s. Simple seconds-level scalping has no edge here.

## Grid, both directions, per year (each year restarts at $1000; `scalp_lab.grid.main_both`)
Buy-only grids did well in the up years (2024, 2025) and collapsed in 2026 (99% drawdown). Sell-only grids did the opposite. Buy+sell grids had 85-98% drawdowns in every period and were wiped out in 2026. The result follows the market direction of the year, so there is no edge. Fills are optimistic.

## Run (Windows or Linux)
    pip install -r requirements.txt
    python convert_mt5_csv.py XAUUSD15.csv data/XAUUSD_M15.csv
    python -m scalp_lab.backtest --symbol XAUUSD --data data/XAUUSD_M15.csv
    python -m pytest -q

Costs and grids live in `config.yaml`. Rules: stop is assumed hit first if stop and target share a bar; signals use only closed candles; entry at next bar open.

## Seconds-level scalping check (tick recorder)
Read-only, places no trades, refuses non-demo accounts. On Windows with MT5 open on the demo account:
    python -m scalp_lab.tick_recorder --symbol XAUUSD --out data/ticks_XAUUSD.csv      (Ctrl+C to stop)
    python -m scalp_lab.tick_analyze --ticks data/ticks_XAUUSD.csv --delay 0.3
Shows, for 1/2/5/10 second holds, whether price moves beat the spread. Record at least a few hours, ideally London + New York.

## XAUUSD tick bot (`scalp_lab/tick_bot.py`) - DEMO ONLY
    python -m scalp_lab.tick_bot --mode replay --ticks data/ticks_XAUUSD.csv      # no MT5, no orders
    python -m scalp_lab.tick_bot --mode demo --lot 0.01                           # live on a DEMO account only
Safety: refuses non-demo accounts, magic 770077, hard SL+TP on every order, spread filter, one position at a time,
max 100 trades/day, daily loss cap (default $20), STOP.txt kill switch, lot cap 0.05. No live-account mode exists.
Live log: results/tick_bot_trades.csv (requested vs filled price, slippage, latency). Expect losses of about one spread per trade unless replay shows otherwise.

## Candle bot (`scalp_lab/candle_bot.py`) - DEMO ONLY
Buy after a green candle, sell after a red one, per-trade stop-loss, small take-profit, early exit when a closed candle turns against the trade.
    python -m scalp_lab.candle_bot --tf M5 --lot 0.01 --sl 3 --tp 2
Magic 770078. Log: results/candle_bot_trades.csv. Our backtests of this rule on gold and EURUSD lost money after costs.

## Dashboard (click Start, see trades / losses / net profit) - DEMO ONLY
Double-click `start_scalp_dashboard.bat` (or `python -m scalp_lab.dashboard`). Your browser opens http://127.0.0.1:8002.
Needs MT5 open on a DEMO account with Algo Trading green. Runs only on this PC (127.0.0.1), refuses non-demo accounts, gold only,
lot capped at 0.05. Reads/writes results/candle_bot_trades.csv. Tested here with a simulated MT5, not yet with a real terminal.

### Tick stacker mode (dashboard default)
Every tick: while the current candle (M1) is green, open up to 5 buys (0.01 lot each, 2 s apart); red -> up to 5 sells. Every position has a stop (default $0.80) and a target of 3/4/5 x the stop. Once the stack is up at least 1 stop-distance and price pulls back $0.30 from its best level, the whole stack is closed ("reversal lock"). Max hold 90 s, 10 s cooldown, daily loss cap on realized + floating loss, gold only, demo only.
Warning: stacking 5 positions multiplies wins AND losses; a reward:risk ratio does not create an edge, the spread (about $0.15 per position) is paid on every position.

### Test stacker settings on recorded ticks (no orders)
    python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv            # dashboard defaults
    python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv --sweep    # ~1 min: ranks many settings and re-checks the best on each half of the data

### Basket ("video-style") mode - demo only, extra limits
Up to 10 positions x 0.02 lots (0.20 lots total cap), opened 0.5 s apart while the candle runs one way. No tight stop on each position: the WHOLE basket closes at a profit target (default +$4) or a basket stop (default -$10). Safety: per-position disaster stop ($4/oz), 120 s max hold, daily loss cap, equity stop (15% of the starting equity, stops the bot until restarted), demo-only check. Presets in the dashboard: "Careful" and "Video-style".
Replay it first: `python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv` prints both profiles and four basket target/stop pairs.

### "Why does it lose?" report
Double-click `run_replay.bat` (needs data\ticks_XAUUSD.csv). It prints what price does after each candle trigger (how often it continues, best/worst point reached, stop-first vs target-first, by UTC hour), then the stacker and basket results, and saves results\replay_report.txt.

### New dashboard design (Mario AI)
Sidebar (Dashboard, AI Signals, Analytics, Backtest, Settings, Notifications, Profile), top bar with pair search / Start-Stop / Live status, KPI cards, candlestick chart with 1m-1D timeframes and moving averages, Market Insight, Performance Overview, Open Trades and Recent Signals. All numbers are real (MT5 account, open positions and results/candle_bot_trades.csv); nothing is sample data. Chart pairs: XAUUSD, EURUSD, GBPUSD, USDJPY (add them to MT5 Market Watch). Read-only data; the bot itself still trades gold only on a demo account.
