# Project prompt: "Scalp Lab" (fast small-profit trading bot, MT5 DEMO ONLY)

Paste this whole file into GitHub Copilot Chat (VS Code) or any AI coding assistant. It is self-contained.

## 1. Goal
Build a NEW, separate Python project called `scalp-lab`. It is NOT part of my other project "Mario Trading AI" and must not import or touch it.
The bot trades gold (XAUUSD) and one forex pair (EURUSD) on a MetaTrader 5 DEMO account. It opens many small, fast trades and closes each one at a small profit. I want to see how that style behaves honestly, with real numbers, before anything else.

## 2. Hard rules (never break)
1. DEMO account only. Refuse to run if `account_info().trade_mode` is not demo. No "live" setting may exist.
2. Never store, print, log or commit passwords. The MT5 terminal is already logged in by me; connect with `mt5.initialize()` and no credentials.
3. No real-money logic, no cloud deployment, no public web server.
4. Every position must have a hard stop-loss sent to the broker with the order. No trade without a stop.
5. Hard caps (all configurable, with these safe defaults): max 3 open positions per symbol, max lot 0.05, max total exposure 0.10 lots, daily loss limit 3% of balance (then stop trading until next UTC day), equity stop at 10% drawdown from the peak (close everything and stop, needs manual restart), a kill-switch file `STOP.txt` (if it exists, close all and exit).
6. No martingale and no "add to losers" in v1. Fixed lot size only.
7. Never claim guaranteed profit. Reports must say "past results, not financial advice".

## 3. The idea to test (my theory)
On a short timeframe (1m or 5m), the bot reacts to each candle:
- last closed candle green -> BUY, take profit after a small move (a few pips / cents), exit quickly;
- last closed candle red -> SELL, same logic;
- repeat on every candle.
The theory is that a high share of these trades is small winners.

## 4. What I already measured (do not repeat blindly, build on it)
I ran this exact idea on past data with real spread included, no stop, and max hold 16 bars:
- Gold, 15m, take profit $0.50 to $2: win rate 83-94%, but average result per trade was NEGATIVE (-$0.35 to -$0.39 per oz) because a few trades lost up to $311 per oz.
- Gold with a $3-$6 stop: win rate dropped to 47-78% and the average was still negative (about -$0.66 to -$0.97 per trade). Spread eats the small targets.
- EURUSD 5m, TP 3-5 pips: win rate 59-69%, average about zero to slightly negative.
Lesson: high win rate does not mean profit. Big rare losses and the spread decide the result. The new project must measure expectancy and drawdown, not win rate.

## 5. Phases (do them in order, stop after each and show me the output)

### Phase 1 - Backtester (no MT5 needed)
- Folder layout: `scalp_lab/` with `data.py`, `strategy.py`, `backtest.py`, `risk.py`, `report.py`, `config.yaml`, `tests/`.
- Input: CSV with columns `timestamp,open,high,low,close,volume` (UTC). I will export from MT5 (Export Bars) and convert it.
- Simulate: bid prices, spread (gold 0.25 USD, EURUSD 0.8 pip), slippage (configurable), commission, and SWAP (daily fee for positions held across the rollover, configurable per symbol). No look-ahead: signal uses only the closed candle, entry at the next bar open (plus spread for buys).
- If stop and take-profit are both inside the same bar, assume the stop is hit first (pessimistic).
- Strategy options to compare: (a) candle-colour scalp (my theory), (b) candle-colour only when the move agrees with a 50-bar trend filter, (c) candle-colour only in the London and New York sessions, (d) a version with a time exit after N bars.
- Parameters to grid-search: take profit, stop loss, max hold bars, session filter.
- Always split data 70/30 (in-sample / out-of-sample) and report both. Pick parameters on the first part only.
- Report per run: trades, win rate, average R, expectancy per trade in money, profit factor, max drawdown, longest losing streak, worst single trade, result after costs, and a bootstrap 95% interval of the average trade. Save `results.csv` and an equity-curve PNG.
- Unit tests for the fill logic, cost logic and the "stop first" rule.

### Phase 2 - Grid / stacking variant (research only, capped)
- Add an OPTIONAL strategy: buy-only grid. Open a buy, add another buy every N dollars of drop, close the whole basket when price is above the average entry by a small target.
- Hard cap levels (max 6) and lot multiplier (max 1.5). Include swap, spread and a margin stop-out check (leverage 500 default).
- Show the worst drawdown and the number of "account wiped" events. If wipe-outs happen, say so clearly.
- My earlier rough test: uncapped grids on gold 2024-2026 were wiped out 13 to 1,185 times; capped grids (5-6 levels) showed 72-78% drawdown and a large stuck basket after gold fell from 5,586 to 3,436. Treat grids as dangerous.

### Phase 3 - MT5 demo runner (only if Phase 1/2 survive realistic costs)
- `live_demo.py` using the `MetaTrader5` Python package. Poll once per new closed candle.
- Place market orders with SL and TP attached; handle requotes/retcodes; one `magic` number for this bot only; never touch positions with another magic number.
- Check spread before each entry and skip if it is above a configurable limit.
- Log every decision and fill to `logs/trades.csv` (time, symbol, side, lot, entry, sl, tp, spread, result).
- Implement every hard rule from section 2 in `risk.py` and unit-test them.
- A daily summary script comparing live-demo expectancy against the backtest expectancy.

### Phase 4 - Review
- Run on demo for at least 4 weeks and 200 trades per symbol.
- Compare with the backtest. If live-demo expectancy is not positive after costs, do not go further. No real money.

## 6. Tech
Python 3.11+, pandas, numpy, matplotlib, pyyaml, pytest, MetaTrader5 (Windows). Type hints, small functions, clear comments. No heavy frameworks.

## 7. Definition of done for each phase
Tests pass, the report prints the numbers above, and the README explains in plain English how to run it on Windows (`python -m scalp_lab.backtest --config config.yaml --data XAUUSD_M5.csv`).

## 8. First message for the assistant
"Read this prompt fully. Create the folder structure and implement Phase 1 only. Do not start Phase 2 or 3 until I say so. Show me the test results and a sample report."
