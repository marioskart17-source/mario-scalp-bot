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
            basket_tp=0.0, basket_sl=0.0, disaster_sl=4.0)


def replay_stack(t, bid, ask, p: dict) -> dict:
    q = dict(BASE); q.update(p); cs = 100.0 * q["lot"]
    basket = q["basket_tp"] > 0 or q["basket_sl"] > 0
    stop_d = q["disaster_sl"] if basket else q["sl"]; tp = float("inf") if basket else q["sl"] * q["rr"]
    pos: list = []; pend: list = []; pnls: list = []; reasons: list = []
    cur_b = None; o = hi = lo = 0.0; used = 0; last_entry = -1e9; cool = -1e9; first_t = None; peak = 0.0; stacks = 0

    def close_all(i_ask, i_bid, why):
        nonlocal pos, first_t
        for x in pos:
            ex = i_bid if x[0] == 1 else i_ask
            pnls.append(((ex - x[1]) if x[0] == 1 else (x[1] - ex)) * cs); reasons.append(why)
        pos = []; first_t = None

    for i in range(len(t)):
        ti, b, a = t[i], bid[i], ask[i]; mid = (a + b) / 2; bk = int(ti // q["tf_s"])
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
                    pnls.append(-stop_d * cs); reasons.append("stop")
                elif pr >= tp:
                    pnls.append(tp * cs); reasons.append("target")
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
        if ti >= cool and ti - last_entry >= q["step_s"] and len(pos) + len(pend) < q["max_stack"] and a - b <= q["max_spread"]:
            body = mid - o; d = 1 if body >= q["min_body"] else -1 if body <= -q["min_body"] else 0
            if d and side in (0, d) and not (q["no_flip"] and used and used != d):
                if q["near"] <= 0 or ((hi - mid) <= q["near"] if d == 1 else (mid - lo) <= q["near"]):
                    pend.append((ti + q["delay"], d)); last_entry = ti; used = d
    x = np.array(pnls)
    if not len(x):
        return dict(trades=0)
    r = np.array(reasons); w = x[x > 0]; l = x[x < 0]
    return dict(trades=len(x), stacks=stacks, win_pct=round(float((x > 0).mean()) * 100, 1), net=round(float(x.sum()), 2),
                avg=round(float(x.mean()), 3), avg_win=round(float(w.mean()), 2) if len(w) else 0.0,
                avg_loss=round(float(l.mean()), 2) if len(l) else 0.0, stop_pct=round(float((r == "stop").mean()) * 100, 1),
                lock_or_time_pct=round(float(np.isin(r, ["lock", "time", "basket target"]).mean()) * 100, 1),
                basket_stop_pct=round(float((r == "basket stop").mean()) * 100, 1))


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
    a = ap.parse_args(); t, b, k = load(a.ticks)
    print(f"{len(t):,} ticks over {(t[-1] - t[0]) / 3600:.1f} hours")
    if a.sweep:
        pd.set_option("display.width", 220)
        s = sweep(t, b, k); half = len(t) // 2
        print("\nTOP 8 by net money (whole data):"); print(s.head(8).to_string(index=False))
        print("\nWORST 3:"); print(s.tail(3).to_string(index=False))
        print("\nCheck the best setting on each half separately (a real edge must win on both):")
        keys = ["sl", "min_body", "max_stack", "max_hold_s", "no_flip", "near"]
        for _, row in s.head(3).iterrows():
            p = {k2: row[k2] for k2 in keys}
            print(p, "first half:", replay_stack(t[:half], b[:half], k[:half], p).get("net"),
                  "| second half:", replay_stack(t[half:], b[half:], k[half:], p).get("net"))
    else:
        print("careful stacker :", replay_stack(t, b, k, {}))
        vid = dict(lot=0.02, max_stack=10, step_s=0.5, basket_tp=4.0, basket_sl=10.0, disaster_sl=4.0, max_hold_s=120)
        print("video-style     :", replay_stack(t, b, k, vid))
        for tpv, slv in ((2, 10), (4, 10), (8, 10), (4, 20)):
            print(f"  basket tp {tpv} / stop {slv}:", replay_stack(t, b, k, {**vid, "basket_tp": tpv, "basket_sl": slv}))
    print("\nPast data, not financial advice.")
