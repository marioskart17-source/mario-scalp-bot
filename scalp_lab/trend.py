"""Slow trend-following test on gold (H1/H4 bars built from your M15 export).
Donchian breakout: buy when the close breaks the highest high of the last N bars, sell when it breaks the lowest low;
exit when the close breaks the opposite M-bar channel (trailing exit). Spread, slippage and swap are charged.
Run:  python -m scalp_lab.trend            Past data only. Not financial advice."""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd
from .data import load_ohlc

COST_SPREAD, COST_SLIP, SWAP_DAY = 0.25, 0.05, 0.30      # price units ($/oz), same as the other backtests


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.set_index("timestamp").resample(rule, label="left", closed="left")
    out = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last")).dropna().reset_index()
    return out


def donchian(bars: pd.DataFrame, n_in: int = 20, n_out: int = 10, long_only: bool = False) -> pd.DataFrame:
    """One row per trade: entry/exit time, side, pnl in price units after costs. Entry/exit at the NEXT bar's open."""
    c = bars["close"].to_numpy(); o = bars["open"].to_numpy(); ts = bars["timestamp"].to_numpy()
    hi_in = bars["high"].rolling(n_in).max().shift(1).to_numpy(); lo_in = bars["low"].rolling(n_in).min().shift(1).to_numpy()
    hi_out = bars["high"].rolling(n_out).max().shift(1).to_numpy(); lo_out = bars["low"].rolling(n_out).min().shift(1).to_numpy()
    rows = []; side = 0; e = 0.0; et = None
    for i in range(max(n_in, n_out) + 1, len(c) - 1):
        if side == 0:
            if c[i] > hi_in[i]:
                side, e, et = 1, o[i + 1] + COST_SPREAD + COST_SLIP, ts[i + 1]
            elif c[i] < lo_in[i] and not long_only:
                side, e, et = -1, o[i + 1] - COST_SLIP, ts[i + 1]
        elif side == 1 and c[i] < lo_out[i]:
            x = o[i + 1] - COST_SLIP; days = (ts[i + 1] - et) / np.timedelta64(1, "D")
            rows.append((et, ts[i + 1], 1, x - e - SWAP_DAY * days)); side = 0
        elif side == -1 and c[i] > hi_out[i]:
            x = o[i + 1] + COST_SPREAD + COST_SLIP; days = (ts[i + 1] - et) / np.timedelta64(1, "D")
            rows.append((et, ts[i + 1], -1, e - x - SWAP_DAY * days)); side = 0
    return pd.DataFrame(rows, columns=["entry", "exit", "side", "pnl"])


def summarize(tr: pd.DataFrame, lot: float = 0.01) -> dict:
    if tr.empty:
        return dict(trades=0)
    p = tr["pnl"].to_numpy() * 100 * lot
    yr = tr["exit"].dt.year if hasattr(tr["exit"], "dt") else pd.to_datetime(tr["exit"]).dt.year
    return dict(trades=len(p), win_pct=round(float((p > 0).mean()) * 100, 1), net=round(float(p.sum()), 2),
                avg=round(float(p.mean()), 2), worst=round(float(p.min()), 2), best=round(float(p.max()), 2),
                by_year={int(k): round(float(v), 2) for k, v in pd.Series(p).groupby(yr.to_numpy()).sum().items()})


def main(path: str = "data/XAUUSD_M15.csv") -> None:
    df = load_ohlc(path)
    print(f"{len(df):,} M15 bars, {df['timestamp'].iloc[0].date()} to {df['timestamp'].iloc[-1].date()}  (0.01 lot, costs included)\n")
    for rule, name in (("1h", "H1"), ("4h", "H4")):
        bars = resample(df, rule)
        for n_in, n_out in ((20, 10), (40, 20), (55, 20), (100, 50)):
            for lo in (False, True):
                s = summarize(donchian(bars, n_in, n_out, lo))
                print(f"{name} breakout {n_in}/{n_out} {'long-only' if lo else 'long+short':10s}: {s}")
    print("\nA real edge must be positive in MOST years, not just one. Past data, not financial advice.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data/XAUUSD_M15.csv"); main(ap.parse_args().data)
