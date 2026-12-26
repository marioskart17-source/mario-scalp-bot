"""Backtest runner for the dashboard: replays strategies on LOCAL files only (data/XAUUSD_M15.csv, data/ticks_XAUUSD.csv).
Past data, not financial advice."""
from __future__ import annotations
import os, threading, time
import numpy as np
import pandas as pd

STRATS = {
    "candle": ("Candle scalp (gold 15m history)", "ohlc", dict(kind="candle")),
    "pullback": ("Pullback in trend (gold 15m history)", "ohlc", dict(kind="pullback")),
    "fade_spike": ("Spike fade (gold 15m history)", "ohlc", dict(kind="spike", mult=2.0, mode="fade")),
    "follow_spike": ("Spike follow (gold 15m history)", "ohlc", dict(kind="spike", mult=2.0, mode="follow")),
    "session_gold": ("London breakout of the Asian range, gold, stop = 1 x range, no risk cap", "session", dict(max_stop=None)),
    "session_gold_cap": ("London breakout of the Asian range, gold, skip days with a stop above $30", "session", dict(max_stop=30)),
    "barhold_m15": ("Candle-hold M15: enter after a $2 move, exit at candle close (needs 1-minute data)", "barhold", dict(tf=15, trigger=2.0)),
    "trend_h1": ("Trend breakout 40/20, long+short (gold 1h, from 15m data)", "trend", dict(rule="1h", n_in=40, n_out=20)),
    "trend_h4": ("Trend breakout 40/20, long-only (gold 4h, from 15m data)", "trend", dict(rule="4h", n_in=40, n_out=20, long_only=True)),
    "stack_careful": ("Tick stacker, careful (recorded ticks)", "ticks", {}),
    "stack_video": ("Tick stacker, video-style (recorded ticks)", "ticks",
                    dict(lot=0.02, max_stack=10, step_s=0.5, basket_tp=4.0, basket_sl=10.0, disaster_sl=4.0, max_hold_s=120)),
}


def _summary(times, sides, pnl, initial: float, label: str, note: str) -> dict:
    pnl = np.asarray(pnl, dtype=float)
    if not len(pnl):
        return dict(trades=0, note="No trades in this period. " + note)
    eq = initial + np.cumsum(pnl); peak = np.maximum.accumulate(np.r_[initial, eq])[1:]
    dd = float((peak - eq).max()); idx = np.linspace(0, len(eq) - 1, min(len(eq), 120)).astype(int)
    log = [dict(date=str(times[i])[:16], pair="XAU/USD", action="BUY" if sides[i] == 1 else "SELL", profit=round(float(pnl[i]), 2))
           for i in range(len(pnl) - 1, max(-1, len(pnl) - 6), -1)]
    return dict(trades=int(len(pnl)), win_pct=round(float((pnl > 0).mean()) * 100, 1), net=round(float(pnl.sum()), 2),
                total_return_pct=round(float(pnl.sum()) / initial * 100, 2), max_dd_pct=round(-dd / initial * 100, 2),
                curve=[[str(times[i])[:10], round(float(eq[i]), 2)] for i in idx], log=log, strategy=label,
                final_balance=round(float(eq[-1]), 2), note=note)


