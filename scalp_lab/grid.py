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


def run_grid_sides(df: pd.DataFrame, step: float, mult: float, tp: float, max_lv: int, sides=("buy", "sell"),
                   base: float = 0.01, spread: float = 0.15, slip: float = 0.05, swap_per_day: float = 0.30,
                   cs: int = 100, lev: int = 500, start: float = 1000.0, rollover_hour: int = 22) -> dict:
    """Two independent capped baskets (buy and/or sell) sharing one account. Pessimistic: worst-case price for
    BOTH baskets is used inside the same bar. Margin is the SUM of lots (no hedge credit)."""
    H, L, C = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    hrs = df["timestamp"].dt.hour.to_numpy(); dow = df["timestamp"].dt.dayofweek.to_numpy()
    bal = start; B: list = []; S: list = []          # entries: (price, lots)
    wipes = baskets = 0; peak = start; maxdd = 0.0; maxlots = 0.0
    for i in range(len(C)):
        if i and hrs[i] >= rollover_hour > hrs[i - 1]:
            lots_all = sum(p[1] for p in B) + sum(p[1] for p in S)
            bal -= lots_all * cs * swap_per_day * (3 if dow[i] == 2 else 1)
        if "buy" in sides and not B:
            B = [(C[i] + spread + slip, base)]
        if "sell" in sides and not S:
            S = [(C[i] - slip, base)]
        addB = addS = False
        while B and len(B) < max_lv and L[i] <= B[-1][0] - step:
            B.append((B[-1][0] - step, round(base * mult ** len(B), 2))); addB = True
        while S and len(S) < max_lv and H[i] >= S[-1][0] + step:
            S.append((S[-1][0] + step, round(base * mult ** len(S), 2))); addS = True
        lots = sum(p[1] for p in B) + sum(p[1] for p in S); maxlots = max(maxlots, lots)
        eq = bal + sum((L[i] - p[0]) * p[1] * cs for p in B) + sum((p[0] - (H[i] + spread)) * p[1] * cs for p in S)
        if eq <= 0.5 * lots * cs * C[i] / lev:
            wipes += 1; bal = start; B = []; S = []; peak = start; continue
        maxdd = max(maxdd, (peak - eq) / peak)
        if B:
            lb = sum(p[1] for p in B); avg = sum(p[0] * p[1] for p in B) / lb
            if (C[i] if addB else H[i]) >= avg + tp + slip:
                bal += sum((avg + tp - p[0]) * p[1] * cs for p in B); B = []; baskets += 1; peak = max(peak, bal)
        if S:
            ls = sum(p[1] for p in S); avg = sum(p[0] * p[1] for p in S) / ls
            if (C[i] + spread if addS else L[i] + spread) <= avg - tp - slip:
                bal += sum((p[0] - (avg - tp)) * p[1] * cs for p in S); S = []; baskets += 1; peak = max(peak, bal)
    flo = sum((C[-1] - p[0]) * p[1] * cs for p in B) + sum((p[0] - (C[-1] + spread)) * p[1] * cs for p in S)
    return dict(baskets=baskets, wipes=wipes, end_equity=round(bal + flo), worst_dd_pct=round(maxdd * 100),
                max_lots=round(maxlots, 2))


def by_period(df: pd.DataFrame) -> dict:
    y = df["timestamp"].dt.year
    return {str(k): df[y == k].reset_index(drop=True) for k in sorted(y.unique())}


def main_both(path: str) -> pd.DataFrame:
    d = load_ohlc(path); rows = []
    for (s, m, t, lv) in [(3, 1.0, 2, 4), (3, 1.5, 2, 6)]:
        for sides in (("buy",), ("sell",), ("buy", "sell")):
            for name, part in list(by_period(d).items()) + [("ALL", d)]:
                r = run_grid_sides(part, s, m, t, lv, sides)
                rows.append(dict(cfg=f"step{s} x{m} tp{t} lv{lv}", sides="+".join(sides), period=name, bars=len(part), **r))
    return pd.DataFrame(rows)
