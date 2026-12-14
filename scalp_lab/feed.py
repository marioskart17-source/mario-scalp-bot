"""Read-only market/account data for the dashboard (candles, account, open positions). No trading here."""
from __future__ import annotations
import json, os, threading, time

SYMS = {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY"}
TFS = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4",
       "D1": "TIMEFRAME_D1"}


class LockedMT5:
    """Wraps the MetaTrader5 module so every call is serialised (the bot thread and the dashboard share one terminal)."""
    def __init__(self, m, lock=None):
        self._m = m; self._lock = lock or threading.RLock()

    def __getattr__(self, name):
        a = getattr(self._m, name)
        if not callable(a):
            return a
        def call(*x, **k):
            with self._lock:
                return a(*x, **k)
        return call


class Feed:
    def __init__(self, runner, meta_path: str = "results/dash_meta.json"):
        self.runner = runner; self.meta_path = meta_path; self._ok = False; self._cache: dict = {}

    def _m(self):
        m = self.runner.mt5()
        if not self._ok:
            if not m.initialize():
                raise RuntimeError(f"MT5 not connected: {m.last_error()}")
            self._ok = True
        return m

    def _cached(self, key, ttl, fn):
        now = time.time(); hit = self._cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        try:
            val = fn()
        except Exception as e:                                   # never crash the page: report the reason instead
            self._ok = False; val = dict(connected=False, error=f"{type(e).__name__}: {e}")
        self._cache[key] = (now, val); return val

    def _start_balance(self, bal: float) -> float:
        try:
            return float(json.load(open(self.meta_path))["start_balance"])
        except Exception:
            os.makedirs(os.path.dirname(self.meta_path) or ".", exist_ok=True)
            json.dump(dict(start_balance=bal, saved=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())), open(self.meta_path, "w"))
            return bal

    def account(self) -> dict:
        def go():
            m = self._m(); a = m.account_info()
            if a is None:
                raise RuntimeError("no account info (is MT5 logged in?)")
            return dict(connected=True, login=a.login, server=getattr(a, "server", ""), name=getattr(a, "name", ""),
                        currency=getattr(a, "currency", "USD"), leverage=getattr(a, "leverage", 0),
                        demo=a.trade_mode == m.ACCOUNT_TRADE_MODE_DEMO, balance=a.balance, equity=a.equity,
                        margin=getattr(a, "margin", 0.0), free_margin=getattr(a, "margin_free", 0.0),
                        profit=getattr(a, "profit", 0.0), start_balance=self._start_balance(a.balance))
        return self._cached("account", 1.0, go)

    def candles(self, symbol: str, tf: str, n: int = 120) -> dict:
        if symbol not in SYMS or tf not in TFS:
            return dict(connected=False, error="unsupported symbol or timeframe")
        n = max(20, min(int(n), 500))
        def go():
            m = self._m(); m.symbol_select(symbol, True)
            r = m.copy_rates_from_pos(symbol, getattr(m, TFS[tf]), 0, n)
            if r is None or len(r) == 0:
                raise RuntimeError(f"no candles for {symbol} (add it to Market Watch in MT5)")
            tk = m.symbol_info_tick(symbol)
            return dict(connected=True, symbol=symbol, tf=tf,
                        candles=[[int(x["time"]), float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"])] for x in r],
                        bid=getattr(tk, "bid", None), ask=getattr(tk, "ask", None))
        return self._cached(f"c:{symbol}:{tf}:{n}", 1.0, go)

    def positions(self) -> dict:
        def go():
            m = self._m(); out = []
            for p in (m.positions_get() or []):
                out.append(dict(symbol=p.symbol, side="buy" if p.type == 0 else "sell", volume=p.volume,
                                open=p.price_open, current=getattr(p, "price_current", p.price_open),
                                profit=getattr(p, "profit", 0.0), bot=p.magic in (770078, 770077), time=getattr(p, "time", 0)))
            return dict(connected=True, positions=out)
        return self._cached("positions", 1.0, go)
