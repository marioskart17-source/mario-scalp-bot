"""XAUUSD tick scalper. DEMO ONLY. Not financial advice.

Modes
  replay : run the rules on a recorded tick CSV (time_msc,bid,ask). No MT5, no orders.
  demo   : live on an MT5 DEMO account (refuses any other account type). Places real DEMO orders.

Examples (Windows, from the mario-scalp-bot-main folder)
  python -m scalp_lab.tick_bot --mode replay --ticks data/ticks_XAUUSD.csv
  python -m scalp_lab.tick_bot --mode demo --lot 0.01

Safety: demo-account check, own magic number, hard SL+TP on every order, spread filter, one position at a time,
max trades/day, daily loss cap, STOP.txt kill switch, lot capped at 0.05. There is NO live-account mode.
"""
from __future__ import annotations
from .mt5util import order_send as _ord
import argparse, csv, os, time
from collections import deque
from dataclasses import dataclass

MAGIC = 770077
MAX_LOT = 0.05


@dataclass
class Params:
    symbol: str = "XAUUSD"
    lot: float = 0.01
    signal: str = "follow"        # follow / fade the last move
    look_s: float = 1.0           # seconds of history used for the signal
    trigger: float = 0.20         # min mid move (price units) inside look_s to fire
    max_spread: float = 0.20      # skip when spread is wider
    tp: float = 0.40
    sl: float = 0.60
    hold_s: float = 10.0          # time exit
    cooldown_s: float = 5.0
    max_trades_day: int = 100
    max_daily_loss: float = 20.0  # money; stop for the day when reached
    deviation: int = 20
    contract_size: float = 100.0


def decide(hist, p: Params) -> int:
    """hist: deque of (t_seconds, bid, ask), newest last. Returns +1 buy, -1 sell, 0 nothing."""
    if len(hist) < 2:
        return 0
    t, bid, ask = hist[-1]
    if ask - bid > p.max_spread:
        return 0
    old = next((h for h in hist if h[0] >= t - p.look_s), hist[0])
    move = (bid + ask) / 2 - (old[1] + old[2]) / 2
    if abs(move) < p.trigger:
        return 0
    side = 1 if move > 0 else -1
    return side if p.signal == "follow" else -side


def check_exit(side: int, entry: float, entry_t: float, t: float, bid: float, ask: float, p: Params):
    """Return (reason, exit_price) or None. Stop is checked before target (pessimistic)."""
    px = bid if side == 1 else ask                         # longs exit at bid, shorts at ask
    pnl = (px - entry) if side == 1 else (entry - px)
    if pnl <= -p.sl:
        return "sl", px
    if pnl >= p.tp:
        return "tp", px
    if t - entry_t >= p.hold_s:
        return "time", px
    return None


def day_allowed(trades_today: int, pnl_today: float, p: Params) -> bool:
    return trades_today < p.max_trades_day and pnl_today > -p.max_daily_loss


