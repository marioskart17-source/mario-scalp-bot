"""Tiny simulated MetaTrader5 module for testing the runner without MT5."""
import numpy as np
from types import SimpleNamespace as NS


class FakeMT5:
    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15 = 1, 5, 15
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_REAL = 0, 2
    ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN = 1, 2, 3
    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_RETCODE_DONE = 1, 0, 1, 10009

    def __init__(self, demo=True, seed=1, bar_every=3):
        self.rng = np.random.default_rng(seed); self.demo = demo; self.px = 2000.0; self.calls = 0
        self.bar_every = bar_every; self.bars = [(i, 2000.0, 2000.0) for i in range(5)]; self.pos = None
        self.deals = {}; self.balance = 1000.0; self.ticket = 1000

    def initialize(self): return True
    def last_error(self): return (0, "ok")
    def shutdown(self): pass
    def account_info(self): return NS(trade_mode=0 if self.demo else 2, login=116433976, balance=self.balance, equity=self.balance)
    def symbol_info(self, s): return NS(filling_mode=3, trade_stops_level=10, point=0.01, digits=2)
    def symbol_select(self, s, v): return True

    def symbol_info_tick(self, s):
        self.px += float(self.rng.normal(0, 0.4))
        t = NS(bid=self.px - 0.075, ask=self.px + 0.075, time_msc=0)
        p = self.pos
        if p:                                                  # broker-side stop / target
            ex = t.bid if p["type"] == 0 else t.ask; d = 1 if p["type"] == 0 else -1
            if (ex - p["entry"]) * d <= -abs(p["entry"] - p["sl"]) or (ex - p["entry"]) * d >= abs(p["tp"] - p["entry"]):
                self._close(ex)
        return t

    def copy_rates_from_pos(self, s, tf, a, n):
        self.calls += 1
        if self.calls % self.bar_every == 0:
            i, o, c = self.bars[-1]; self.bars.append((i + 1, c, c + float(self.rng.normal(0, 1.0))))
        arr = np.array(self.bars[-3:], dtype=[("time", "i8"), ("open", "f8"), ("close", "f8")])
        return arr

    def positions_get(self, symbol=None):
        p = self.pos
        return [NS(magic=p["magic"], ticket=p["ticket"], volume=p["vol"], type=p["type"])] if p else []

    def _close(self, ex):
        p = self.pos; d = 1 if p["type"] == 0 else -1
        profit = (ex - p["entry"]) * d * p["vol"] * 100; self.balance += profit
        self.deals[p["ticket"]] = [NS(profit=profit, commission=0.0, swap=0.0)]; self.pos = None

    def order_send(self, req):
        tk = NS(bid=self.px - 0.075, ask=self.px + 0.075)
        if "position" in req:
            if self.pos:
                self._close(tk.bid if self.pos["type"] == 0 else tk.ask)
            return NS(retcode=10009, price=req["price"], comment="")
        self.ticket += 1
        self.pos = dict(ticket=self.ticket, type=req["type"], entry=req["price"], sl=req["sl"], tp=req["tp"],
                        vol=req["volume"], magic=req["magic"])
        return NS(retcode=10009, price=req["price"], comment="", order=self.ticket)

    def history_deals_get(self, position=None): return self.deals.get(position, [])
