from collections import deque
import numpy as np, pandas as pd
from scalp_lab.tick_bot import Params, decide, check_exit, day_allowed, replay


def test_decide_follow_and_fade_and_spread_filter():
    p = Params(trigger=0.2, max_spread=0.2)
    h = deque([(0.0, 2000.00, 2000.10), (0.8, 2000.30, 2000.40)])
    assert decide(h, p) == 1
    assert decide(h, Params(signal="fade", trigger=0.2)) == -1
    wide = deque([(0.0, 2000.0, 2000.1), (0.8, 2000.3, 2000.8)])
    assert decide(wide, p) == 0
    flat = deque([(0.0, 2000.0, 2000.1), (0.8, 2000.01, 2000.11)])
    assert decide(flat, p) == 0


def test_exit_rules_stop_first_and_sides():
    p = Params(tp=0.4, sl=0.6, hold_s=10)
    assert check_exit(1, 2000.0, 0, 1, 2000.5, 2000.6, p)[0] == "tp"       # long exits at bid
    assert check_exit(1, 2000.0, 0, 1, 1999.3, 1999.4, p)[0] == "sl"
    assert check_exit(-1, 2000.0, 0, 1, 1999.5, 1999.6, p)[0] == "tp"      # short exits at ask
    assert check_exit(-1, 2000.0, 0, 1, 2000.5, 2000.7, p)[0] == "sl"
    assert check_exit(1, 2000.0, 0, 11, 2000.0, 2000.1, p)[0] == "time"
    assert check_exit(1, 2000.0, 0, 1, 2000.0, 2000.1, p) is None


def test_day_limits():
    p = Params(max_trades_day=3, max_daily_loss=10)
    assert day_allowed(2, -5, p) and not day_allowed(3, 0, p) and not day_allowed(0, -10, p)


def test_replay_random_walk_loses(tmp_path):
    rng = np.random.default_rng(3); n = 60000
    t = np.cumsum(rng.integers(100, 300, n)).astype(float); mid = 2000 + np.cumsum(rng.normal(0, 0.05, n))
    f = tmp_path / "t.csv"
    pd.DataFrame(dict(time_msc=t, bid=mid - .075, ask=mid + .075)).to_csv(f, index=False)
    r = replay(str(f), Params(max_daily_loss=1e9, max_trades_day=10**9))
    assert r["trades"] > 50 and r["avg_money"] < 0
