import os, time, pytest
from scalp_lab.runner import BotRunner, clean_settings, compute_stats
from tests.fake_mt5 import FakeMT5


def test_settings_caps():
    assert clean_settings({"lot": 0.02})["lot"] == 0.02
    for bad in ({"lot": 0.5}, {"symbol": "EURUSD"}, {"tf": "H1"}, {"sl": 0}, {"max_daily_loss": 5000}):
        with pytest.raises(ValueError):
            clean_settings(bad)


def test_stats():
    s = compute_stats([dict(pnl_money=2), dict(pnl_money=-1), dict(pnl_money=-3)])
    assert s["net"] == -2 and s["wins"] == 1 and s["losses"] == 2 and s["worst"] == -3 and s["max_drawdown"] == 4


def test_runner_trades_and_logs(tmp_path):
    r = BotRunner(mt5=FakeMT5(vol=0.4), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({"mode": "candle", "tf": "M5", "sl": 3, "tp": 2}); t0 = time.time()
    while time.time() - t0 < 15 and len(r.trades()) < 5:
        time.sleep(0.05)
    r.stop()
    assert not r.state["running"] and r.state["error"] is None
    assert len(r.trades()) >= 5
    assert r.snapshot()["stats"]["trades"] >= 5


def test_refuses_real_account(tmp_path):
    r = BotRunner(mt5=FakeMT5(demo=False), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({}); time.sleep(0.5)
    assert "DEMO" in (r.state["error"] or "") and not r.state["running"]


def test_stack_mode_stacks_and_logs(tmp_path):
    r = BotRunner(mt5=FakeMT5(seed=5, bar_every=40), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({"mode": "stack", "step_s": 0.2, "min_body": 0.2, "cooldown_s": 0.3, "max_hold_s": 5, "reverse": 0.2, "max_daily_loss": 100, "equity_stop_pct": 0})
    t0 = time.time(); mx = 0
    while time.time() - t0 < 30 and len(r.trades()) < 12:
        for e in list(r.events):
            if "Opened" in e["msg"] and "#" in e["msg"]:
                mx = max(mx, int(e["msg"].split("#")[1].split()[0]))
        time.sleep(0.05)
    r.stop()
    assert r.state["error"] is None and not r.state["running"]
    assert mx >= 2 and mx <= 5                      # it stacked, never above 5
    assert len(r.trades()) >= 12


def test_stack_settings_caps():
    assert clean_settings({})["rr"] == 3 and clean_settings({"rr": 5})["rr"] == 5
    for bad in ({"rr": 6}, {"max_stack": 11}, {"lot": 0.05, "max_stack": 5}, {"mode": "live"}):
        with pytest.raises(ValueError):
            clean_settings(bad)


def test_basket_mode_validation_and_run(tmp_path):
    for bad in ({"basket_tp": 3}, {"lot": 0.03, "max_stack": 10}):
        with pytest.raises(ValueError):
            clean_settings(bad)
    ok = clean_settings({"lot": 0.02, "max_stack": 10, "basket_tp": 3, "basket_sl": 8, "disaster_sl": 4})
    assert ok["max_stack"] == 10
    r = BotRunner(mt5=FakeMT5(seed=9, bar_every=40), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({"lot": 0.02, "max_stack": 10, "step_s": 0.2, "min_body": 0.2, "cooldown_s": 0.3, "max_hold_s": 6,
             "basket_tp": 2, "basket_sl": 5, "disaster_sl": 4, "max_daily_loss": 100, "equity_stop_pct": 0})
    t0 = time.time()
    while time.time() - t0 < 30 and len(r.trades()) < 25:
        time.sleep(0.05)
    r.stop()
    assert r.state["error"] is None and not r.state["running"]
    rows = r.trades()
    assert len(rows) >= 25
    assert any(x["close_reason"].startswith("basket") for x in rows)


def test_order_send_styles():
    from types import SimpleNamespace as NS
    from scalp_lab import mt5util
    class OnlyFields:
        def order_send(self, **k):
            return NS(retcode=10009 if k.get("symbol") == "XAUUSD" else 10013)
    class RequestKw:
        def order_send(self, *a, request=None):
            if a or request is None: raise TypeError("Unnamed arguments not allowed")
            return NS(retcode=10009)
    class Positional:
        def order_send(self, req): return NS(retcode=10009)
    for m in (OnlyFields(), RequestKw(), Positional()):
        mt5util._STYLE.clear()
        assert mt5util.order_send(m, dict(symbol="XAUUSD")).retcode == 10009


def test_barhold_enters_midcandle_and_exits_at_close(tmp_path):
    r = BotRunner(mt5=FakeMT5(seed=7, vol=0.5, bar_every=60), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({"mode": "barhold", "tf": "M1", "trigger": 0.3, "sl": 6, "max_daily_loss": 100, "equity_stop_pct": 0})
    t0 = time.time()
    while time.time() - t0 < 30 and len(r.trades()) < 4:
        time.sleep(0.05)
    r.stop()
    assert r.state["error"] is None and len(r.trades()) >= 4
    why = {t["close_reason"] for t in r.trades()}
    assert "candle close" in why or "candle closed" in why


def test_barhold_settings():
    s = clean_settings({"mode": "barhold", "tf": "M15", "trigger": 2, "sl": 6})
    assert s["mode"] == "barhold"
    with pytest.raises(ValueError):
        clean_settings({"mode": "barhold", "wait_frac": 0.6, "until_frac": 0.5})


def _bars(day0, asia_hi=2010.0, asia_lo=2000.0, breakout=1):
    b = []
    for i in range(28 * 2 + 8):                         # 00:00 -> ~09:00 UTC in 15 min steps
        t = day0 + i * 900
        if t < day0 + 7 * 3600:
            b.append((t, 2005, asia_hi if i % 7 == 0 else 2008, asia_lo if i % 5 == 0 else 2002, 2005))
        else:
            c = (asia_hi + 3) if breakout == 1 else (asia_lo - 3) if breakout == -1 else 2005
            b.append((t, 2005, max(c, 2006), min(c, 2004), c))
    return b


def test_session_signal():
    from scalp_lab.runner import session_signal
    d0 = 1_800_000_000 // 86400 * 86400
    assert session_signal(_bars(d0, breakout=1), d0)[0] == 1
    assert session_signal(_bars(d0, breakout=-1), d0)[0] == -1
    assert session_signal(_bars(d0, breakout=0), d0)[0] == 0
    assert session_signal(_bars(d0, asia_hi=2001.5, asia_lo=2001.0, breakout=1), d0, min_range=3.0)[0] == 0   # range too small
    assert session_signal(_bars(d0)[:10], d0)[0] == 0                                                       # not enough Asian bars


def test_session_mode_trades_once_and_exits(tmp_path):
    from tests.fake_mt5 import FakeMT5
    d0 = 1_800_000_000 // 86400 * 86400
    clock = {"t": d0 + 8 * 3600 + 60}
    class F(FakeMT5):
        def copy_rates_from_pos(self, s, tf, a, n):
            import numpy as np
            rows = _bars(d0, breakout=1) + [(d0 + 8 * 3600 + 900, 2013, 2014, 2012, 2013)]
            return np.array(rows, dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])
        def symbol_info_tick(self, s):
            t = super().symbol_info_tick(s); t.time = int(clock["t"]); return t
    r = BotRunner(mt5=F(seed=3, vol=0.05), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.clock = lambda: clock["t"]
    r.start({"mode": "session", "tf": "M15", "max_stop": 60, "max_daily_loss": 100, "equity_stop_pct": 0})
    t0 = time.time()
    while time.time() - t0 < 10 and not r.state.get("open"):
        time.sleep(0.02)
    assert r.state.get("open") and r.state["open"]["side"] == "buy"
    time.sleep(0.3); assert len([e for e in r.events if "Opened" in str(e)]) == 1      # only one trade per day
    clock["t"] = d0 + 17 * 3600 + 5                                                      # session end
    t0 = time.time()
    while time.time() - t0 < 10 and len(r.trades()) < 1:
        time.sleep(0.02)
    r.stop()
    assert r.state["error"] is None and r.trades()[0]["close_reason"] == "session end"


def test_session_settings():
    assert clean_settings({"mode": "session", "tf": "M15"})["max_stop"] == 30.0
    with pytest.raises(ValueError):
        clean_settings({"mode": "session", "max_stop": 500})


def _combo_fake(d0, clock, hour_open, price):
    import numpy as np
    from tests.fake_mt5 import FakeMT5
    class F(FakeMT5):
        def copy_rates_from_pos(self, s, tf, a, n):
            if tf == self.TIMEFRAME_H1:
                bt = d0 + hour_open * 3600
                return np.array([(bt, 2000.0, 2010.0, 1999.0, 2006.0)], dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])
            rows = _bars(d0, breakout=0) if clock["t"] < d0 + 7 * 3600 else _bars(d0, breakout=1) + [(d0 + 8 * 3600 + 900, 2013, 2014, 2012, 2013)]
            return np.array(rows, dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])
        def symbol_info_tick(self, s):
            t = super().symbol_info_tick(s); t.time = int(clock["t"]); self.px = price["p"]; t.bid, t.ask = price["p"] - 0.075, price["p"] + 0.075; return t
    return F(seed=3, vol=0.0)


def test_combo_asia_then_london(tmp_path):
    d0 = 1_800_000_000 // 86400 * 86400
    clock = {"t": d0 + 2 * 3600 + 25 * 60}                    # 02:25 UTC, 25 min into the 02:00 hour
    price = {"p": 2007.0}                                     # +7 from the hour's open (trigger 6)
    r = BotRunner(mt5=_combo_fake(d0, clock, 2, price), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.clock = lambda: clock["t"]
    r.start({"mode": "combo", "trigger": 6, "sl": 6, "max_stop": 60, "max_daily_loss": 100, "equity_stop_pct": 0})
    t0 = time.time()
    while time.time() - t0 < 10 and not r.state.get("open"):
        time.sleep(0.02)
    assert r.state.get("open") and r.state["open"]["side"] == "buy"
    time.sleep(0.2); assert len([e for e in r.events if "Asia: opened" in str(e)]) == 1    # one trade per hourly candle
    clock["t"] = d0 + 2 * 3600 + 3596                         # 4 seconds before the hour ends
    t0 = time.time()
    while time.time() - t0 < 10 and len(r.trades()) < 1:
        time.sleep(0.02)
    assert r.trades()[0]["close_reason"] == "candle close"
    clock["t"] = d0 + 8 * 3600 + 60; price["p"] = 2013.0      # London window: breakout above the Asian range
    t0 = time.time()
    while time.time() - t0 < 10 and not r.state.get("open"):
        time.sleep(0.02)
    assert r.state.get("open") and any("London: opened" in str(e) for e in r.events)
    clock["t"] = d0 + 17 * 3600 + 5
    t0 = time.time()
    while time.time() - t0 < 10 and len(r.trades()) < 2:
        time.sleep(0.02)
    r.stop()
    assert r.state["error"] is None and r.trades()[-1]["close_reason"] == "session end"
    assert os.path.exists(tmp_path / "spread_log.csv")


def test_combo_no_asia_trade_outside_hours_or_small_move(tmp_path):
    d0 = 1_800_000_000 // 86400 * 86400
    clock = {"t": d0 + 2 * 3600 + 25 * 60}; price = {"p": 2002.0}    # only +2, below the $6 trigger
    r = BotRunner(mt5=_combo_fake(d0, clock, 2, price), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.clock = lambda: clock["t"]
    r.start({"mode": "combo", "trigger": 6, "sl": 6, "equity_stop_pct": 0})
    time.sleep(0.5); r.stop()
    assert not r.events or not any("opened" in str(e) for e in r.events) and r.state["error"] is None
