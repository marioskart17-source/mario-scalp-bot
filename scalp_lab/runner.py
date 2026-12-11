"""Background runner for the candle bot, controlled by the dashboard. DEMO ONLY. Not financial advice."""
from __future__ import annotations
import csv, os, threading, time
from collections import deque
from .candle_bot import signal_from_bar, should_close, day_ok

MAGIC = 770078
MAX_LOT = 0.05
LOG_HEADER = ["utc", "side", "entry", "spread", "close_reason", "pnl_money"]
DEFAULTS = dict(symbol="XAUUSD", tf="M5", lot=0.01, sl=3.0, tp=2.0, max_hold=3, max_spread=0.40,
                max_trades_day=50, max_daily_loss=20.0, min_body=0.0)


def clean_settings(d: dict | None) -> dict:
    """Validate user settings with hard caps. Raises ValueError on anything unsafe."""
    s = dict(DEFAULTS); s.update({k: v for k, v in (d or {}).items() if k in DEFAULTS})
    s["symbol"] = str(s["symbol"]).strip().upper()
    if not s["symbol"].startswith("XAU"):
        raise ValueError("This bot is gold only (symbol must start with XAU).")
    if s["tf"] not in ("M1", "M5", "M15"):
        raise ValueError("Timeframe must be M1, M5 or M15.")
    for k, lo, hi in (("lot", 0.01, MAX_LOT), ("sl", 0.5, 20), ("tp", 0.5, 20), ("max_spread", 0.05, 2.0),
                      ("max_daily_loss", 1, 100), ("min_body", 0, 5)):
        s[k] = float(s[k])
        if not lo <= s[k] <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}.")
    for k, lo, hi in (("max_hold", 1, 50), ("max_trades_day", 1, 200)):
        s[k] = int(s[k])
        if not lo <= s[k] <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}.")
    return s


def compute_stats(trades: list[dict]) -> dict:
    p = [float(t["pnl_money"]) for t in trades]
    if not p:
        return dict(trades=0, net=0.0, wins=0, losses=0, win_pct=0.0, avg_win=0.0, avg_loss=0.0, profit_factor=None,
                    best=0.0, worst=0.0, max_drawdown=0.0, curve=[])
    w = [x for x in p if x > 0]; l = [x for x in p if x < 0]
    cum, peak, dd, curve = 0.0, 0.0, 0.0, []
    for x in p:
        cum += x; peak = max(peak, cum); dd = max(dd, peak - cum); curve.append(round(cum, 2))
    return dict(trades=len(p), net=round(sum(p), 2), wins=len(w), losses=len(l), win_pct=round(100 * len(w) / len(p), 1),
                avg_win=round(sum(w) / len(w), 2) if w else 0.0, avg_loss=round(sum(l) / len(l), 2) if l else 0.0,
                profit_factor=round(sum(w) / -sum(l), 2) if l else None, best=round(max(p), 2),
                worst=round(min(p), 2), max_drawdown=round(dd, 2), curve=curve[-300:])


