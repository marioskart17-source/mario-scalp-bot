"""Compare simple, well-known strategies on saved price files, all after costs, in basis points (1 bp = 0.01% of price) so gold and
currencies can be compared. A strategy only looks promising if it is positive in most years AND for nearby settings.
Run:  python -m scalp_lab.five_strategies --dir data     (needs XAU.csv EUR.csv GBP.csv JPY.csv, optional EUR_M5.csv)   Not financial advice."""
from __future__ import annotations
import argparse, os
import numpy as np
import pandas as pd
from .data import load_ohlc
from .trend import resample

COST = {"XAU": 0.20, "EUR": 0.00015, "GBP": 0.00020, "JPY": 0.020}      # round-trip spread+slippage in price units


def _res(rows, name):
    """rows: list of (exit_time, pnl_bps). Summarise."""
    if not rows:
        return dict(strategy=name, trades=0)
    t = pd.to_datetime([r[0] for r in rows], utc=True); p = np.array([r[1] for r in rows])
    yr = pd.Series(p).groupby(t.year.to_numpy()).sum()
    sd = np.array([r[2] for r in rows]); lg = float(p[sd == 1].sum()); sh = float(p[sd == -1].sum())
    return dict(strategy=name, long_bps=round(lg), short_bps=round(sh), trades=len(p), win_pct=round(float((p > 0).mean()) * 100, 1), avg_bps=round(float(p.mean()), 2),
                total_bps=round(float(p.sum())), years="  ".join(f"{int(k)}:{v:+.0f}" for k, v in yr.items()),
                pos_years=f"{int((yr > 0).sum())}/{len(yr)}")


def trend(df, sym, rule="1h", n_in=40, n_out=20):
    b = resample(df, rule); o = b.open.to_numpy(); c = b.close.to_numpy(); ts = b.timestamp.to_numpy()
    hi_in = b.high.rolling(n_in).max().shift(1).to_numpy(); lo_in = b.low.rolling(n_in).min().shift(1).to_numpy()
    hi_out = b.high.rolling(n_out).max().shift(1).to_numpy(); lo_out = b.low.rolling(n_out).min().shift(1).to_numpy()
    rows = []; side = 0; e = 0.0
    for i in range(max(n_in, n_out) + 1, len(c) - 1):
        if side == 0:
            if c[i] > hi_in[i]: side, e = 1, o[i + 1]
            elif c[i] < lo_in[i]: side, e = -1, o[i + 1]
        elif (side == 1 and c[i] < lo_out[i]) or (side == -1 and c[i] > hi_out[i]):
            rows.append((ts[i + 1], (side * (o[i + 1] - e) - COST[sym]) / e * 1e4, side)); side = 0
    return _res(rows, f"1 Trend breakout {rule} {n_in}/{n_out}")


def tsmom(df, sym, lookback=60):
    d = resample(df, "1D"); c = d.close.to_numpy(); ts = d.timestamp.to_numpy(); rows = []; pos = 0; e = 0.0
    for i in range(lookback, len(c) - 1):
        want = 1 if c[i] > c[i - lookback] else -1
        if want != pos:
            if pos:
                rows.append((ts[i + 1], (pos * (d.open.iloc[i + 1] - e) - COST[sym]) / e * 1e4, pos))
            pos, e = want, d.open.iloc[i + 1]
    return _res(rows, f"2 Momentum: hold the {lookback}-day direction")


def session_rows(df, sym="XAU", stop_mult=1.0, asia=(0, 7), window_end=12, exit_hour=17, max_stop=None):
    """Trades as (entry_time, bps, side, pnl_in_price_units)."""
    t = df.timestamp; day = t.dt.floor("D"); hr = t.dt.hour + t.dt.minute / 60
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close")); rows = []
    for d, g in df.groupby(day):
        idx = g.index.to_numpy()
        if len(idx) < 60: continue
        hh = hr[idx].to_numpy(); asia_i = idx[(hh >= asia[0]) & (hh < asia[1])]; trade = idx[(hh >= asia[1]) & (hh < window_end)]
        if len(asia_i) < 20 or not len(trade): continue
        hi, lo = h[asia_i].max(), l[asia_i].min(); rng = hi - lo
        if rng <= 0: continue
        side = 0
        for k in trade:
            if c[k] > hi: side = 1; break
            if c[k] < lo: side = -1; break
        if not side: continue
        j = k + 1
        if j >= len(c) or day.iloc[j] != d: continue
        e = o[j]; sd = rng * stop_mult
        if max_stop and sd > max_stop: continue
        stop = e - side * sd; px = None
        for m in range(j, idx[-1] + 1):
            if hr.iloc[m] >= exit_hour: px = o[m]; break
            if (side == 1 and l[m] <= stop) or (side == -1 and h[m] >= stop): px = stop; break
        if px is None: px = c[idx[-1]]
        rows.append((t.iloc[j], (side * (px - e) - COST[sym]) / e * 1e4, side, side * (px - e) - COST[sym]))
    return rows


