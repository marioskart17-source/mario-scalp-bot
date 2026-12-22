"""Tiny simulated MetaTrader5 module for testing the runner without MT5."""
import numpy as np
from types import SimpleNamespace as NS


class FakeMT5:
    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15 = 1, 5, 15
    TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1 = 60, 240, 1440
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_REAL = 0, 2
    ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN = 1, 2, 3
    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_RETCODE_DONE = 1, 0, 1, 10009

    def __init__(self, demo=True, seed=1, bar_every=3, vol=0.03):
        self.rng = np.random.default_rng(seed); self.vol = vol; self.demo = demo; self.px = 2000.0; self.calls = 0
        self.bar_every = bar_every; self.bars = self._history(); self.positions = []
        self.deals = {}; self.balance = 1000.0; self.ticket = 1000

    def _history(self, n=130):
        bars = []; px = 1990.0
        for i in range(n):
            c = px + float(self.rng.normal(0.08, 1.4)); bars.append([i, px, c]); px = c
        self.px = px
        return bars

    def initialize(self): return True
    def last_error(self): return (0, "ok")
    def shutdown(self): pass
    def account_info(self):
        fl = sum((self.px - p['entry']) * (1 if p['type'] == 0 else -1) * p['vol'] * 100 for p in self.positions)
        return NS(trade_mode=0 if self.demo else 2, login=116433976, balance=self.balance, equity=self.balance + fl, server='MetaQuotes-Demo', name='Test User', currency='USD', leverage=500, margin=0.0, margin_free=self.balance, profit=fl)
    def symbol_info(self, s): return NS(filling_mode=3, trade_stops_level=10, point=0.01, digits=2)
    def symbol_select(self, s, v): return True

    def _step(self):
        self.px += float(self.rng.normal(0, self.vol)); self.n = getattr(self, "n", 0) + 1
        bid, ask = self.px - 0.075, self.px + 0.075
        for p in list(self.positions):                          # broker-side stop / target
            ex = bid if p["type"] == 0 else ask; d = 1 if p["type"] == 0 else -1
            if (ex - p["entry"]) * d <= -abs(p["entry"] - p["sl"]) or (p["tp"] and (ex - p["entry"]) * d >= abs(p["tp"] - p["entry"])):
                self._close(p, ex)
        return bid, ask

    def symbol_info_tick(self, s):
        import time; time.sleep(0.002)
        bid, ask = self._step()
        frac = (self.calls % self.bar_every) / self.bar_every
        return NS(bid=bid, ask=ask, time_msc=self.n, time=int(self.bars[-1][0] * 60 + 1_700_000_000 + frac * 60))

    def copy_rates_from_pos(self, s, tf, a, n):
        self.calls += 1; self._step()
        if self.calls % self.bar_every == 0:
            self.bars[-1][2] = self.px; self.bars.append([self.bars[-1][0] + 1, self.px, self.px])
        else:
            self.bars[-1][2] = self.px
        rows = [(b[0] * 60 + 1_700_000_000, b[1], max(b[1], b[2]) + 0.1, min(b[1], b[2]) - 0.1, b[2]) for b in self.bars[-max(n, 3):]]
        return np.array(rows, dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])

    def positions_get(self, symbol=None):
        return [NS(magic=p["magic"], ticket=p["ticket"], volume=p["vol"], type=p["type"], price_open=p["entry"], symbol="XAUUSD", price_current=self.px, profit=(self.px - p["entry"]) * (1 if p["type"] == 0 else -1) * p["vol"] * 100, time=0)
                for p in self.positions]

    def _close(self, p, ex):
        d = 1 if p["type"] == 0 else -1
        profit = (ex - p["entry"]) * d * p["vol"] * 100; self.balance += profit
        self.deals[p["ticket"]] = [NS(profit=profit, commission=0.0, swap=0.0)]; self.positions.remove(p)

    def order_send(self, *unnamed, request=None):
        if unnamed or request is None:
            raise TypeError("Unnamed arguments not allowed")  # like the newer MetaTrader5 package
        req = request
        bid, ask = self.px - 0.075, self.px + 0.075
        if "position" in req:
            for p in list(self.positions):
                if p["ticket"] == req["position"]:
                    self._close(p, bid if p["type"] == 0 else ask)
            return NS(retcode=10009, price=req["price"], comment="")
        self.ticket += 1
        self.positions.append(dict(ticket=self.ticket, type=req["type"], entry=req["price"], sl=req["sl"], tp=req["tp"],
                                   vol=req["volume"], magic=req["magic"]))
        return NS(retcode=10009, price=req["price"], comment="", order=self.ticket)

    def history_deals_get(self, position=None): return self.deals.get(position, [])
