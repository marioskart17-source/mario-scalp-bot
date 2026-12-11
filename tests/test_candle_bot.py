from scalp_lab.candle_bot import signal_from_bar, should_close, day_ok


def test_signal_colour_and_doji():
    assert signal_from_bar(2000, 2001) == 1 and signal_from_bar(2001, 2000) == -1
    assert signal_from_bar(2000, 2000) == 0 and signal_from_bar(2000, 2000.2, min_body=0.5) == 0


def test_close_on_reversal_or_max_hold():
    assert should_close(1, 2001, 2000, 1, 3) == "reversal"
    assert should_close(-1, 2000, 2001, 1, 3) == "reversal"
    assert should_close(1, 2000, 2001, 3, 3) == "max-hold"
    assert should_close(1, 2000, 2001, 1, 3) is None


def test_day_limits():
    assert day_ok(10, -5, 50, 20) and not day_ok(50, 0, 50, 20) and not day_ok(0, -20, 50, 20)
