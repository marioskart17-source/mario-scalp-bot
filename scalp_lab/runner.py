"""Background runner for the candle bot, controlled by the dashboard. DEMO ONLY. Not financial advice."""
from __future__ import annotations
from .mt5util import order_send as _ord
import csv, os, threading, time
from collections import deque
from .feed import LockedMT5
from .candle_bot import signal_from_bar, should_close, day_ok

MAGIC = 770078
MAX_LOT = 0.05
LOG_HEADER = ["utc", "side", "entry", "spread", "close_reason", "pnl_money"]
DEFAULTS = dict(mode="stack", symbol="XAUUSD", tf="M1", lot=0.01, sl=0.8, tp=2.4, max_hold=3, max_spread=0.40,
                max_trades_day=300, max_daily_loss=20.0, min_body=0.30,
                rr=3, max_stack=5, step_s=2.0, reverse=0.30, lock_r=1.0, max_hold_s=90, cooldown_s=10, stop_mult=1.0, max_stop=30.0, trade_end_h=12, exit_h=17, min_range=3.0, trigger=2.0, wait_frac=0.33, until_frac=0.7, close_before_s=4,
                basket_tp=0.0, basket_sl=0.0, disaster_sl=0.0, equity_stop_pct=15.0)


def clean_settings(d: dict | None) -> dict:
    """Validate user settings with hard caps. Raises ValueError on anything unsafe."""
    s = dict(DEFAULTS); s.update({k: v for k, v in (d or {}).items() if k in DEFAULTS})
    if s["mode"] not in ("stack", "candle", "barhold", "session", "combo"):
        raise ValueError("Mode must be stack, candle, barhold, session or combo.")
    s["symbol"] = str(s["symbol"]).strip().upper()
    if not s["symbol"].startswith("XAU"):
        raise ValueError("This bot is gold only (symbol must start with XAU).")
    if s["tf"] not in ("M1", "M5", "M15"):
        raise ValueError("Timeframe must be M1, M5 or M15.")
    for k, lo, hi in (("lot", 0.01, MAX_LOT), ("sl", 0.5, 20), ("tp", 0.5, 20), ("max_spread", 0.05, 2.0),
                      ("max_daily_loss", 1, 100), ("min_body", 0, 5),
                      ("rr", 1, 5), ("step_s", 0.2, 60), ("reverse", 0.05, 5), ("lock_r", 0.2, 5), ("cooldown_s", 0, 300),
                      ("trigger", 0.3, 30), ("stop_mult", 0.3, 3), ("max_stop", 3, 100), ("min_range", 0, 50), ("wait_frac", 0.05, 0.8), ("until_frac", 0.1, 0.9), ("close_before_s", 1, 30),
                      ("basket_tp", 0, 50), ("basket_sl", 0, 50), ("disaster_sl", 0, 20), ("equity_stop_pct", 0, 50)):
        s[k] = float(s[k])
        if not lo <= s[k] <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}.")
    for k, lo, hi in (("trade_end_h", 8, 16), ("exit_h", 13, 22), ("max_hold", 1, 50), ("max_trades_day", 1, 500), ("max_stack", 1, 10), ("max_hold_s", 5, 600)):
        s[k] = int(s[k])
        if not lo <= s[k] <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}.")
    if s["until_frac"] <= s["wait_frac"]:
        raise ValueError("until_frac must be larger than wait_frac.")
    if s["lot"] * s["max_stack"] > 0.20 + 1e-9:
        raise ValueError("lot x stack size must be 0.20 or less in total.")
    if (s["basket_tp"] > 0 or s["basket_sl"] > 0) and s["basket_sl"] <= 0:
        raise ValueError("Basket mode needs a basket stop (basket_sl) so a bad basket cannot run away.")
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


LAST_REQ: dict = {}


