"""SHADOW LAB: run many filtered versions of the tick stacker on LIVE gold ticks without sending a single order,
then rank them. A version is only called PASS when it wins on enough trades, on most days and in both halves of the data.
Read-only: it never calls order_send and refuses non-demo accounts.
CLI on a recorded file:  python -m scalp_lab.shadow --ticks data/ticks_XAUUSD.csv      Past/paper data, not financial advice."""
from __future__ import annotations
import argparse, csv, json, os, threading, time
import numpy as np
import pandas as pd
from .stack_replay import replay_stack, load

LONDON_NY = list(range(7, 17))
VIDEO = dict(lot=0.02, max_stack=10, step_s=0.5, basket_tp=4.0, basket_sl=10.0, disaster_sl=4.0, max_hold_s=120)
VARIANTS: dict[str, dict] = {
    "A  baseline (no filter)": {},
    "B  volatility filter $0.6 / 10s": dict(min_vol=0.6),
    "C  volatility filter $1.0 / 10s": dict(min_vol=1.0),
    "D  London+NY hours + vol $0.6": dict(min_vol=0.6, hours=LONDON_NY),
    "E  single position + vol $0.6": dict(min_vol=0.6, max_stack=1),
    "F  wide stop $2.5, big candle $0.8": dict(sl=2.5, min_body=0.8),
    "G  slow: wide stop, hold 5 min, vol $1.0": dict(sl=2.5, max_hold_s=300, min_vol=1.0),
    "H  near the high/low + vol $0.6": dict(near=0.3, min_vol=0.6),
    "I  no flip in same minute + vol $0.6": dict(no_flip=True, min_vol=0.6),
    "J  video-style basket (for comparison)": VIDEO,
}


