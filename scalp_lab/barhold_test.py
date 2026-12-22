"""Honest test of the CANDLE-HOLD rule using 1-minute gold bars (so we know the order of events inside each candle).
Rule: inside a bar of `tf` minutes, once `wait` of it has passed (and before `until`), if price is at least `trigger` dollars away
from that bar's open, enter in that direction. Hold to the bar's final minute. A wide safety stop `sl` is checked on every 1-minute high/low
(stop first if the same minute reaches both). Costs: spread + slippage on every trade.
Run:  python -m scalp_lab.barhold_test --data data/XAUUSD_M1.csv      Past data only. Not financial advice."""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd
from .data import load_ohlc

COST = 0.20     # spread $0.15 + slippage $0.05 per trade, price units


def run(m1: pd.DataFrame, tf_min: int = 15, trigger: float = 2.0, wait: float = 0.33, until: float = 0.7, sl: float = 6.0, cost: float = COST) -> pd.DataFrame:
    t = m1["timestamp"]; grp = (t.dt.floor(f"{tf_min}min")).to_numpy()
    o = m1["open"].to_numpy(); h = m1["high"].to_numpy(); l = m1["low"].to_numpy(); c = m1["close"].to_numpy()
    starts = np.r_[0, np.flatnonzero(grp[1:] != grp[:-1]) + 1, len(grp)]
    rows = []
    for a, b in zip(starts[:-1], starts[1:]):
        n = b - a
        if n < tf_min * 0.8:
            continue                                            # incomplete candle (gap / weekend)
        bo = o[a]; i0 = int(np.ceil(wait * tf_min)); i1 = min(int(until * tf_min), n - 2)
        entry = side = None
        for k in range(i0, i1 + 1):                             # decision at the CLOSE of minute k, enter there
            mv = c[a + k] - bo
            if abs(mv) >= trigger:
                side = 1 if mv > 0 else -1; entry = c[a + k] + (cost / 2 if side == 1 else -cost / 2); kk = k; break
        if side is None:
            continue
        stop = entry - side * sl; exit_px = c[b - 1] - side * cost / 2; why = "candle close"
        for j in range(a + kk + 1, b):                          # stop-first on every later minute
            if (side == 1 and l[j] <= stop) or (side == -1 and h[j] >= stop):
                exit_px = stop - side * cost / 2; why = "safety stop"; break
        rows.append((t.iloc[a], side, round(float(side * (exit_px - entry)), 3), why))
    return pd.DataFrame(rows, columns=["time", "side", "pnl", "why"])


def summary(tr: pd.DataFrame, lot: float = 0.01) -> dict:
    if tr.empty:
        return dict(trades=0)
    p = tr["pnl"].to_numpy() * 100 * lot; yr = tr["time"].dt.year.to_numpy()
    return dict(trades=len(p), win_pct=round(float((p > 0).mean()) * 100, 1), net=round(float(p.sum()), 2), avg=round(float(p.mean()), 3),
                stops=int((tr["why"] == "safety stop").sum()), by_year={int(y): round(float(p[yr == y].sum()), 2) for y in np.unique(yr)})


def main(path: str) -> None:
    m1 = load_ohlc(path)
    print(f"{len(m1):,} one-minute bars, {m1['timestamp'].iloc[0].date()} to {m1['timestamp'].iloc[-1].date()} (0.01 lot, costs included)\n")
    for tf in (5, 15, 30):
        for trig in (1.0, 2.0, 3.0, 5.0):
            print(f"M{tf:<2d} trigger ${trig:<3}: {summary(run(m1, tf, trig, sl=6.0))}")
    print("\nIt only counts as promising if it is positive in most years AND for several nearby settings. Not financial advice.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data/XAUUSD_M1.csv"); main(ap.parse_args().data)
