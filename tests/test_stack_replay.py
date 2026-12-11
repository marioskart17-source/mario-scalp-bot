import numpy as np
from scalp_lab.stack_replay import replay_stack


def synth(n=60000, vol=0.05, seed=2):
    rng = np.random.default_rng(seed)
    t = np.cumsum(rng.integers(100, 400, n)) / 1000.0; mid = 2000 + np.cumsum(rng.normal(0, vol, n))
    return t, mid - 0.075, mid + 0.075


def test_random_walk_loses_and_respects_stack_cap():
    t, b, a = synth()
    r = replay_stack(t, b, a, {})
    assert r["trades"] > 50 and r["net"] < 0
    r1 = replay_stack(t, b, a, {"max_stack": 1})
    assert r1["trades"] > 0 and r1["stacks"] >= r1["trades"] * 0.9   # one position per stack


def test_stop_is_charged_at_sl():
    t = np.array([0.0, 30.0, 30.5, 31.0, 31.5, 40.0]); mid = np.array([2000, 2000.4, 2000.5, 1999.0, 1999.0, 1999.0])
    r = replay_stack(t, mid - 0.075, mid + 0.075, {"max_stack": 1, "delay": 0.1, "min_body": 0.3, "step_s": 0.2})
    assert r["trades"] == 1 and r["avg_loss"] < 0
