from scalp_lab.stack_replay import diagnose
from tests.test_stack_replay import synth


def test_diagnose_random_walk_has_no_edge():
    t, b, a = synth(80000, vol=0.08, seed=4)
    d = diagnose(t, b, a)
    assert d["events"] > 50
    assert d["avg_result_after_hold"] < 0.05            # no edge: about minus the spread, not positive
    assert 35 < d["continued_pct"] < 65
