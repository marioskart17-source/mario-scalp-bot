"""Honest bar-based backtester. One position at a time, bid prices, spread + slippage + swap + commission.
Pessimistic rule: if stop and target are both inside one bar, the STOP is assumed hit first."""
from __future__ import annotations
import argparse
from dataclasses import dataclass
import numpy as np
import pandas as pd
import yaml

from .data import load_ohlc
from .strategy import make_signals


@dataclass
class Costs:
    spread: float
    slippage: float = 0.0
    swap_per_day: float = 0.0
    commission_price: float = 0.0   # commission converted to price units


def simulate(df: pd.DataFrame, sig: np.ndarray, tp: float, sl: float, max_hold: int,
             costs: Costs, rollover_hour: int = 22) -> pd.DataFrame:
    """Return one row per trade with pnl in PRICE units, after all costs."""
    o = df["open"].to_numpy(); h = df["high"].to_numpy(); l = df["low"].to_numpy(); c = df["close"].to_numpy()
    ts = df["timestamp"].to_numpy()
    n = len(df); sp, sg = costs.spread, costs.slippage
    rows = []
    i = 0
    while i < n - 2:
        s = sig[i]
        if s == 0:
            i += 1
            continue
        k = i + 1                                   # entry bar
        e = o[k] + sp + sg if s == 1 else o[k] - sg # buy pays ask, sell hits bid
        exit_px = None; reason = "time"; j_end = min(k + max_hold, n - 1)
        for j in range(k, j_end + 1):
            if s == 1:                              # long: exit at bid
                hit_sl = l[j] <= e - sl
                hit_tp = h[j] >= e + tp
                if hit_sl:                          # stop first if both
                    exit_px = e - sl - sg; reason = "sl"; break
                if hit_tp:
                    exit_px = e + tp; reason = "tp"; break
            else:                                   # short: exit buying at ask = bid + spread
                hit_sl = h[j] + sp >= e + sl
                hit_tp = l[j] + sp <= e - tp
                if hit_sl:
                    exit_px = e + sl + sg; reason = "sl"; break
                if hit_tp:
                    exit_px = e - tp; reason = "tp"; break
        if exit_px is None:
            j = j_end
            exit_px = c[j] - sg if s == 1 else c[j] + sp + sg
        pnl = (exit_px - e) if s == 1 else (e - exit_px)
        t0, t1 = pd.Timestamp(ts[k]), pd.Timestamp(ts[j])
        rolls = _rollovers(t0, t1, rollover_hour)
        pnl -= rolls * costs.swap_per_day + costs.commission_price
        rows.append((t0, t1, int(s), e, exit_px, pnl, reason, j - k + 1))
        i = j + 1                                   # next signal only after this trade is closed
    return pd.DataFrame(rows, columns=["entry_time", "exit_time", "side", "entry", "exit", "pnl", "reason", "bars"])


def _rollovers(t0: pd.Timestamp, t1: pd.Timestamp, hour: int) -> int:
    first = t0.normalize() + pd.Timedelta(hours=hour)
    if first <= t0:
        first += pd.Timedelta(days=1)
    if first > t1:
        return 0
    return int((t1 - first).days) + 1


def stats(trades: pd.DataFrame, contract_size: float, lot: float, seed: int = 1) -> dict:
    if trades.empty:
        return dict(trades=0)
    p = trades["pnl"].to_numpy(); money = p * contract_size * lot
    eq = np.cumsum(money)
    dd = float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max())
    wins, losses = money[money > 0].sum(), -money[money < 0].sum()
    streak = best = 0
    for m in money:
        streak = streak + 1 if m < 0 else 0
        best = max(best, streak)
    rng = np.random.default_rng(seed)
    boot = rng.choice(money, (1000, len(money))).mean(axis=1)
    return dict(trades=len(p), win_pct=round(float((p > 0).mean()) * 100, 1),
                avg_money=round(float(money.mean()), 4), total_money=round(float(money.sum()), 2),
                profit_factor=round(float(wins / losses), 2) if losses > 0 else float("inf"),
                max_dd_money=round(dd, 2), longest_loss_streak=best, worst_trade=round(float(money.min()), 2),
                ci95_lo=round(float(np.percentile(boot, 2.5)), 4), ci95_hi=round(float(np.percentile(boot, 97.5)), 4))


def run(cfg: dict, symbol: str, data_path: str, out_dir: str = "results", only: list | None = None) -> pd.DataFrame:
    sc = cfg["symbols"][symbol]; grid = cfg["grid"][symbol]
    costs = Costs(sc["spread"], sc["slippage"], sc["swap_per_day"],
                  sc["commission_per_lot"] / (sc["contract_size"] * sc["lot"]) if sc["commission_per_lot"] else 0.0)
    df = load_ohlc(data_path)
    cut = int(len(df) * cfg["split"])
    ins, oos = df.iloc[:cut].reset_index(drop=True), df.iloc[cut:].reset_index(drop=True)
    print(f"{symbol}: {len(df):,} bars  {df.timestamp.iloc[0]} -> {df.timestamp.iloc[-1]}  (in-sample {len(ins):,} / out-of-sample {len(oos):,})")
    out = []
    for vname, v in cfg["variants"].items():
        if only and not any(vname.startswith(x) for x in only):
            continue
        best = None
        for tp in grid["tp"]:
            for sl in grid["sl"]:
                for mh in grid["max_hold"]:
                    tr = simulate(ins, make_signals(ins, v), tp, sl, mh, costs, cfg["rollover_hour_utc"])
                    st = stats(tr, sc["contract_size"], sc["lot"])
                    if st["trades"] >= 100 and (best is None or st["avg_money"] > best[1]["avg_money"]):
                        best = ((tp, sl, mh), st)
        if best is None:
            continue
        (tp, sl, mh), st_in = best
        tr_o = simulate(oos, make_signals(oos, v), tp, sl, mh, costs, cfg["rollover_hour_utc"])
        st_o = stats(tr_o, sc["contract_size"], sc["lot"])
        out.append(dict(symbol=symbol, variant=vname, tp=tp, sl=sl, max_hold=mh,
                        **{f"IS_{k}": v for k, v in st_in.items()}, **{f"OOS_{k}": v for k, v in st_o.items()}))
        print(f"  {vname:15s} best-on-IS tp={tp} sl={sl} hold={mh} | IS avg {st_in['avg_money']:+.3f} ({st_in['trades']} tr) "
              f"| OOS avg {st_o.get('avg_money', 0):+.3f} ({st_o.get('trades', 0)} tr, win {st_o.get('win_pct', 0)}%, "
              f"PF {st_o.get('profit_factor', 0)}, DD {st_o.get('max_dd_money', 0)})")
    res = pd.DataFrame(out)
    import os; os.makedirs(out_dir, exist_ok=True)
    res.to_csv(f"{out_dir}/results_{symbol}.csv", index=False)
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="Mario Scalp Bot backtest (research only, not financial advice)")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--only", nargs="*", help="run only variants whose name starts with these")
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config))
    run(cfg, a.symbol, a.data, only=a.only)
    print("\nPast results on past data. Not financial advice. Money = fixed lot from config, after all costs.")


if __name__ == "__main__":
    main()