def run(key: str, months: int, initial: float, lot: float, data_dir: str = "data") -> dict:
    label, kind, params = STRATS[key]
    if kind == "ohlc":
        from .backtest import Costs, simulate
        from .data import load_ohlc
        from .strategy import make_signals
        path = os.path.join(data_dir, "XAUUSD_M15.csv")
        if not os.path.exists(path):
            raise FileNotFoundError("data/XAUUSD_M15.csv not found. Export gold M15 bars from MT5 and convert them with convert_mt5_csv.py.")
        df = load_ohlc(path)
        if months:
            df = df[df["timestamp"] >= df["timestamp"].iloc[-1] - pd.Timedelta(days=30.4 * months)].reset_index(drop=True)
        tr = simulate(df, make_signals(df, params), tp=4.0, sl=8.0, max_hold=16, costs=Costs(0.25, 0.05, 0.30))
        pnl = tr["pnl"].to_numpy() * 100 * lot
        return _summary(list(tr["exit_time"].astype(str)), list(tr["side"]), pnl, initial, label,
                        f"{len(df):,} gold 15m bars ({df['timestamp'].iloc[0].date()} to {df['timestamp'].iloc[-1].date()}), "
                        f"take profit $4, stop $8, max hold 16 bars, spread/slippage/swap included, {lot} lots. Past data, not financial advice.")
    if kind == "session":
        from .data import load_ohlc
        from .five_strategies import session_rows
        path = os.path.join(data_dir, "XAUUSD_M15.csv")
        if not os.path.exists(path):
            raise FileNotFoundError("data/XAUUSD_M15.csv not found.")
        df = load_ohlc(path)
        if months:
            df = df[df["timestamp"] >= df["timestamp"].iloc[-1] - pd.Timedelta(days=30.4 * months)].reset_index(drop=True)
        rows = session_rows(df, "XAU", 1.0, max_stop=params["max_stop"])
        pnl = np.array([r[3] for r in rows]) * 100 * lot
        return _summary([str(r[0]) for r in rows], [r[2] for r in rows], pnl, initial, label,
                        "Asian range 00:00-07:00 UTC; first 15-minute close outside it between 07:00 and 12:00 UTC; exit 17:00 UTC or at the stop. "
                        "Most of the profit came from 2026, when gold became much more volatile (and the risk per trade grew with it). Past data, not financial advice.")
    if kind == "barhold":
        from .data import load_ohlc
        from .barhold_test import run as bh_run
        path = os.path.join(data_dir, "XAUUSD_M1.csv")
        if not os.path.exists(path):
            raise FileNotFoundError("data/XAUUSD_M1.csv not found. Export gold M1 bars from MT5 and convert them with convert_mt5_csv.py.")
        df = load_ohlc(path)
        if months:
            df = df[df["timestamp"] >= df["timestamp"].iloc[-1] - pd.Timedelta(days=30.4 * months)].reset_index(drop=True)
        tr = bh_run(df, params["tf"], params["trigger"])
        pnl = tr["pnl"].to_numpy() * 100 * lot
        return _summary([str(x) for x in tr["time"]], list(tr["side"]), pnl, initial, label,
                        f"{len(df):,} one-minute gold bars. Enters after a ${params['trigger']} move into the candle, exits at the candle close, "
                        f"$6 safety stop, spread and slippage charged. Past data, not financial advice.")
    if kind == "trend":
        from .data import load_ohlc
        from .trend import donchian, resample
        path = os.path.join(data_dir, "XAUUSD_M15.csv")
        if not os.path.exists(path):
            raise FileNotFoundError("data/XAUUSD_M15.csv not found. Export gold M15 bars from MT5 and convert them with convert_mt5_csv.py.")
        df = load_ohlc(path)
        if months:
            df = df[df["timestamp"] >= df["timestamp"].iloc[-1] - pd.Timedelta(days=30.4 * months)].reset_index(drop=True)
        tr = donchian(resample(df, params["rule"]), params["n_in"], params["n_out"], params.get("long_only", False))
        pnl = tr["pnl"].to_numpy() * 100 * lot
        return _summary([str(x) for x in tr["exit"]], list(tr["side"]), pnl, initial, label,
                        f"{len(df):,} gold 15m bars rebuilt as {params['rule']} bars. Enters next bar open, exits when price breaks the shorter channel; "
                        f"spread, slippage and swap charged, {lot} lots. Gold rose strongly in 2024-25, so compare with simply holding gold. Past data, not financial advice.")
    from .stack_replay import load, replay_stack
    path = os.path.join(data_dir, "ticks_XAUUSD.csv")
    if not os.path.exists(path):
        raise FileNotFoundError("data/ticks_XAUUSD.csv not found. Record ticks first with scalp_lab.tick_recorder.")
    t, b, a = load(path)
    r = replay_stack(t, b, a, params, detail=True)
    if not r.get("series"):
        return dict(trades=0, note="The replay opened no trades on the recorded ticks.")
    ser = r["series"]; scale = 1.0
    return _summary([time.strftime("%Y-%m-%d %H:%M", time.gmtime(x[0])) for x in ser], [x[1] for x in ser], [x[2] * scale for x in ser],
                    initial, label, f"{len(t):,} recorded ticks over {(t[-1] - t[0]) / 3600:.1f} hours (months filter ignored). Past data, not financial advice.")


class Job:
    def __init__(self, on_done=None):
        self.lock = threading.Lock(); self.state = dict(status="idle"); self.on_done = on_done

    def start(self, key: str, months: int, initial: float, lot: float, data_dir: str = "data") -> None:
        if key not in STRATS:
            raise ValueError("Unknown strategy.")
        if not 100 <= initial <= 1_000_000 or not 0.01 <= lot <= 1.0 or not 0 <= months <= 36:
            raise ValueError("Initial balance 100-1,000,000, lot 0.01-1.0, months 0-36.")
        with self.lock:
            if self.state["status"] == "running":
                raise ValueError("A backtest is already running.")
            self.state = dict(status="running", started=time.time(), strategy=STRATS[key][0])
        threading.Thread(target=self._go, args=(key, months, initial, lot, data_dir), daemon=True).start()

    def _go(self, key, months, initial, lot, data_dir):
        try:
            res = run(key, months, initial, lot, data_dir)
            self.state = dict(status="done", result=res, strategy=STRATS[key][0], finished=time.time())
            if self.on_done:
                self.on_done(f"Backtest completed: {STRATS[key][0]} ({res.get('total_return_pct', 0):+.2f}% on {res.get('trades', 0)} trades)")
        except Exception as e:
            self.state = dict(status="error", error=f"{type(e).__name__}: {e}")