class BotRunner:
    def __init__(self, mt5=None, log_path: str = "results/candle_bot_trades.csv", poll_s: float = 0.5):
        self._mt5 = mt5; self.log_path = log_path; self.poll_s = poll_s
        self.thread: threading.Thread | None = None; self.stop_evt = threading.Event(); self.lock = threading.Lock()
        self.events: deque = deque(maxlen=80); self.settings = dict(DEFAULTS)
        self.state = dict(running=False, error=None, account=None, balance=None, equity=None, open=None,
                          today_pnl=0.0, today_trades=0, halted=None, started_at=None)

    # ---- helpers
    def mt5(self):
        if self._mt5 is None:
            import MetaTrader5 as m
            self._mt5 = m
        return self._mt5

    def event(self, msg: str) -> None:
        self.events.appendleft(f"{time.strftime('%H:%M:%S', time.gmtime())} UTC  {msg}")

    def trades(self) -> list[dict]:
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, newline="") as f:
            return list(csv.DictReader(f))

    def snapshot(self) -> dict:
        tr = self.trades(); today = time.strftime("%Y-%m-%d", time.gmtime())
        return dict(state=dict(self.state), settings=self.settings, stats=compute_stats(tr),
                    today=compute_stats([t for t in tr if t["utc"].startswith(today)]) | {"curve": []},
                    recent=tr[-40:][::-1], events=list(self.events))

    # ---- control
    def start(self, settings: dict | None) -> None:
        with self.lock:
            if self.state["running"]:
                raise ValueError("Already running.")
            s = clean_settings(settings)
            self.settings = s; self.stop_evt.clear(); self.state.update(running=True, error=None, halted=None,
                                                                         started_at=time.strftime("%H:%M:%S", time.gmtime()))
            self.thread = threading.Thread(target=self._run, args=(s,), daemon=True); self.thread.start()

    def stop(self) -> None:
        self.stop_evt.set()
        t = self.thread
        if t:
            t.join(timeout=15)

    # ---- the loop
    def _run(self, s: dict) -> None:
        try:
            self._loop(s)
        except Exception as e:                                         # show errors on the page instead of dying silently
            self.state["error"] = f"{type(e).__name__}: {e}"; self.event(f"ERROR {e}")
        finally:
            self.state.update(running=False, open=None); self.event("Bot stopped.")

    def _loop(self, s: dict) -> None:
        m = self.mt5()
        if not m.initialize():
            raise RuntimeError(f"MT5 initialize failed: {m.last_error()}")
        ai = m.account_info()
        if ai is None or ai.trade_mode != m.ACCOUNT_TRADE_MODE_DEMO:
            raise RuntimeError("Not a DEMO account. Refusing to run.")
        info = m.symbol_info(s["symbol"])
        if info is None or not m.symbol_select(s["symbol"], True):
            raise RuntimeError(f"Symbol {s['symbol']} not available in MT5 Market Watch.")
        tf = dict(M1=m.TIMEFRAME_M1, M5=m.TIMEFRAME_M5, M15=m.TIMEFRAME_M15)[s["tf"]]
        fm = info.filling_mode
        fill = m.ORDER_FILLING_IOC if fm & 2 else m.ORDER_FILLING_FOK if fm & 1 else m.ORDER_FILLING_RETURN
        min_d = (info.trade_stops_level + 2) * info.point
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        new_file = not os.path.exists(self.log_path) or os.path.getsize(self.log_path) == 0
        self.state["account"] = ai.login; self.event(f"Started on DEMO account {ai.login}, {s['tf']} candles, lot {s['lot']}.")
        if new_file:
            with open(self.log_path, "w", newline="") as f:
                csv.writer(f).writerow(LOG_HEADER)
        last_bar = None; cur = None; held = 0; day = None; trades = 0; pnl_day = 0.0

        def ours():
            return [x for x in (m.positions_get(symbol=s["symbol"]) or []) if x.magic == MAGIC]

        def close_ours(reason: str):
            for pos in ours():
                tk = m.symbol_info_tick(s["symbol"])
                m.order_send(dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
                    type=m.ORDER_TYPE_SELL if pos.type == 0 else m.ORDER_TYPE_BUY, position=pos.ticket,
                    price=tk.bid if pos.type == 0 else tk.ask, deviation=20, magic=MAGIC,
                    comment="candle_bot close", type_filling=fill))
            if cur:
                cur["reason"] = reason

        def reap():
            nonlocal cur, pnl_day, trades
            if cur and not ours():
                deals = m.history_deals_get(position=cur["ticket"]) or []
                pnl = sum(x.profit + x.commission + x.swap for x in deals)
                pnl_day += pnl; trades += 1
                with open(self.log_path, "a", newline="") as f:
                    csv.writer(f).writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), cur["side"], cur["entry"],
                                            cur["spr"], cur.get("reason", "broker sl/tp"), round(pnl, 2)])
                self.event(f"Closed {cur['side']} ({cur.get('reason', 'stop/target')}): {pnl:+.2f}")
                cur = None

        while not self.stop_evt.is_set():
            dkey = int(time.time() // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0; self.state["halted"] = None
            reap()
            ai = m.account_info()
            self.state.update(balance=getattr(ai, "balance", None), equity=getattr(ai, "equity", None),
                              today_pnl=round(pnl_day, 2), today_trades=trades,
                              open=None if not cur else dict(side=cur["side"], entry=cur["entry"], held=held))
            rates = m.copy_rates_from_pos(s["symbol"], tf, 0, 3)
            if rates is not None and len(rates) >= 3:
                bar = rates[-2]
                if last_bar is None:
                    last_bar = bar["time"]
                elif bar["time"] != last_bar:                          # a candle just closed
                    last_bar = bar["time"]; o, c = float(bar["open"]), float(bar["close"])
                    if cur:
                        held += 1
                        why = should_close(cur["s"], o, c, held, s["max_hold"])
                        if why:
                            close_ours(why)
                    if not ours() and not cur and not self.state["halted"]:
                        if not day_ok(trades, pnl_day, s["max_trades_day"], s["max_daily_loss"]):
                            self.state["halted"] = "Daily limit reached (trades or loss). Waiting for tomorrow."; self.event(self.state["halted"])
                        else:
                            sig = signal_from_bar(o, c, s["min_body"]); tk = m.symbol_info_tick(s["symbol"])
                            if sig and tk and tk.ask - tk.bid <= s["max_spread"]:
                                px = tk.ask if sig == 1 else tk.bid
                                r = m.order_send(dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                    type=m.ORDER_TYPE_BUY if sig == 1 else m.ORDER_TYPE_SELL, price=px,
                                    sl=round(px - sig * max(s["sl"], min_d), info.digits),
                                    tp=round(px + sig * max(s["tp"], min_d), info.digits),
                                    deviation=20, magic=MAGIC, comment="candle_bot", type_filling=fill))
                                if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                    time.sleep(min(0.3, self.poll_s)); mine = ours()
                                    if mine:
                                        cur = dict(ticket=mine[0].ticket, s=sig, side="buy" if sig == 1 else "sell",
                                                   entry=r.price, spr=round(tk.ask - tk.bid, 3)); held = 0
                                        self.event(f"Opened {cur['side']} at {r.price}")
                                else:
                                    self.event("Order rejected: " + str(None if r is None else (r.retcode, r.comment)))
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
            self.stop_evt.wait(self.poll_s)
        close_ours("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()
