"""Replay the TICK STACKER rules on recorded ticks (time_msc,bid,ask) to test settings before risking anything.
Run:  python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv            (one run with the dashboard defaults)
      python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv --sweep    (many settings, ranked)
Past data only. Not financial advice."""
from __future__ import annotations
import argparse, itertools
import numpy as np
import pandas as pd

BASE = dict(lot=0.01, sl=0.8, rr=3.0, max_stack=5, step_s=2.0, min_body=0.30, reverse=0.30, lock_r=1.0,
            max_hold_s=90.0, cooldown_s=10.0, tf_s=60, delay=0.3, near=0.0, no_flip=False, max_spread=0.40,
            basket_tp=0.0, basket_sl=0.0, disaster_sl=4.0,
            min_vol=0.0, vol_win=10, hours=None, spread_mult=0.0)


def replay_stack(t, bid, ask, p: dict, detail: bool = False) -> dict:
    q = dict(BASE); q.update(p); cs = 100.0 * q["lot"]
    basket = q["basket_tp"] > 0 or q["basket_sl"] > 0
    ok_vol = None                                   # entry filters: volatility over the last vol_win seconds, allowed UTC hours, spread
    if q["min_vol"] > 0 and len(t):
        ms = pd.Series((np.asarray(ask) + np.asarray(bid)) / 2, index=pd.to_datetime(np.asarray(t), unit="s"))
        rg = (ms.rolling(f"{int(q['vol_win'])}s").max() - ms.rolling(f"{int(q['vol_win'])}s").min()).to_numpy()
        ok_vol = rg >= q["min_vol"]
    hrs = None if q["hours"] is None else set(int(h) for h in q["hours"])
    stop_d = q["disaster_sl"] if basket else q["sl"]; tp = float("inf") if basket else q["sl"] * q["rr"]
    pos: list = []; pend: list = []; pnls: list = []; reasons: list = []; times: list = []; sides: list = []; now_t = [0.0]
    cur_b = None; o = hi = lo = 0.0; used = 0; last_entry = -1e9; cool = -1e9; first_t = None; peak = 0.0; stacks = 0

    def close_all(i_ask, i_bid, why):
        nonlocal pos, first_t
        for x in pos:
            ex = i_bid if x[0] == 1 else i_ask
            pnls.append(((ex - x[1]) if x[0] == 1 else (x[1] - ex)) * cs); reasons.append(why); times.append(now_t[0]); sides.append(x[0])
        pos = []; first_t = None

    for i in range(len(t)):
        ti, b, a = t[i], bid[i], ask[i]; now_t[0] = ti; mid = (a + b) / 2; bk = int(ti // q["tf_s"])
        if bk != cur_b:
            cur_b, o, hi, lo, used = bk, mid, mid, mid, 0
        hi = max(hi, mid); lo = min(lo, mid)
        while pend and ti >= pend[0][0]:                                  # delayed fills
            _, d = pend.pop(0)
            pos.append((d, a if d == 1 else b, ti))
            if first_t is None:
                first_t, peak = ti, -9.0
        if pos:
            keep = []                                                      # per-position broker stop / target
            for x in pos:
                pr = (b - x[1]) if x[0] == 1 else (x[1] - a)
                if pr <= -stop_d:
                    pnls.append(-stop_d * cs); reasons.append("stop"); times.append(ti); sides.append(x[0])
                elif pr >= tp:
                    pnls.append(tp * cs); reasons.append("target"); times.append(ti); sides.append(x[0])
                else:
                    keep.append(x)
            pos = keep
            if not pos:
                first_t = None; stacks += 1; cool = ti + q["cooldown_s"]
        if pos:
            prof = [((b - x[1]) if x[0] == 1 else (x[1] - a)) for x in pos]
            avg = float(np.mean(prof)); peak = max(peak, avg); fl = sum(prof) * cs
            if basket and q["basket_tp"] > 0 and fl >= q["basket_tp"]:
                close_all(a, b, "basket target"); stacks += 1; cool = ti + q["cooldown_s"]
            elif basket and q["basket_sl"] > 0 and fl <= -q["basket_sl"]:
                close_all(a, b, "basket stop"); stacks += 1; cool = ti + q["cooldown_s"]
            elif not basket and avg >= q["sl"] * q["lock_r"] and peak - avg >= q["reverse"]:
                close_all(a, b, "lock"); stacks += 1; cool = ti + q["cooldown_s"]
            elif ti - first_t >= q["max_hold_s"]:
                close_all(a, b, "time"); stacks += 1; cool = ti + q["cooldown_s"]
        side = pos[0][0] if pos else 0
        if ti >= cool and ti - last_entry >= q["step_s"] and len(pos) + len(pend) < q["max_stack"] and a - b <= q["max_spread"] \
                and (ok_vol is None or ok_vol[i]) and (hrs is None or int(ti // 3600) % 24 in hrs) \
                and (q["spread_mult"] <= 0 or q["min_vol"] <= 0 or q["min_vol"] >= q["spread_mult"] * (a - b)):
            body = mid - o; d = 1 if body >= q["min_body"] else -1 if body <= -q["min_body"] else 0
            if d and side in (0, d) and not (q["no_flip"] and used and used != d):
                if q["near"] <= 0 or ((hi - mid) <= q["near"] if d == 1 else (mid - lo) <= q["near"]):
                    pend.append((ti + q["delay"], d)); last_entry = ti; used = d
    x = np.array(pnls)
    if not len(x):
        return dict(trades=0)
    r = np.array(reasons); w = x[x > 0]; l = x[x < 0]
    res = dict(trades=len(x), stacks=stacks, win_pct=round(float((x > 0).mean()) * 100, 1), net=round(float(x.sum()), 2),
                avg=round(float(x.mean()), 3), avg_win=round(float(w.mean()), 2) if len(w) else 0.0,
                avg_loss=round(float(l.mean()), 2) if len(l) else 0.0, stop_pct=round(float((r == "stop").mean()) * 100, 1),
                lock_or_time_pct=round(float(np.isin(r, ["lock", "time", "basket target"]).mean()) * 100, 1),
                basket_stop_pct=round(float((r == "basket stop").mean()) * 100, 1))
    if detail:
        res["series"] = [(float(a), int(b), float(c)) for a, b, c in zip(times, sides, pnls)]
    return res


def diagnose(t, bid, ask, min_body=0.30, tf_s=60, hold_s=90.0, delay=0.3, sl=0.8, rr=3.0):
    """WHY does the rule lose? For every candle, find the first moment the candle is min_body away from its open
    (the bot's trigger), enter in that direction, and measure what price does over the next hold_s seconds."""
    mid = (bid + ask) / 2; bk = (t // tf_s).astype(np.int64); ev = []
    starts = np.r_[0, np.flatnonzero(np.diff(bk)) + 1]; ends = np.r_[starts[1:], len(t)]
    for a, b in zip(starts, ends):
        body = mid[a:b] - mid[a]; hit = np.flatnonzero(np.abs(body) >= min_body)
        if not len(hit):
            continue
        i0 = a + hit[0]; d = 1 if body[hit[0]] > 0 else -1
        ie = int(np.searchsorted(t, t[i0] + delay)); ix = int(np.searchsorted(t, t[ie] + hold_s)) if ie < len(t) else len(t)
        if ie >= len(t) - 1 or ix >= len(t):
            continue
        entry = ask[ie] if d == 1 else bid[ie]
        pr = (bid[ie:ix + 1] - entry) if d == 1 else (entry - ask[ie:ix + 1])        # profit if closed at each tick
        up = np.flatnonzero(pr >= sl * rr); dn = np.flatnonzero(pr <= -sl)
        first_win = (len(up) > 0) and (len(dn) == 0 or up[0] < dn[0])
        ev.append((t[ie], d, pr[-1], pr.max(), pr.min(), first_win, len(dn) > 0 and (len(up) == 0 or dn[0] < up[0]),
                   pr.max() >= sl))
    if len(ev) < 10:
        return dict(events=len(ev), note="too few candle triggers in this file")
    e = np.array(ev, dtype=float); hrs = ((e[:, 0] // 3600) % 24).astype(int)
    out = dict(events=len(e), spread_avg=round(float(np.mean(ask - bid)), 3),
               continued_pct=round(float((e[:, 2] > 0).mean()) * 100, 1), avg_result_after_hold=round(float(e[:, 2].mean()), 3),
               avg_best_point_MFE=round(float(e[:, 3].mean()), 2), avg_worst_point_MAE=round(float(e[:, 4].mean()), 2),
               reached_plus_stop_pct=round(float(e[:, 7].mean()) * 100, 1), stop_hit_first_pct=round(float(e[:, 6].mean()) * 100, 1),
               target_hit_first_pct=round(float(e[:, 5].mean()) * 100, 1))
    out["by_utc_hour"] = {int(h): dict(n=int((hrs == h).sum()), avg_MFE=round(float(e[hrs == h, 3].mean()), 2),
                                       continued_pct=round(float((e[hrs == h, 2] > 0).mean()) * 100)) for h in sorted(set(hrs))}
    return out


def load(path: str):
    d = pd.read_csv(path)
    return d["time_msc"].to_numpy() / 1000.0, d["bid"].to_numpy(), d["ask"].to_numpy()


def sweep(t, bid, ask) -> pd.DataFrame:
    rows = []
    grid = dict(sl=[0.8, 1.5, 2.5, 4.0], min_body=[0.3, 0.8, 1.5], max_stack=[1, 5], max_hold_s=[90, 300], no_flip=[False, True],
                near=[0.0, 0.3])
    keys = list(grid)
    for vals in itertools.product(*grid.values()):
        p = dict(zip(keys, vals)); r = replay_stack(t, bid, ask, p)
        if r.get("trades", 0) >= 30:
            rows.append({**p, **r})
    return pd.DataFrame(rows).sort_values("net", ascending=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--ticks", required=True); ap.add_argument("--sweep", action="store_true")
    a = ap.parse_args(); t, bd, ak = load(a.ticks)
    print(f"{len(t):,} ticks over {(t[-1] - t[0]) / 3600:.1f} hours")
    if a.sweep:
        pd.set_option("display.width", 220)
        sw = sweep(t, bd, ak); half = len(t) // 2
        print("\nTOP 8 by net money (whole data):"); print(sw.head(8).to_string(index=False))
        print("\nWORST 3:"); print(sw.tail(3).to_string(index=False))
        print("\nCheck the best setting on each half separately (a real edge must win on both):")
        keys = ["sl", "min_body", "max_stack", "max_hold_s", "no_flip", "near"]
        for _, row in sw.head(3).iterrows():
            pp = {k2: row[k2] for k2 in keys}
            print(pp, "first half:", replay_stack(t[:half], bd[:half], ak[:half], pp).get("net"),
                  "| second half:", replay_stack(t[half:], bd[half:], ak[half:], pp).get("net"))
    else:
        print("\nWHY IT LOSES - what price does after the bot's trigger (one position, 90 s):")
        for key, val in diagnose(t, bd, ak).items():
            print(f"  {key}: {val}")
        print()
        print("careful stacker :", replay_stack(t, bd, ak, {}))
        vid = dict(lot=0.02, max_stack=10, step_s=0.5, basket_tp=4.0, basket_sl=10.0, disaster_sl=4.0, max_hold_s=120)
        print("video-style     :", replay_stack(t, bd, ak, vid))
        for tpv, slv in ((2, 10), (4, 10), (8, 10), (4, 20)):
            print(f"  basket tp {tpv} / stop {slv}:", replay_stack(t, bd, ak, {**vid, "basket_tp": tpv, "basket_sl": slv}))
    print("\nPast data, not financial advice.")
