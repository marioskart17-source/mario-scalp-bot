# Mario Scalp Bot

Research project: fast, small-profit "candle scalping" on gold (XAUUSD) and EURUSD. **MT5 DEMO ONLY. Not financial advice.**
Separate from "Mario Trading AI". Full project brief: `docs/PROJECT_PROMPT.md`.

## Status
- Phase 1 (honest backtester): DONE. Phase 2 (capped grid research), Phase 3 (MT5 demo runner): not started.

## Phase 1 results (past data, after spread + slippage + swap, fixed 0.01 lot, parameters chosen on first 70% only)
Rule tested: green candle -> buy, red -> sell, one trade at a time, with a hard stop, a take profit and a time exit.

| Market | Variants | Out-of-sample average per trade | Profit factor |
|---|---|---|---|
| XAUUSD 15m (2024-2026) | plain / trend / session / both | -$1.10 to -$1.26 | 0.64-0.67 |
| EURUSD 5m (2025-2026) | plain / trend / session / both | -$0.11 to -$0.28 | 0.63-0.81 |

Win rates were 55-80% but every variant lost money after costs. High win rate is not profit.
Conclusion so far: the plain candle-colour idea has no edge. Next experiments must add a real reason to enter (see docs).

## Run (Windows or Linux)
    pip install -r requirements.txt
    python convert_mt5_csv.py XAUUSD15.csv data/XAUUSD_M15.csv
    python -m scalp_lab.backtest --symbol XAUUSD --data data/XAUUSD_M15.csv
    python -m pytest -q

Costs and grids live in `config.yaml`. Rules: stop is assumed hit first if stop and target share a bar; signals use only closed candles; entry at next bar open.
