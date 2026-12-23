"""Wrong answers found by a second model of docs/semantics.rst, written
without seeing the library or the first model.
"""

import pickle
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from traces import Histogram, TimeSeries, inf, utils
from traces.histogram import UnorderableElements


def test_bins_need_a_finite_start():
    with pytest.raises(ValueError):
        TimeSeries(default=1).bin("days", 1, -inf, datetime(2024, 1, 1))


def test_period_as_long_as_the_time_except_for_rounding():
    ts = TimeSeries(default=1)
    assert ts.sample(0.4, 1.6, 2.0) == [(1.6, 1), (2.0, 1)]
    mask = TimeSeries({1.6: True, 2.0: False})
    assert ts.sample(0.4, mask=mask) == [(1.6, 1), (2.0, 1)]


def test_window_starts_or_ends_exactly_at_the_time():
    ts = TimeSeries({0.2: 0, 1.8: 0})
    window = 0.7000000000000001
    right = ts.moving_average(0.5, window, placement="right")
    assert right[0] == (0.2, None)
    left = ts.moving_average(0.5, window, placement="left")
    assert left[0] == (0.2, 0)


def test_values_with_only_a_partial_order():
    histogram = Histogram([frozenset({1}), frozenset({2})])
    for statistic in ("min", "max", "median"):
        with pytest.raises(UnorderableElements):
            getattr(histogram, statistic)()
    assert Histogram([frozenset({1}), frozenset()]).max() == {1}


def test_pickled_nan():
    nan = float("nan")
    histogram = pickle.loads(pickle.dumps(Histogram([nan, 1, 1])))  # noqa: S301
    assert histogram[nan] == 1
    assert histogram[1] == 2


def test_midpoint_of_dates():
    first = date(2024, 1, 1)
    assert utils.time_midpoint(first, date(2024, 1, 5)) == date(2024, 1, 3)
    with pytest.raises(ValueError):
        utils.time_midpoint(first, date(2024, 1, 4))


@pytest.mark.parametrize("second", [0, 30])
def test_bins_of_a_mask_with_one_point(second):
    mask = TimeSeries({datetime(2024, 1, 1, 0, 0, second): True})
    assert len(TimeSeries(default=1).bin("minutes", mask=mask)) == 0


def test_dates_have_no_hours():
    ts = TimeSeries({date(2024, 1, 1): 1, date(2024, 1, 3): 2})
    with pytest.raises(ValueError):
        ts.distribution_by_hour_of_day()


@pytest.mark.parametrize("unit", ["hours", "days"])
def test_bins_from_smaller_bins_after_a_skipped_midnight(unit):
    zone = ZoneInfo("America/Sao_Paulo")
    start = datetime(2018, 11, 4, 12, tzinfo=zone)
    end = datetime(2018, 11, 6, 12, tzinfo=zone)
    ts = TimeSeries(default=1)
    smaller = ts.bin(unit, start=start, end=end)
    added_up = ts.bin("days", smaller=smaller)
    assert list(added_up) == [
        datetime(2018, 11, 4, 1, tzinfo=zone),
        datetime(2018, 11, 5, tzinfo=zone),
        datetime(2018, 11, 6, tzinfo=zone),
    ]
    assert added_up == ts.bin("days", start=start, end=end)