def _send(m, req: dict):
    """order_send(request=...) that tries every filling mode when MT5 answers 10013/10030 (Invalid request / unsupported filling)."""
    LAST_REQ.clear(); LAST_REQ.update(req)
    order = [req.get("type_filling")] + [f for f in (m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK, m.ORDER_FILLING_RETURN) if f != req.get("type_filling")]
    r = None
    for f in order:
        q = dict(req); q["type_filling"] = f
        r = _ord(m, q)
        if r is not None and r.retcode not in (10013, 10030):
            LAST_REQ.update(q)
            return r
    try:
        try:
            chk = m.order_check(request=dict(req))
        except TypeError:
            chk = m.order_check(**dict(req))
        LAST_REQ["check"] = f"{getattr(chk, 'retcode', None)} {getattr(chk, 'comment', '')}"
    except Exception as e:
        LAST_REQ["check"] = f"order_check failed: {e}"
    return r


def session_signal(bars: list, day_start_utc: float, asia_end_h: int = 7, trade_end_h: int = 12, min_range: float = 3.0):
    """bars: closed M15 bars as (utc_time, open, high, low, close) for any days. Returns (side, asia_high, asia_low) for TODAY or (0, hi, lo).
    Today's Asian range = bars 00:00-07:00 UTC. Signal = first closed bar between 07:00 and trade_end_h UTC whose close is outside the range."""
    asia = [b for b in bars if day_start_utc <= b[0] < day_start_utc + asia_end_h * 3600]
    if len(asia) < 20:
        return 0, None, None
    hi = max(b[2] for b in asia); lo = min(b[3] for b in asia)
    if hi - lo < min_range:
        return 0, hi, lo
    for b in bars:
        if day_start_utc + asia_end_h * 3600 <= b[0] < day_start_utc + trade_end_h * 3600:
            if b[4] > hi: return 1, hi, lo
            if b[4] < lo: return -1, hi, lo
    return 0, hi, lo


