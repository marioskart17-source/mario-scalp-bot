# Mario AI dashboard - design spec and handoff (read this first)

Project: `mario-scalp-bot` (private). Local dashboard served by `python -m scalp_lab.dashboard` at http://127.0.0.1:8002.
Frontend = one file: `scalp_lab/web/index.html` (plain HTML/CSS/JS, no libraries). Backend = `scalp_lab/dashboard.py` (stdlib http.server),
`scalp_lab/feed.py` (read-only MT5 data), `scalp_lab/runner.py` (the bot loop), `scalp_lab/stack_replay.py`, `scalp_lab/backtest.py`.
DEMO ONLY. Never add a live-account mode. Never store passwords. All numbers on screen must be REAL (MT5 account, results/candle_bot_trades.csv).
Do not show invented stats such as "87% accuracy", "confidence 92%", "Verified", sample balances or fake signals.

## Visual style (both mockups)
Dark green/teal: bg #09131a, panels #0e1b21/#12242b, border #19303a, text #e8f1f4, muted #8aa3ab, green #22d081, red #ff5a73, blue #5b7cff, amber #f0b429.
Rounded 18px cards, soft green glow on active nav item, Mario AI bar-chart logo + tagline "Trade Smarter. Profit Better.",
robot mascot card at the bottom of the sidebar, header icons: hamburger (collapse sidebar), moon (dark/light toggle), bell (red count), avatar "EA".

## Pages (second mockup) - what each must contain
1. Dashboard: "Welcome back, Enoch" + "Here's your trading overview" (green growth arrow art), KPI cards (Account Balance, Total P/L, Win Rate, Active Trades),
   chart with timeframe buttons and a +x.xx% badge, Quick Actions (View Signals, Run Backtest, Check Analytics), card "AI is watching the market..." with pulse line.
   (The first, wider mockup layout for the dashboard is already implemented: KPIs, candlestick chart, Market Insight, Performance, Open Trades, Recent Signals.)
2. AI Signals: title "AI Trading Signals", "All Markets" dropdown, 3 stat tiles (REAL: win rate of this bot, signals today, average result per trade),
   list of signals: icon arrow, BUY/SELL tag, pair, text, result %, time ago (REAL: from the bot's orders and closed trades), tip card + "View All Signals" button.
3. Analytics: "Trading Analytics", period dropdown (Last 30 Days), tiles Total Return / Win Rate / Risk-Reward (avg win / avg loss),
   Performance Chart (account equity vs gold buy-and-hold benchmark), Trade Distribution donut (win/loss), Top Pairs list.
4. Backtest: "Strategy Backtest", period dropdown, Select Strategy, Timeframe, Initial Balance, Run Backtest button,
   Results (Total Return, Win Rate, Max Drawdown), equity chart, Trade Log (last 5: date, pair, action, profit). Runs on local data files only.
5. Settings: tabs General / Trading / Notifications / Security; Trading Account block (account type, currency, leverage), toggles (Auto Trading = bot on/off,
   Risk Management, Dark Mode), Save Changes button.
6. Notifications: list with coloured icons (signal, trade executed, market alert, backtest completed, system), time ago, "Mark All Read", "Clear All Notifications".
7. Profile: avatar EA, name, tabs Overview/Activity, Account Balance, Total P/L, Member Since, Update Photo, reset button.

## Status
See the checklist at the bottom of this file (updated as work is committed).

## Prompt to paste into GitHub Copilot / another assistant
"Read docs/UI_HANDOFF.md and scalp_lab/web/index.html. Continue the unchecked items below in index.html and dashboard.py. Keep the visual style, use only real data
from the API endpoints (/api/status, /api/account, /api/positions, /api/candles, /api/trades, /api/backtest, /api/prefs), keep the demo-only safety rules, run
`python -m pytest -q` and keep it green, then commit."

## Checklist
- [x] Dashboard (wide layout)
- [x] Backend: structured notifications (events have t, kind, msg), /api/backtest (+/run), /api/prefs
- [ ] AI Signals page
- [ ] Analytics page
- [ ] Backtest page
- [ ] Settings page (tabs + toggles + save)
- [ ] Notifications page
- [ ] Profile page
- [ ] Welcome banner + Quick Actions on Dashboard, light/dark toggle

## Status (2026-12-16)
Done and verified with screenshots on a fake MT5 (not yet on the real MT5): Dashboard (welcome banner, Quick Actions, watching card), AI Signals, Analytics (equity vs gold, win/loss donut, top pairs), Backtest (strategy/months/balance/lot, runs in background), Settings (General/Trading/Notifications/Security, Save Changes), Notifications (Mark All Read / Clear All), Profile (photo, Overview/Activity, reset), light/dark toggle, collapsible sidebar. Real numbers only; demo only; not financial advice.

## Smarter-bot work (2026-12-18)
- `scalp_lab/trend.py`: slow H1/H4 gold breakout test (run `python -m scalp_lab.trend`). Survived costs in 2024-26 but roughly equals buy-and-hold with 50-70% drawdowns at 0.01 lot on $1000. Not proof of an edge.
- `scalp_lab/shadow.py`: Shadow Lab (10 filtered stacker variants on live ticks, no orders). Leaderboard on the Backtest page. CLI: `python -m scalp_lab.shadow --ticks data/ticks_XAUUSD.csv`.
- Entry filters in `stack_replay.py`: min_vol/vol_win, hours, spread_mult.
- order_send must be called as `order_send(request=...)` (newer MetaTrader5 package). NEVER paste placeholder text into source files.

## Candle-hold mode (2026-12-22)
Owner's idea: enter only after price has moved $X from the current candle's open, hold to just before the candle closes, wide safety stop only.
Mode `barhold` in runner.py; honest 1-minute test in `scalp_lab/barhold_test.py` (needs data/XAUUSD_M1.csv; run_barhold_test.bat). OHLC-only approximations cannot settle it (optimistic 15m bound hugely positive, pessimistic bound hugely negative) so M1 data is required.

## Session breakout (2026-12-26)
Mode `session` (runner.py `session_signal`, `_loop_session`), backtests `session_gold` / `session_gold_cap`, preset "London breakout (gold)".
Finding: +$1,307 at 0.01 lot over 2024-26 BUT $1,116 of it in 2026 (Asian range median $52, max $482). Capping the stop at $30 leaves +$58 with 2025 negative.
So the edge lives in high-volatility days where the risk per trade is large. Not a small-risk strategy for a ~$1,000 account. Treat as unproven.
`python -m scalp_lab.five_strategies --dir data` reproduces the comparison (needs XAU.csv EUR.csv GBP.csv JPY.csv).
