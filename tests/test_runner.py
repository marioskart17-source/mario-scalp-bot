import time, pytest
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
    r = BotRunner(mt5=FakeMT5(), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({"tf": "M5"}); t0 = time.time()
    while time.time() - t0 < 6 and len(r.trades()) < 5:
        time.sleep(0.05)
    r.stop()
    assert not r.state["running"] and r.state["error"] is None
    assert len(r.trades()) >= 5
    assert r.snapshot()["stats"]["trades"] >= 5


def test_refuses_real_account(tmp_path):
    r = BotRunner(mt5=FakeMT5(demo=False), log_path=str(tmp_path / "t.csv"), poll_s=0.002)
    r.start({}); time.sleep(0.5)
    assert "DEMO" in (r.state["error"] or "") and not r.state["running"]