class BotRunner:
    def __init__(self, mt5=None, log_path: str = "results/candle_bot_trades.csv", poll_s: float = 0.5):
        self._mt5 = mt5; self.log_path = log_path; self.poll_s = poll_s; self.clock = time.time
        self.thread: threading.Thread | None = None; self.stop_evt = threading.Event(); self.lock = threading.Lock()
        self.events: deque = deque(maxlen=80); self.signals: deque = deque(maxlen=60); self.settings = dict(DEFAULTS)
        self.state = dict(running=False, error=None, account=None, balance=None, equity=None, open=None,
                          today_pnl=0.0, today_trades=0, halted=None, started_at=None)

    # ---- helpers
    def mt5(self):
        if self._mt5 is None:
            import MetaTrader5 as m
            self._mt5 = m
        if not isinstance(self._mt5, LockedMT5):
            self._mt5 = LockedMT5(self._mt5)
        return self._mt5

    def reject(self, m, r) -> None:
        """Explain a failed order and stop after 5 failures in a row instead of spamming."""
        if r is None:
            why = f"MT5 gave no answer ({m.last_error()}). Check that the green Algo Trading button is ON in MT5, the terminal is open and logged in, and the gold symbol is in Market Watch."
        else:
            why = f"{r.retcode} {r.comment}"
            q = LAST_REQ
            if q:
                why += f" | sent: {q.get('type')} vol {q.get('volume')} price {q.get('price')} sl {q.get('sl')} tp {q.get('tp')} | MT5 check: {q.get('check')}"
            if r.retcode == 10027:
                why += " (Algo Trading is switched off in MT5: click the Algo Trading button so it turns green)"
        self.rejects = getattr(self, "rejects", 0) + 1
        self.event("Order rejected: " + why, "alert")
        if self.rejects >= 5:
            self.state["halted"] = "Stopped after 5 rejected orders in a row. " + why
            self.stop_evt.set()

    def event(self, msg: str, kind: str | None = None) -> None:
        if kind is None:
            kind = ("trade" if msg.startswith("Opened") else "result" if msg.startswith("Closed") else
                    "alert" if msg.startswith(("ERROR", "Order rejected", "Daily", "Equity", "STOP.txt")) else "system")
        self.events.appendleft(dict(t=time.time(), kind=kind, msg=msg))

    def trades(self) -> list[dict]:
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, newline="") as f:
            return list(csv.DictReader(f))

    def snapshot(self) -> dict:
        tr = self.trades(); today = time.strftime("%Y-%m-%d", time.gmtime())
        return dict(state=dict(self.state), settings=self.settings, stats=compute_stats(tr),
                    today=compute_stats([t for t in tr if t["utc"].startswith(today)]) | {"curve": []},
                    recent=tr[-40:][::-1], events=list(self.events),
                    signals=list(self.signals)[:30], server_time=time.time())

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
            {"stack": self._loop_stack, "barhold": self._loop_barhold, "session": self._loop_session, "combo": self._loop_combo}.get(s["mode"], self._loop)(s)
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
                _ord(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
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
                                r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                    type=m.ORDER_TYPE_BUY if sig == 1 else m.ORDER_TYPE_SELL, price=px,
                                    sl=round(px - sig * max(s["sl"], min_d), info.digits),
                                    tp=round(px + sig * max(s["tp"], min_d), info.digits),
                                    deviation=20, magic=MAGIC, comment="candle_bot", type_filling=fill))
                                if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                    time.sleep(min(0.3, self.poll_s)); mine = ours()
                                    if mine:
                                        cur = dict(ticket=mine[0].ticket, s=sig, side="buy" if sig == 1 else "sell",
                                                   entry=r.price, spr=round(tk.ask - tk.bid, 3)); held = 0
                                        self.rejects = 0; self.event(f"Opened {cur['side']} at {r.price}")
                                        self.signals.appendleft(dict(t=time.time(), side=cur["side"], symbol=s["symbol"], price=r.price))
                                else:
                                    self.reject(m, r)
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
            self.stop_evt.wait(self.poll_s)
        close_ours("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()


    def _loop_barhold(self, s: dict) -> None:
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
        self.state["account"] = ai.login; self.event(f"Started on DEMO account {ai.login}, {s['tf']} candles, lot {s['lot']}: enter after a ${s['trigger']} move, hold to the candle close.")
        if new_file:
            with open(self.log_path, "w", newline="") as f:
                csv.writer(f).writerow(LOG_HEADER)
        bar_t = None; entered_bar = None; cur = None; held = 0; day = None; trades = 0; pnl_day = 0.0

        def ours():
            return [x for x in (m.positions_get(symbol=s["symbol"]) or []) if x.magic == MAGIC]

        def close_ours(reason: str):
            for pos in ours():
                tk = m.symbol_info_tick(s["symbol"])
                _ord(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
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

        secs = dict(M1=60, M5=300, M15=900)[s["tf"]]
        while not self.stop_evt.is_set():
            dkey = int(time.time() // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0; self.state["halted"] = None
            reap()
            ai = m.account_info()
            self.state.update(balance=getattr(ai, "balance", None), equity=getattr(ai, "equity", None),
                              today_pnl=round(pnl_day, 2), today_trades=trades,
                              open=None if not cur else dict(side=cur["side"], entry=cur["entry"], held=0))
            rates = m.copy_rates_from_pos(s["symbol"], tf, 0, 1); tk = m.symbol_info_tick(s["symbol"])
            if rates is not None and len(rates) and tk:
                b0 = rates[-1]; bt = int(b0["time"]); elapsed = tk.time - bt; o_ = float(b0["open"])
                if bar_t is not None and bt != bar_t and cur:
                    close_ours("candle closed")                        # safety: the candle we traded has ended
                bar_t = bt
                if cur and elapsed >= secs - s["close_before_s"]:
                    close_ours("candle close")                         # leave just before the candle ends, in its final colour
                if not ours() and not cur and not self.state["halted"] and entered_bar != bt:
                    if not day_ok(trades, pnl_day, s["max_trades_day"], s["max_daily_loss"]):
                        self.state["halted"] = "Daily limit reached (trades or loss). Waiting for tomorrow."; self.event(self.state["halted"])
                    elif s["wait_frac"] * secs <= elapsed <= s["until_frac"] * secs and tk.ask - tk.bid <= s["max_spread"]:
                        move = (tk.bid + tk.ask) / 2 - o_
                        sig = 1 if move >= s["trigger"] else -1 if move <= -s["trigger"] else 0
                        if sig:
                            entered_bar = bt; px = tk.ask if sig == 1 else tk.bid
                            r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                type=m.ORDER_TYPE_BUY if sig == 1 else m.ORDER_TYPE_SELL, price=px,
                                sl=round(px - sig * max(s["sl"], min_d), info.digits), tp=0.0,
                                deviation=20, magic=MAGIC, comment="bar_hold", type_filling=fill))
                            if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                time.sleep(min(0.3, self.poll_s)); mine = ours()
                                if mine:
                                    cur = dict(ticket=mine[0].ticket, s=sig, side="buy" if sig == 1 else "sell",
                                               entry=r.price, spr=round(tk.ask - tk.bid, 3)); held = 0
                                    self.rejects = 0; self.event(f"Opened {cur['side']} at {r.price} ({move:+.2f} into the candle)")
                                    self.signals.appendleft(dict(t=time.time(), side=cur["side"], symbol=s["symbol"], price=r.price))
                            else:
                                self.reject(m, r)
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
            self.stop_evt.wait(self.poll_s)
        close_ours("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()


    def _loop_session(self, s: dict) -> None:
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
        self.state["account"] = ai.login; self.event(f"Started on DEMO account {ai.login}, {s['tf']} candles, lot {s['lot']}: London breakout of the Asian range (00:00-07:00 UTC), exit {s['exit_h']}:00 UTC.")
        if new_file:
            with open(self.log_path, "w", newline="") as f:
                csv.writer(f).writerow(LOG_HEADER)
        traded_day = None; cur = None; held = 0; day = None; trades = 0; pnl_day = 0.0

        def ours():
            return [x for x in (m.positions_get(symbol=s["symbol"]) or []) if x.magic == MAGIC]

        def close_ours(reason: str):
            for pos in ours():
                tk = m.symbol_info_tick(s["symbol"])
                _ord(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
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

        tf = m.TIMEFRAME_M15
        while not self.stop_evt.is_set():
            now = self.clock(); dkey = int(now // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0; self.state["halted"] = None
            reap()
            ai = m.account_info()
            self.state.update(balance=getattr(ai, "balance", None), equity=getattr(ai, "equity", None),
                              today_pnl=round(pnl_day, 2), today_trades=trades,
                              open=None if not cur else dict(side=cur["side"], entry=cur["entry"], held=0))
            tk = m.symbol_info_tick(s["symbol"])
            hour = (now % 86400) / 3600
            if cur and hour >= s["exit_h"]:
                close_ours("session end")
            if tk and not cur and not ours() and traded_day != dkey and not self.state["halted"] and hour < s["trade_end_h"] + 0.25:
                rates = m.copy_rates_from_pos(s["symbol"], tf, 0, 200)
                if rates is not None and len(rates) > 30:
                    off = round((tk.time - now) / 900) * 900                    # broker clock minus UTC
                    bars = [(float(r["time"]) - off, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rates[:-1]]
                    side, hi, lo = session_signal(bars, dkey * 86400, 7, s["trade_end_h"], s["min_range"])
                    if side and not day_ok(trades, pnl_day, s["max_trades_day"], s["max_daily_loss"]):
                        self.state["halted"] = "Daily limit reached. Waiting for tomorrow."; self.event(self.state["halted"])
                    elif side:
                        px = tk.ask if side == 1 else tk.bid; sd = max((hi - lo) * s["stop_mult"], min_d)
                        traded_day = dkey
                        if sd > s["max_stop"]:
                            self.event(f"Skipped today: Asian range ${hi - lo:.1f} makes the stop ${sd:.1f}, above your ${s['max_stop']:.0f} limit.", "system")
                        elif tk.ask - tk.bid > s["max_spread"]:
                            self.event("Skipped today: spread too wide.", "system")
                        else:
                            r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                type=m.ORDER_TYPE_BUY if side == 1 else m.ORDER_TYPE_SELL, price=px,
                                sl=round(px - side * sd, info.digits), tp=0.0,
                                deviation=20, magic=MAGIC, comment="session", type_filling=fill))
                            if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                time.sleep(min(0.3, self.poll_s)); mine = ours()
                                if mine:
                                    cur = dict(ticket=mine[0].ticket, s=side, side="buy" if side == 1 else "sell", entry=r.price, spr=round(tk.ask - tk.bid, 3))
                                    self.rejects = 0; self.event(f"Opened {cur['side']} at {r.price}: broke the Asian range {lo:.2f}-{hi:.2f}, stop ${sd:.1f}")
                                    self.signals.appendleft(dict(t=time.time(), side=cur["side"], symbol=s["symbol"], price=r.price))
                            else:
                                traded_day = None; self.reject(m, r)
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
            self.stop_evt.wait(self.poll_s)
        close_ours("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()


    # ---- Asia candle-hold (00-07 UTC, hourly candles) then London breakout (07-12 UTC), one switch. Also logs the real spread.
    def _loop_combo(self, s: dict) -> None:
        m = self.mt5()
        if not m.initialize():
            raise RuntimeError(f"MT5 initialize failed: {m.last_error()}")
        ai = m.account_info()
        if ai is None or ai.trade_mode != m.ACCOUNT_TRADE_MODE_DEMO:
            raise RuntimeError("Not a DEMO account. Refusing to run.")
        info = m.symbol_info(s["symbol"])
        if info is None or not m.symbol_select(s["symbol"], True):
            raise RuntimeError(f"Symbol {s['symbol']} not available in MT5 Market Watch.")
        fm = info.filling_mode
        fill = m.ORDER_FILLING_IOC if fm & 2 else m.ORDER_FILLING_FOK if fm & 1 else m.ORDER_FILLING_RETURN
        min_d = (info.trade_stops_level + 2) * info.point
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        spread_path = os.path.join(os.path.dirname(self.log_path) or ".", "spread_log.csv")
        if not os.path.exists(spread_path):
            with open(spread_path, "w", newline="") as f:
                csv.writer(f).writerow(["utc", "hour", "bid", "ask", "spread"])
        new_file = not os.path.exists(self.log_path) or os.path.getsize(self.log_path) == 0
        self.state["account"] = ai.login
        self.event(f"Started on DEMO account {ai.login}, lot {s['lot']}: Asia candle-hold 00-07 UTC (hourly candles, enter after a ${s['trigger']} move, stop ${s['sl']}), then London breakout 07-{s['trade_end_h']} UTC.")
        if new_file:
            with open(self.log_path, "w", newline="") as f:
                csv.writer(f).writerow(LOG_HEADER)
        traded_day = None; entered_bar = None; cur = None; day = None; trades = 0; pnl_day = 0.0; last_spr = 0.0

        def ours():
            return [x for x in (m.positions_get(symbol=s["symbol"]) or []) if x.magic == MAGIC]

        def close_ours(reason: str):
            for pos in ours():
                tk_ = m.symbol_info_tick(s["symbol"])
                _ord(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
                    type=m.ORDER_TYPE_SELL if pos.type == 0 else m.ORDER_TYPE_BUY, position=pos.ticket,
                    price=tk_.bid if pos.type == 0 else tk_.ask, deviation=20, magic=MAGIC,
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
                self.event(f"Closed {cur['side']} ({cur.get('phase', '')}, {cur.get('reason', 'stop/target')}): {pnl:+.2f}")
                cur = None

        def opened(r, side, tk_, phase, bt=None):
            nonlocal cur
            time.sleep(min(0.3, self.poll_s)); mine = ours()
            if mine:
                cur = dict(ticket=mine[0].ticket, s=side, side="buy" if side == 1 else "sell", entry=r.price,
                           spr=round(tk_.ask - tk_.bid, 3), phase=phase, bt=bt)
                self.rejects = 0
                self.signals.appendleft(dict(t=time.time(), side=cur["side"], symbol=s["symbol"], price=r.price))

        while not self.stop_evt.is_set():
            now = self.clock(); dkey = int(now // 86400); hour = (now % 86400) / 3600
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0; self.state["halted"] = None
            reap()
            ai = m.account_info()
            self.state.update(balance=getattr(ai, "balance", None), equity=getattr(ai, "equity", None),
                              today_pnl=round(pnl_day, 2), today_trades=trades,
                              open=None if not cur else dict(side=cur["side"], entry=cur["entry"], held=0))
            tk = m.symbol_info_tick(s["symbol"])
            if tk and now - last_spr >= 60:                              # real spread by hour, for the cost check
                last_spr = now
                try:
                    with open(spread_path, "a", newline="") as f:
                        csv.writer(f).writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now)), round(hour, 2), tk.bid, tk.ask, round(tk.ask - tk.bid, 3)])
                except OSError:
                    pass
            if cur and tk:
                if cur["phase"] == "london":
                    if hour >= s["exit_h"]:
                        close_ours("session end")
                else:
                    rr_ = m.copy_rates_from_pos(s["symbol"], m.TIMEFRAME_H1, 0, 1)
                    if rr_ is not None and len(rr_):
                        bt_ = int(rr_[-1]["time"])
                        if bt_ != cur["bt"]:
                            close_ours("candle closed")                  # the hour we traded has ended
                        elif tk.time - bt_ >= 3600 - s["close_before_s"]:
                            close_ours("candle close")                   # leave just before the hour ends
            if tk and not cur and not ours() and not self.state["halted"]:
                if hour < 7:                                             # ---- Asia: candle-hold on hourly candles
                    rr_ = m.copy_rates_from_pos(s["symbol"], m.TIMEFRAME_H1, 0, 1)
                    if rr_ is not None and len(rr_):
                        bt_ = int(rr_[-1]["time"]); elapsed = tk.time - bt_; o_ = float(rr_[-1]["open"])
                        if entered_bar != bt_ and s["wait_frac"] * 3600 <= elapsed <= s["until_frac"] * 3600 and tk.ask - tk.bid <= s["max_spread"]:
                            if not day_ok(trades, pnl_day, s["max_trades_day"], s["max_daily_loss"]):
                                self.state["halted"] = "Daily limit reached (trades or loss). Waiting for tomorrow."; self.event(self.state["halted"])
                            else:
                                move = (tk.bid + tk.ask) / 2 - o_
                                sig = 1 if move >= s["trigger"] else -1 if move <= -s["trigger"] else 0
                                if sig:
                                    entered_bar = bt_; px = tk.ask if sig == 1 else tk.bid
                                    r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                        type=m.ORDER_TYPE_BUY if sig == 1 else m.ORDER_TYPE_SELL, price=px,
                                        sl=round(px - sig * max(s["sl"], min_d), info.digits), tp=0.0,
                                        deviation=20, magic=MAGIC, comment="asia_hold", type_filling=fill))
                                    if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                        opened(r, sig, tk, "asia", bt_)
                                        if cur:
                                            self.event(f"Asia: opened {cur['side']} at {r.price} ({move:+.2f} into the hour)")
                                    else:
                                        self.reject(m, r)
                elif traded_day != dkey and hour < s["trade_end_h"] + 0.25:   # ---- London breakout, one trade a day
                    rates = m.copy_rates_from_pos(s["symbol"], m.TIMEFRAME_M15, 0, 200)
                    if rates is not None and len(rates) > 30:
                        off = round((tk.time - now) / 900) * 900
                        bars = [(float(r_["time"]) - off, float(r_["open"]), float(r_["high"]), float(r_["low"]), float(r_["close"])) for r_ in rates[:-1]]
                        side, hi, lo = session_signal(bars, dkey * 86400, 7, s["trade_end_h"], s["min_range"])
                        if side and not day_ok(trades, pnl_day, s["max_trades_day"], s["max_daily_loss"]):
                            self.state["halted"] = "Daily limit reached. Waiting for tomorrow."; self.event(self.state["halted"])
                        elif side:
                            px = tk.ask if side == 1 else tk.bid; sd = max((hi - lo) * s["stop_mult"], min_d)
                            traded_day = dkey
                            if sd > s["max_stop"]:
                                self.event(f"Skipped London: Asian range ${hi - lo:.1f} makes the stop ${sd:.1f}, above your ${s['max_stop']:.0f} limit.", "system")
                            elif tk.ask - tk.bid > s["max_spread"]:
                                self.event("Skipped London: spread too wide.", "system")
                            else:
                                r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                    type=m.ORDER_TYPE_BUY if side == 1 else m.ORDER_TYPE_SELL, price=px,
                                    sl=round(px - side * sd, info.digits), tp=0.0,
                                    deviation=20, magic=MAGIC, comment="session", type_filling=fill))
                                if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                    opened(r, side, tk, "london")
                                    if cur:
                                        self.event(f"London: opened {cur['side']} at {r.price}: broke the Asian range {lo:.2f}-{hi:.2f}, stop ${sd:.1f}")
                                else:
                                    traded_day = None; self.reject(m, r)
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
            self.stop_evt.wait(self.poll_s)
        close_ours("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()


    # ---- tick stacker: stack up to N positions with the candle, close on a small reversal
    def _loop_stack(self, s: dict) -> None:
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
        basket = s["basket_tp"] > 0 or s["basket_sl"] > 0
        sl_d = max(s["disaster_sl"] if basket and s["disaster_sl"] > 0 else s["sl"], min_d)
        tp_d = 0.0 if basket else max(s["sl"] * s["rr"], min_d)
        start_eq = float(getattr(ai, "equity", 0) or getattr(ai, "balance", 0) or 0); eq_now = start_eq
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        if not os.path.exists(self.log_path) or os.path.getsize(self.log_path) == 0:
            with open(self.log_path, "w", newline="") as f:
                csv.writer(f).writerow(LOG_HEADER)
        self.state["account"] = ai.login
        if basket:
            self.event(f"Basket scalper started on DEMO {ai.login}: up to {s['max_stack']} x {s['lot']} lots, basket target "
                       f"${s['basket_tp']}, basket stop ${s['basket_sl']}, safety stop per position ${sl_d:.2f}, equity stop {s['equity_stop_pct']}%.")
        else:
            self.event(f"Stack scalper started on DEMO {ai.login}: up to {s['max_stack']} x {s['lot']} lots, stop ${sl_d:.2f}, "
                       f"target ${tp_d:.2f} (1:{s['rr']}), reversal lock ${s['reverse']}.")
        tracked: dict = {}; first_t = None; peak = 0.0; last_entry = 0.0; cool_until = 0.0
        day = None; trades = 0; pnl_day = 0.0; last_key = None; last_ui = 0.0

        def ours():
            return [x for x in (m.positions_get(symbol=s["symbol"]) or []) if x.magic == MAGIC]

        def close_all(reason: str):
            for pos in ours():
                tk = m.symbol_info_tick(s["symbol"])
                _ord(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=pos.volume,
                    type=m.ORDER_TYPE_SELL if pos.type == 0 else m.ORDER_TYPE_BUY, position=pos.ticket,
                    price=tk.bid if pos.type == 0 else tk.ask, deviation=20, magic=MAGIC,
                    comment="stack close", type_filling=fill))
                if pos.ticket in tracked:
                    tracked[pos.ticket]["reason"] = reason

        def reap():
            nonlocal pnl_day, trades
            present = {x.ticket for x in ours()}
            gone = [t for t in tracked if t not in present]
            if not gone:
                return
            rows = []
            for t in gone:
                c = tracked.pop(t)
                pnl = sum(x.profit + x.commission + x.swap for x in (m.history_deals_get(position=t) or []))
                pnl_day += pnl; trades += 1
                rows.append([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), c["side"], c["entry"], c["spr"],
                             c.get("reason", "stop/target"), round(pnl, 2)])
            with open(self.log_path, "a", newline="") as f:
                csv.writer(f).writerows(rows)
            tot = sum(r[5] for r in rows)
            self.event(f"Closed {len(rows)} {rows[0][1]} position(s) ({rows[0][4]}): {tot:+.2f}  | today {pnl_day:+.2f}")

        while not self.stop_evt.is_set():
            now = time.time(); dkey = int(now // 86400)
            if dkey != day:
                day, trades, pnl_day = dkey, 0, 0.0; self.state["halted"] = None
            reap()
            tk = m.symbol_info_tick(s["symbol"])
            if tk is None:
                self.stop_evt.wait(self.poll_s); continue
            key = (getattr(tk, "time_msc", 0), tk.bid, tk.ask)
            if key == last_key:
                self.stop_evt.wait(min(self.poll_s, 0.02)); continue
            last_key = key
            pos = ours(); side = (1 if pos[0].type == 0 else -1) if pos else 0
            floating = 0.0
            if pos:
                prof = [((tk.bid - p.price_open) if p.type == 0 else (p.price_open - tk.ask)) for p in pos]
                avg = sum(prof) / len(prof); floating = sum(pr * p.volume * 100 for pr, p in zip(prof, pos))
                if first_t is None:
                    first_t, peak = now, avg
                peak = max(peak, avg)
                if floating + pnl_day <= -s["max_daily_loss"]:
                    close_all("loss cap"); self.state["halted"] = "Daily loss cap reached. Waiting for tomorrow."
                    self.event(self.state["halted"]); cool_until = now + s["cooldown_s"]
                elif s["equity_stop_pct"] > 0 and eq_now <= start_eq * (1 - s["equity_stop_pct"] / 100):
                    close_all("equity stop"); self.state["halted"] = "Equity stop reached. Bot stopped trading until you restart it."
                    self.event(self.state["halted"]); cool_until = now + 10 ** 9
                elif basket and s["basket_tp"] > 0 and floating >= s["basket_tp"]:
                    close_all("basket target"); cool_until = now + s["cooldown_s"]
                elif basket and s["basket_sl"] > 0 and floating <= -s["basket_sl"]:
                    close_all("basket stop"); cool_until = now + s["cooldown_s"]
                elif not basket and avg >= s["sl"] * s["lock_r"] and peak - avg >= s["reverse"]:
                    close_all("reversal lock"); cool_until = now + s["cooldown_s"]
                elif now - first_t >= s["max_hold_s"]:
                    close_all("time"); cool_until = now + s["cooldown_s"]
            else:
                first_t, peak = None, 0.0
            if (not self.state["halted"] and now >= cool_until and now - last_entry >= s["step_s"]
                    and len(pos) < s["max_stack"] and tk.ask - tk.bid <= s["max_spread"]):
                if trades + len(pos) >= s["max_trades_day"] or pnl_day <= -s["max_daily_loss"]:
                    self.state["halted"] = "Daily limit reached (trades or loss). Waiting for tomorrow."; self.event(self.state["halted"])
                else:
                    rates = m.copy_rates_from_pos(s["symbol"], tf, 0, 1)
                    if rates is not None and len(rates):
                        body = (tk.bid + tk.ask) / 2 - float(rates[-1]["open"])
                        d = 1 if body >= s["min_body"] else -1 if body <= -s["min_body"] else 0
                        if d and side in (0, d):
                            px = tk.ask if d == 1 else tk.bid
                            r = _send(m, dict(action=m.TRADE_ACTION_DEAL, symbol=s["symbol"], volume=s["lot"],
                                type=m.ORDER_TYPE_BUY if d == 1 else m.ORDER_TYPE_SELL, price=px,
                                sl=round(px - d * sl_d, info.digits), tp=round(px + d * tp_d, info.digits) if tp_d else 0.0,
                                deviation=20, magic=MAGIC, comment="stack", type_filling=fill))
                            last_entry = now
                            if r is not None and r.retcode == m.TRADE_RETCODE_DONE:
                                for p in ours():
                                    if p.ticket not in tracked:
                                        tracked[p.ticket] = dict(side="buy" if d == 1 else "sell", entry=p.price_open,
                                                                 spr=round(tk.ask - tk.bid, 3))
                                self.rejects = 0; self.event(f"Opened {'buy' if d == 1 else 'sell'} #{len(pos) + 1} at {r.price}")
                                self.signals.appendleft(dict(t=time.time(), side="buy" if d == 1 else "sell", symbol=s["symbol"], price=r.price))
                            else:
                                self.reject(m, r)
            if now - last_ui >= 0.5:
                last_ui = now; a2 = m.account_info(); eq_now = float(getattr(a2, "equity", eq_now) or eq_now)
                self.state.update(balance=getattr(a2, "balance", None), equity=getattr(a2, "equity", None),
                                  today_pnl=round(pnl_day, 2), today_trades=trades,
                                  open=None if not pos else dict(side="buy" if side == 1 else "sell", entry=round(
                                      sum(p.price_open for p in pos) / len(pos), 2), held=len(pos)))
            if os.path.exists("STOP.txt"):
                self.event("STOP.txt found."); break
        close_all("stopped"); time.sleep(min(0.5, self.poll_s * 2)); reap()
