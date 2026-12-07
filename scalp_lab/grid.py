"""Phase 2 research: capped BUY-ONLY grid on gold. Includes spread, slippage, daily swap and a margin stop-out.
Research only. Fills are optimistic (TP assumed filled when touched), so treat results as a best case."""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd
from .data import load_ohlc


def run_grid(df: pd.DataFrame, step: float, mult: float, tp: float, max_lv: int, base: float = 0.01,
             spread: float = 0.25, slip: float = 0.05, swap_per_day: float = 0.30, cs: int = 100,
             lev: int = 500, start: float = 1000.0, rollover_hour: int = 22) -> dict:
    H, L, C = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    hrs = df["timestamp"].dt.hour.to_numpy(); days = df["timestamp"].dt.normalize().to_numpy()
    bal = start; pos: list = []; wipes = 0; baskets = 0; peak = start; maxdd = 0.0; maxlots = 0.0
    yr_bal: dict = {}
    for i in range(len(C)):
        if i and hrs[i] >= rollover_hour > hrs[i - 1] and pos:     # charge swap once per rollover
            bal -= sum(p[1] for p in pos) * cs * swap_per_day * (3 if df["timestamp"].iloc[i].dayofweek == 2 else 1)
        if not pos:
            pos = [(C[i] + spread + slip, base)]
        added = False
        while len(pos) < max_lv and L[i] <= pos[-1][0] - step:
            pos.append((pos[-1][0] - step, round(base * mult ** len(pos), 2))); added = True
        lots = sum(p[1] for p in pos); maxlots = max(maxlots, lots)
        eq = bal + sum((L[i] - p[0]) * p[1] * cs for p in pos)
        if eq <= 0.5 * lots * cs * C[i] / lev:                       # margin stop-out: account wiped
            wipes += 1; bal = start; pos = []; peak = start; continue
        maxdd = max(maxdd, (peak - eq) / peak)
        avg = sum(p[0] * p[1] for p in pos) / lots
        px = C[i] if added else H[i]
        if px >= avg + tp + slip:
            bal += sum((avg + tp - p[0]) * p[1] * cs for p in pos); pos = []; baskets += 1
            peak = max(peak, bal)
        yr_bal[str(df["timestamp"].iloc[i].year)] = bal + sum((C[i] - p[0]) * p[1] * cs for p in pos)
    flo = sum((C[-1] - p[0]) * p[1] * cs for p in pos)
    return dict(step=step, mult=mult, tp=tp, max_lv=max_lv, baskets=baskets, wipes=wipes,
                end_equity=round(bal + flo), worst_dd_pct=round(maxdd * 100), max_lots=round(maxlots, 2),
                equity_by_year_end={k: round(v) for k, v in yr_bal.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); a = ap.parse_args()
    d = load_ohlc(a.data)
    rows = [run_grid(d, s, m, t, lv) for s, m, t, lv in
            [(3, 1.0, 2, 4), (3, 1.0, 2, 6), (3, 1.5, 2, 5), (3, 1.5, 2, 6), (5, 1.5, 3, 6), (8, 1.5, 4, 6)]]
    pd.set_option("display.width", 200); pd.set_option("display.max_colwidth", 80)
    print(pd.DataFrame(rows).to_string(index=False))
    print("\nResearch only, optimistic fills, past data. Not financial advice.")