def evaluate(t, bid, ask, params: dict) -> dict:
    r = replay_stack(t, bid, ask, params, detail=True)
    n = r.get("trades", 0)
    if not n:
        return dict(trades=0, net=0.0, per_trade=0.0, win_pct=0.0, pos_days=0, days=0, half1=0.0, half2=0.0, verdict="no trades")
    ser = np.array([(a, c) for a, _, c in r["series"]]); pnl = ser[:, 1]
    day = (ser[:, 0] // 86400).astype(int); days = pd.Series(pnl).groupby(day).sum()
    h = n // 2; h1, h2 = float(pnl[:h].sum()), float(pnl[h:].sum())
    pos_days = int((days > 0).sum()); nd = int(len(days)); net = float(pnl.sum())
    if n < 100 or nd < 3:
        v = "need more data"
    elif net > 0 and h1 > 0 and h2 > 0 and pos_days / nd >= 0.6:
        v = "PASS (keep watching)"
    else:
        v = "FAIL"
    return dict(trades=int(n), net=round(net, 2), per_trade=round(net / n, 3), win_pct=r["win_pct"], pos_days=pos_days, days=nd,
                half1=round(h1, 2), half2=round(h2, 2), verdict=v)


def board(t, bid, ask) -> list[dict]:
    rows = []
    for name, p in VARIANTS.items():
        rows.append(dict(name=name, **evaluate(t, bid, ask, p)))
    return sorted(rows, key=lambda r: r["net"], reverse=True)


class ShadowLab:
    """Records live ticks (read-only) and refreshes the leaderboard every `every_s` seconds."""
    def __init__(self, get_mt5, symbol="XAUUSD", tick_path="data/shadow_ticks.csv", board_path="results/shadow_board.json",
                 every_s=600, max_ticks=400_000, poll_s=0.25):
        self.get_mt5 = get_mt5; self.symbol = symbol; self.tick_path = tick_path; self.board_path = board_path
        self.every_s = every_s; self.max_ticks = max_ticks; self.poll_s = poll_s
        self.stop_evt = threading.Event(); self.thread: threading.Thread | None = None
        self.t: list = []; self.b: list = []; self.a: list = []; self.running = False; self.error: str | None = None
        self.calc = False; self.result = self._load_board()

    def _load_board(self) -> dict:
        try:
            return json.load(open(self.board_path))
        except Exception:
            return dict(rows=[], updated=None)

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_evt.clear(); self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True); self.thread.start()

    def stop(self) -> None:
        self.stop_evt.set()

    def status(self) -> dict:
        return dict(running=bool(self.thread and self.thread.is_alive() and not self.stop_evt.is_set()), error=self.error,
                    ticks=len(self.t), hours=round((self.t[-1] - self.t[0]) / 3600, 2) if len(self.t) > 1 else 0.0,
                    calculating=self.calc, board=self.result)

    def _refresh(self) -> None:
        if len(self.t) < 2000:
            return
        self.calc = True
        try:
            t, b, a = np.array(self.t), np.array(self.b), np.array(self.a)
            rows = board(t, b, a)
            self.result = dict(rows=rows, updated=time.time(), ticks=len(t), hours=round((t[-1] - t[0]) / 3600, 2))
            os.makedirs(os.path.dirname(self.board_path) or ".", exist_ok=True)
            json.dump(self.result, open(self.board_path, "w"))
        finally:
            self.calc = False

    def _run(self) -> None:
        try:
            m = self.get_mt5()
            if not m.initialize():
                raise RuntimeError(f"MT5 initialize failed: {m.last_error()}")
            ai = m.account_info()
            if ai is None or ai.trade_mode != m.ACCOUNT_TRADE_MODE_DEMO:
                raise RuntimeError("Not a DEMO account. Shadow lab refuses to run.")
            m.symbol_select(self.symbol, True)
            if os.path.exists(self.tick_path) and not self.t:
                d = pd.read_csv(self.tick_path).tail(self.max_ticks)
                self.t, self.b, self.a = list(d["time_msc"] / 1000.0), list(d["bid"]), list(d["ask"])
            os.makedirs(os.path.dirname(self.tick_path) or ".", exist_ok=True)
            new = not os.path.exists(self.tick_path) or os.path.getsize(self.tick_path) == 0
            f = open(self.tick_path, "a", newline=""); w = csv.writer(f)
            if new:
                w.writerow(["time_msc", "bid", "ask"])
            last = None; last_calc = time.time() - self.every_s + 20; last_flush = time.time()
            while not self.stop_evt.is_set():
                tk = m.symbol_info_tick(self.symbol)
                if tk is not None and (tk.bid, tk.ask) != last and tk.bid > 0 and tk.ask >= tk.bid:
                    last = (tk.bid, tk.ask); ts = getattr(tk, "time_msc", 0) / 1000.0 or time.time()
                    self.t.append(ts); self.b.append(tk.bid); self.a.append(tk.ask); w.writerow([int(ts * 1000), tk.bid, tk.ask])
                    if len(self.t) > self.max_ticks:
                        del self.t[:50_000], self.b[:50_000], self.a[:50_000]
                now = time.time()
                if now - last_flush > 30:
                    f.flush(); last_flush = now
                if now - last_calc >= self.every_s and not self.calc:
                    last_calc = now; threading.Thread(target=self._refresh, daemon=True).start()
                self.stop_evt.wait(self.poll_s)
            f.close()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--ticks", required=True); a = ap.parse_args()
    t, bd, ak = load(a.ticks)
    print(f"{len(t):,} ticks, {(t[-1] - t[0]) / 3600:.1f} hours\n")
    print(f"{'variant':44s} {'trades':>6s} {'net$':>8s} {'$/trade':>8s} {'win%':>5s} {'days+':>6s} {'half1':>7s} {'half2':>7s}  verdict")
    for r in board(t, bd, ak):
        print(f"{r['name']:44s} {r['trades']:6d} {r['net']:8.2f} {r['per_trade']:8.3f} {r['win_pct']:5.1f} {r['pos_days']:>3d}/{r['days']:<2d} {r['half1']:7.2f} {r['half2']:7.2f}  {r['verdict']}")
    print("\nA variant needs 100+ trades, a profit on most days and in both halves. Paper results only, not financial advice.")
