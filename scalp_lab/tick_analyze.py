"""Answer: is a 1-10 second scalp even possible after the spread?
For each horizon h: enter at the ask (buy) or bid (sell) at every tick, exit h seconds later at bid/ask.
Reports average result per trade in price units and the share of trades that make money, for
(a) random direction (pure cost), (b) 'follow the last 1s move', (c) 'fade the last 1s move'.
Not financial advice."""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd


def analyze(ticks: pd.DataFrame, horizons=(1, 2, 5, 10), lookback=1.0, delay=0.0) -> pd.DataFrame:
    t = ticks["time_msc"].to_numpy() / 1000.0
    bid, ask = ticks["bid"].to_numpy(), ticks["ask"].to_numpy()
    mid = (bid + ask) / 2
    rows = []
    for h in horizons:
        ie = np.searchsorted(t, t + delay)                     # entry = first tick after the delay
        ix = np.searchsorted(t, t + delay + h)                 # exit  = first tick after h more seconds
        ip = np.searchsorted(t, t - lookback, side="right") - 1
        ok = (ix < len(t)) & (ie < len(t)) & (ip >= 0)
        i = np.arange(len(t))[ok]; e, x, p = ie[ok], ix[ok], ip[ok]
        buy = bid[x] - ask[e]                                  # long: pay ask, sell at bid
        sell = bid[e] - ask[x]                                 # short: sell at bid, buy back at ask
        mv = mid[i] - mid[p]
        for name, pnl in (("random", (buy + sell) / 2),
                          ("follow", np.where(mv > 0, buy, np.where(mv < 0, sell, np.nan))),
                          ("fade", np.where(mv > 0, sell, np.where(mv < 0, buy, np.nan)))):
            v = pnl[~np.isnan(pnl)]
            if len(v):
                rows.append(dict(hold_s=h, rule=name, trades=len(v), avg=round(float(v.mean()), 5),
                                 win_pct=round(float((v > 0).mean()) * 100, 1),
                                 avg_spread=round(float((ask - bid).mean()), 5),
                                 avg_abs_move=round(float(np.abs(mid[x] - mid[e]).mean()), 5)))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--ticks", required=True)
    ap.add_argument("--delay", type=float, default=0.3, help="assumed order delay in seconds")
    a = ap.parse_args()
    d = pd.read_csv(a.ticks)
    print(f"{len(d):,} ticks over {(d.time_msc.iloc[-1]-d.time_msc.iloc[0])/3.6e6:.1f} hours, assumed delay {a.delay}s")
    print(analyze(d, delay=a.delay).to_string(index=False))
    print("\nIf 'avg' is negative for every rule, the spread beats the moves. Not financial advice.")
