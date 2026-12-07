import numpy as np, pandas as pd
from scalp_lab.tick_analyze import analyze


def test_random_walk_loses_the_spread():
    rng = np.random.default_rng(0); n = 20000
    t = np.cumsum(rng.integers(100, 400, n)).astype(float)       # ms
    mid = 2000 + np.cumsum(rng.normal(0, 0.02, n))
    d = pd.DataFrame(dict(time_msc=t, bid=mid - 0.125, ask=mid + 0.125))
    r = analyze(d, horizons=(2,), delay=0.2)
    rnd = r[r.rule == "random"].iloc[0]
    assert -0.30 < rnd.avg < -0.20          # about minus one spread (0.25), no edge in a random walk