def session_breakout(df, sym, stop_mult=1.0):
    return _res(session_rows(df, sym, stop_mult), "4 Session breakout (Asian range, London morning)")


def pullback(df, sym, rsi_n=14, lo=35, hi=65):
    b = resample(df, "1h"); c = b.close; ema = c.ewm(span=200).mean().to_numpy()
    dlt = c.diff(); up = dlt.clip(lower=0).ewm(alpha=1 / rsi_n).mean(); dn = (-dlt.clip(upper=0)).ewm(alpha=1 / rsi_n).mean()
    rsi = (100 - 100 / (1 + up / dn)).to_numpy(); atr = (b.high - b.low).rolling(14).mean().to_numpy()
    o, h, l, cc, ts = b.open.to_numpy(), b.high.to_numpy(), b.low.to_numpy(), c.to_numpy(), b.timestamp.to_numpy(); rows = []; i = 210
    while i < len(cc) - 2:
        side = 1 if (cc[i] > ema[i] and rsi[i] < lo) else -1 if (cc[i] < ema[i] and rsi[i] > hi) else 0
        if not side: i += 1; continue
        e = o[i + 1]; stop = e - side * 2 * atr[i]; px = None; j = i + 1
        for j in range(i + 1, min(i + 31, len(cc))):
            if (side == 1 and l[j] <= stop) or (side == -1 and h[j] >= stop): px = stop; break
            if (side == 1 and rsi[j] > 50) or (side == -1 and rsi[j] < 50): px = cc[j]; break
        if px is None: px = cc[j]
        rows.append((ts[j], (side * (px - e) - COST[sym]) / e * 1e4, side)); i = j + 1
    return _res(rows, "5 Pullback in trend (RSI dip, 200-EMA filter)")


def candle_hold(sub, sym, base_min, tf_min, trigger_pips, sl_pips=25, wait=1 / 3, until=2 / 3):
    """The owner's rule on EURUSD using 5-minute sub-bars: enter after a move from the candle open, exit at the candle close."""
    pip = 0.0001; k = tf_min // base_min; ts = sub.timestamp; grp = ts.dt.floor(f"{tf_min}min").to_numpy()
    o, h, l, c = (sub[x].to_numpy() for x in ("open", "high", "low", "close")); st = np.r_[0, np.flatnonzero(grp[1:] != grp[:-1]) + 1, len(grp)]
    rows = []; cost = COST[sym]
    for a, b in zip(st[:-1], st[1:]):
        if b - a < k: continue
        bo = o[a]; i0 = int(np.ceil(wait * k)) - 1; i1 = int(until * k) - 1; side = 0
        for q in range(max(i0, 0), i1 + 1):
            mv = c[a + q] - bo
            if abs(mv) >= trigger_pips * pip: side = 1 if mv > 0 else -1; e = c[a + q]; qq = q; break
        if not side: continue
        stop = e - side * sl_pips * pip; px = c[b - 1]
        for j in range(a + qq + 1, b):
            if (side == 1 and l[j] <= stop) or (side == -1 and h[j] >= stop): px = stop; break
        rows.append((ts.iloc[a], (side * (px - e) - cost) / e * 1e4, side))
    return _res(rows, f"6 YOUR candle-hold: {tf_min}m candle, enter after {trigger_pips} pips")


def main(d: str) -> None:
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20); out = []
    for sym in ("XAU", "EUR", "GBP", "JPY"):
        df = load_ohlc(os.path.join(d, f"{sym}.csv")); r = []
        r += [trend(df, sym, "1h", 40, 20), trend(df, sym, "4h", 55, 20), tsmom(df, sym, 60), session_breakout(df, sym), pullback(df, sym)]
        for x in r: x["symbol"] = sym
        out += r
    p = os.path.join(d, "EUR_M5.csv")
    if os.path.exists(p):
        sub = load_ohlc(p)
        for tf in (30, 60):
            for trig in (3, 5, 8):
                x = candle_hold(sub, "EUR", 5, tf, trig); x["symbol"] = "EUR"; out.append(x)
    for sym in ("XAU", "EUR", "GBP", "JPY"):
        df = load_ohlc(os.path.join(d, f"{sym}.csv")); print(f"buy-and-hold {sym}: {(df.close.iloc[-1] / df.close.iloc[0] - 1) * 1e4:+.0f} bps over the file")
    t = pd.DataFrame(out)[["symbol", "strategy", "trades", "win_pct", "avg_bps", "total_bps", "long_bps", "short_bps", "pos_years", "years"]]
    print(t.to_string(index=False))
    print("\navg_bps = average result per trade after costs in basis points. Cost of the spread alone is roughly 1-2 bps for EUR/GBP/JPY and 0.5-1 bp for gold.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--dir", default="data"); main(ap.parse_args().dir)
