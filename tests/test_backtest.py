import numpy as np, pandas as pd
from scalp_lab.backtest import simulate, Costs, _rollovers
from scalp_lab.strategy import candle_signals


def mk(rows):
    ts = pd.date_range("2024-01-01 08:00", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(dict(timestamp=ts, open=[r[0] for r in rows], high=[r[1] for r in rows],
                             low=[r[2] for r in rows], close=[r[3] for r in rows]))


def test_stop_first_when_both_hit():
    df = mk([(10, 10.5, 9.5, 10.4), (10.4, 12, 8, 10), (10, 10, 10, 10)])   # bar1 touches TP(+1) and SL(-1)
    sig = np.array([1, 0, 0], dtype=np.int8)
    t = simulate(df, sig, tp=1.0, sl=1.0, max_hold=2, costs=Costs(spread=0.0))
    assert t.iloc[0]["reason"] == "sl" and t.iloc[0]["pnl"] == -1.0


def test_buy_pays_spread():
    df = mk([(10, 10.5, 9.5, 10.4), (10.4, 11.2, 10.4, 10.9), (10, 10, 10, 10)])
    sig = np.array([1, 0, 0], dtype=np.int8)
    t = simulate(df, sig, tp=0.5, sl=5, max_hold=2, costs=Costs(spread=0.2))
    assert t.iloc[0]["entry"] == 10.4 + 0.2 and abs(t.iloc[0]["pnl"] - 0.5) < 1e-9


def test_sell_exit_pays_spread():
    df = mk([(10, 10.1, 9.5, 9.6), (9.6, 9.6, 8.9, 9.0), (9, 9, 9, 9)])
    sig = np.array([-1, 0, 0], dtype=np.int8)
    t = simulate(df, sig, tp=0.5, sl=5, max_hold=2, costs=Costs(spread=0.2))
    assert t.iloc[0]["reason"] == "tp" and abs(t.iloc[0]["pnl"] - 0.5) < 1e-9
    # target not reached when low+spread is above entry-tp
    df2 = mk([(10, 10.1, 9.5, 9.6), (9.6, 9.6, 9.2, 9.3), (9.3, 9.3, 9.3, 9.3)])
    t2 = simulate(df2, sig, tp=0.5, sl=5, max_hold=2, costs=Costs(spread=0.2))
    assert t2.iloc[0]["reason"] == "time"


def test_signal_uses_only_closed_candle():
    df = mk([(10, 11, 9, 10.5), (10.5, 12, 10, 10.0)])
    s = candle_signals(df)
    assert list(s) == [1, -1]


def test_rollovers_count():
    a = pd.Timestamp("2024-01-01 21:00", tz="UTC"); b = pd.Timestamp("2024-01-03 23:00", tz="UTC")
    assert _rollovers(a, b, 22) == 3
    assert _rollovers(a, pd.Timestamp("2024-01-01 21:45", tz="UTC"), 22) == 0


def test_one_position_at_a_time():
    df = mk([(10, 10.5, 9.5, 10.4)] * 10)
    sig = np.ones(10, dtype=np.int8)
    t = simulate(df, sig, tp=100, sl=100, max_hold=3, costs=Costs(spread=0.0))
    assert (t["entry_time"].iloc[1] > t["exit_time"].iloc[0])