def replay(path: str, p: Params, delay: float = 0.3) -> dict:
    import pandas as pd
    d = pd.read_csv(path)
    T = d["time_msc"].to_numpy() / 1000.0; B = d["bid"].to_numpy(); A = d["ask"].to_numpy()
    hist: deque = deque(); pos = None; cool = 0.0; day = None; tr_today = 0; pnl_day = 0.0
    out = []; pending = None
    for i in range(len(T)):
        t, bid, ask = T[i], B[i], A[i]
        dkey = int(t // 86400)
        if dkey != day:
            day, tr_today, pnl_day = dkey, 0, 0.0
        hist.append((t, bid, ask))
        while hist and hist[0][0] < t - p.look_s - 1:
            hist.popleft()
        if pending and t >= pending[0]:                    # order delay: fill at the first tick after it
            side = pending[1]; pos = (side, ask if side == 1 else bid, t); pending = None
        if pos:
            r = check_exit(pos[0], pos[1], pos[2], t, bid, ask, p)
            if r:
                pnl = ((r[1] - pos[1]) if pos[0] == 1 else (pos[1] - r[1])) * p.contract_size * p.lot
                out.append(pnl); pnl_day += pnl; tr_today += 1; pos = None; cool = t + p.cooldown_s
        elif not pending and t >= cool and day_allowed(tr_today, pnl_day, p):
            s = decide(hist, p)
            if s:
                pending = (t + delay, s)
    import numpy as np
    a = np.array(out)
    if not len(a):
        return dict(trades=0)
    return dict(trades=len(a), win_pct=round(float((a > 0).mean()) * 100, 1), avg_money=round(float(a.mean()), 4),
                total_money=round(float(a.sum()), 2), worst=round(float(a.min()), 2))


# ---------------------------------------------------------------- live demo
def live(p: Params) -> None:
    import MetaTrader5 as mt5
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    ai = mt5.account_info()
    if ai is None or ai.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        mt5.shutdown(); raise SystemExit("Not a DEMO account. Refusing to run.")
    if p.lot > MAX_LOT:
        raise SystemExit(f"Lot above the safety cap {MAX_LOT}.")
    info = mt5.symbol_info(p.symbol)
    if info is None or not mt5.symbol_select(p.symbol, True):
        raise SystemExit(f"Symbol {p.symbol} not available.")
    fm = info.filling_mode
    fill = mt5.ORDER_FILLING_IOC if fm & 2 else mt5.ORDER_FILLING_FOK if fm & 1 else mt5.ORDER_FILLING_RETURN
    min_d = (info.trade_stops_level + 2) * info.point
    os.makedirs("results", exist_ok=True)
    logf = open("results/tick_bot_trades.csv", "a", newline=""); w = csv.writer(logf)
    if logf.tell() == 0:
        w.writerow(["utc", "side", "requested", "filled", "slippage", "latency_ms", "spread", "reason", "pnl_money"])
    print(f"DEMO account {ai.login}, balance {ai.balance}. Press Ctrl+C or create STOP.txt to stop.")
    hist: deque = deque(); cool = 0.0; day = None; trades = 0; pnl_day = 0.0; cur = None; last = None

    def close_ours(reason: str) -> None:
        nonlocal cur, pnl_day, trades, cool
        for pos in mt5.positions_get(symbol=p.symbol) or []:
            if pos.magic != MAGIC:
                continue
            tk = mt5.symbol_info_tick(p.symbol)
            typ = mt5.ORDER_TYPE_SELL if pos.type == 0 else mt5.ORDER_TYPE_BUY
            _ord(mt5, dict(action=mt5.TRADE_ACTION_DEAL, symbol=p.symbol, volume=pos.volume, type=typ,
                                position=pos.ticket, price=tk.bid if pos.type == 0 else tk.ask, deviation=p.deviation,
                                magic=MAGIC, comment="scalp_lab close", type_filling=fill))
        cur = cur and dict(cur, reason=reason)

    try:
        while True:
            if os.path.exists("STOP.txt"):
                print("STOP.txt found: closing our positions and exiting."); close_ours("kill"); break
            tk = mt5.symbol_info_tick(p.symbol)
            if tk is None or (tk.time_msc, tk.bid, tk.ask) == last:
                time.sleep(0.02); continue
            last = (tk.time_msc, tk.bid, tk.ask); t = tk.time_msc / 1000.0
            dkey = int(time.time() // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0
            hist.append((t, tk.bid, tk.ask))
            while hist and hist[0][0] < t - p.look_s - 1:
                hist.popleft()
            ours = [x for x in (mt5.positions_get(symbol=p.symbol) or []) if x.magic == MAGIC]
            if cur and not ours:                                   # our position closed (tp/sl/time)
                deals = mt5.history_deals_get(position=cur["ticket"]) or []
                pnl = sum(x.profit + x.commission + x.swap for x in deals)
                pnl_day += pnl; trades += 1; cool = time.time() + p.cooldown_s
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), cur["side"], cur["req"], cur["fill"],
                            cur["slip"], cur["lat"], cur["spr"], cur.get("reason", "broker tp/sl"), round(pnl, 2)])
                logf.flush(); cur = None
            if ours and cur and time.time() - cur["t0"] >= p.hold_s:
                close_ours("time")
            if not ours and not cur and time.time() >= cool and day_allowed(trades, pnl_day, p):
                s = decide(hist, p)
                if s:
                    t_dec = time.time(); price = tk.ask if s == 1 else tk.bid
                    sl_d, tp_d = max(p.sl, min_d), max(p.tp, min_d)
                    r = _ord(mt5, dict(action=mt5.TRADE_ACTION_DEAL, symbol=p.symbol, volume=p.lot,
                        type=mt5.ORDER_TYPE_BUY if s == 1 else mt5.ORDER_TYPE_SELL, price=price,
                        sl=round(price - s * sl_d, info.digits), tp=round(price + s * tp_d, info.digits),
                        deviation=p.deviation, magic=MAGIC, comment="scalp_lab", type_filling=fill))
                    if r is not None and r.retcode == mt5.TRADE_RETCODE_DONE:
                        cur = dict(ticket=r.order, side="buy" if s == 1 else "sell", req=price, fill=r.price,
                                   slip=round((r.price - price) * s, 5), lat=round((time.time() - t_dec) * 1000),
                                   spr=round(tk.ask - tk.bid, 3), t0=time.time())
                        # positions are keyed by position ticket; for netting/hedging deals order==position on open
                    else:
                        print("order rejected:", None if r is None else (r.retcode, r.comment)); cool = time.time() + 5
            if pnl_day <= -p.max_daily_loss:
                print("Daily loss cap reached. Standing down for today."); close_ours("loss cap"); time.sleep(60)
    except KeyboardInterrupt:
        close_ours("ctrl-c")
    logf.close(); mt5.shutdown(); print("Stopped.")


def main() -> None:
    ap = argparse.ArgumentParser(description="XAUUSD tick scalper (demo only)")
    ap.add_argument("--mode", choices=["replay", "demo"], required=True)
    ap.add_argument("--ticks"); ap.add_argument("--delay", type=float, default=0.3)
    ap.add_argument("--symbol", default="XAUUSD"); ap.add_argument("--lot", type=float, default=0.01)
    ap.add_argument("--signal", choices=["follow", "fade"], default="follow")
    for k in ("look_s", "trigger", "max_spread", "tp", "sl", "hold_s", "cooldown_s", "max_daily_loss"):
        ap.add_argument("--" + k.replace("_", "-"), type=float, default=getattr(Params, k))
    a = ap.parse_args()
    p = Params(symbol=a.symbol, lot=a.lot, signal=a.signal, look_s=a.look_s, trigger=a.trigger,
               max_spread=a.max_spread, tp=a.tp, sl=a.sl, hold_s=a.hold_s, cooldown_s=a.cooldown_s,
               max_daily_loss=a.max_daily_loss)
    if a.mode == "replay":
        if not a.ticks:
            raise SystemExit("--ticks is required in replay mode")
        print(replay(a.ticks, p, a.delay)); print("Past data, not financial advice.")
    else:
        live(p)


if __name__ == "__main__":
    main()
