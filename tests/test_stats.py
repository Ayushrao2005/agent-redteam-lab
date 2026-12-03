"""Wilson interval tests against known values."""

import pytest

from redteam_lab.stats import format_rate, wilson_interval


def test_known_value():
    # 5 out of 10: the standard textbook Wilson interval is about [0.237, 0.763]
    low, high = wilson_interval(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-3)
    assert high == pytest.approx(0.7634, abs=1e-3)


def test_zero_and_all_stay_inside_0_1():
    low, high = wilson_interval(0, 12)
    assert low == 0.0 and 0.2 < high < 0.3  # 0/12 still allows up to ~24%
    low, high = wilson_interval(12, 12)
    assert high == 1.0 and 0.7 < low < 0.8


def test_more_data_gives_narrower_interval():
    small = wilson_interval(6, 12)
    large = wilson_interval(60, 120)
    assert (large[1] - large[0]) < (small[1] - small[0])


def test_format_rate():
    assert format_rate(5, 10) == "5/10  50%  [24%-76%]"
    assert format_rate(0, 0) == "0/0  n/a"
