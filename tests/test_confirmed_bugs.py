"""One test for each bug confirmed in traces 0.7.0 (commit 8c8bde5).

Bug 3 needs pandas and is in ``test_confirmed_bugs_external.py``.
"""

import datetime
import json
from datetime import datetime as D
from fractions import Fraction

import pytest

from traces import EventSeries, Histogram, TimeSeries, inf, utils

UTC = datetime.timezone.utc


def H(histogram):
    return dict(histogram.items())


# -- silent wrong answers ---------------------------------------------------


def test_01_large_integer_times():
    ns = 1700000000000000000
    ts = TimeSeries({ns + 100: 10, ns + 200: 20, ns + 300: 0}, default=-1000)
    assert ts.mean() == 15.0


def test_01_integers_beyond_float_precision():
    b = 2**53
    ts = TimeSeries({b + 1: "a", b + 2: "b", b + 4: "c"}, default="D")
    assert H(ts.distribution(normalized=False)) == {"a": 1, "b": 2}


def test_01_large_float_times():
    ts = TimeSeries({1e16: "a", 1e16 + 2: "b", 1e16 + 4: "c"})
    assert H(ts.distribution(normalized=False)) == {"a": 2, "b": 2}


@pytest.mark.parametrize(
    "moment, monday",
    [
        (D(2020, 1, 8, 5), D(2020, 1, 6)),
        (D(2019, 12, 30, 5), D(2019, 12, 30)),
        (D(2021, 1, 2, 5), D(2020, 12, 28)),
    ],
)
def test_02_floor_to_weeks(moment, monday):
    assert utils.datetime_floor(moment, "weeks") == monday


def test_04_mask_alone_is_truthy():
    ts = TimeSeries({0: 1, 5: 3, 10: 1})
    mask = TimeSeries({0: 2, 10: 0}, default=0)
    assert H(ts.distribution(mask=mask, normalized=False)) == {1: 5, 3: 5}
    assert ts.mean(mask=mask) == 2


def test_05_sample_uses_mask():
    ts = TimeSeries({0: 1, 5: 3, 10: 1})
    mask = TimeSeries({0: True, 2: False}, default=False)
    assert ts.sample(1, 0, 6, mask=mask) == [(0, 1), (1, 1), (2, 1)]


def test_06_n_points_counts_each_point_once():
    mask = TimeSeries({0: True, 1: False}, default=True)
    assert TimeSeries({0: 0}).n_points(mask=mask, include_end=True) == 1

    mask = TimeSeries({0: True, 5: True, 10: False}, default=False)
    ts = TimeSeries({5: 1})
    assert ts.n_points(mask=mask, include_end=True, normalized=True) == 1.0


def test_07_operators_keep_the_default():
    a = TimeSeries({1: 1, 3: 2}, default=0)
    b = TimeSeries({2: 5}, default=0)
    assert (a - b)[0] == 0
    assert (a + b)[0] == 0
    assert (a * b)[0] == 0
    assert (a & b)[0] == 0
    assert (a | b)[0] == 0
    assert (a ^ b)[0] is False
    assert a.threshold(-1)[0] is True


def test_07_count_active_is_zero_before_the_first_event():
    active = EventSeries.count_active(EventSeries([1, 2]), EventSeries([3]))
    assert active[0] == 0


def test_08_quantile_at_zero():
    assert Histogram([1, 2, 3, 10]).quantile(0, alpha=0) == 1
    assert Histogram([0, 1]).quantiles([0.0, 0.25], alpha=0) == [0, 0]


def test_09_set_many_compact_on_existing_series():
    ts = TimeSeries({0: 5}, default=1)
    ts.set_many([(2, 1), (3, 2)], compact=True)
    assert ts.items() == [(0, 5), (2, 1), (3, 2)]


def test_10_bin_keeps_the_last_partial_bin():
    ts = TimeSeries({D(2020, 1, 1, 6): 1, D(2020, 1, 3, 18): 0})
    binned = ts.bin("days")
    assert list(binned) == [D(2020, 1, 1), D(2020, 1, 2), D(2020, 1, 3)]
    assert sum(h.total() for h in binned.values()) == 216000


def test_11_merge_accepts_a_generator():
    a = TimeSeries({0: 1, 2: 3}, default=0)
    b = TimeSeries({1: 1}, default=0)
    merged = TimeSeries.merge(ts for ts in [a, b])
    assert merged == TimeSeries.merge([a, b])
    assert len(merged) == 3


def test_12_number_minus_infinity():
    assert 5 - inf == -inf
    assert 5 - (-inf) == inf


# -- crashes on valid input -------------------------------------------------


def test_13_iterintervals_on_short_series():
    assert list(TimeSeries().iterintervals()) == []
    assert list(TimeSeries({1: 1}).iterintervals(3)) == []


def test_14_floor_to_several_days():
    floor = utils.datetime_floor
    assert floor(D(2020, 1, 1, 5), "days", 2) == D(2020, 1, 1)
    assert floor(D(2020, 1, 2, 5), "days", 2) == D(2020, 1, 1)
    assert floor(D(2020, 1, 3, 5), "days", 2) == D(2020, 1, 3)


def test_14_bin_several_days():
    ts = TimeSeries({D(2020, 1, 1, 6): 1, D(2020, 1, 5): 0})
    assert list(ts.bin("days", n_units=2)) == [D(2020, 1, 1), D(2020, 1, 3)]


def test_15_weekday_monday():
    assert utils.weekday_number("monday") == 0
    assert utils.weekday_number("Monday") == 0


def test_16_aware_datetimes():
    ts = TimeSeries(
        {D(2020, 1, 1, 6, tzinfo=UTC): 1, D(2020, 1, 2, tzinfo=UTC): 0}
    )
    assert list(ts.bin("days")) == [D(2020, 1, 1, tzinfo=UTC)]
    by_hour = dict(ts.distribution_by_hour_of_day())
    assert H(by_hour[5]) == {}
    assert H(by_hour[6]) == {1: 1.0}
    by_day = dict(ts.distribution_by_day_of_week())
    assert H(by_day[2]) == {1: 1.0}


def test_17_add_a_constant():
    ts = TimeSeries({0: 1, 1: 2}, default=5)
    assert (ts + 1).items() == [(0, 2), (1, 3)]
    assert (ts + 1).default == 6


def test_18_fraction_period():
    half = Fraction(1, 2)
    ts = TimeSeries({0: 1, 2: 3})
    assert ts.sample(half)[1] == (half, 1)
    assert dict(ts.moving_average(half, placement="left"))[half] == 1


def test_19_failed_update_changes_nothing():
    ts = TimeSeries({1: 1})
    with pytest.raises(TypeError):
        ts.set_many({"a": 2})
    assert len(ts) == 1
    assert ts.items() == [(1, 1)]


@pytest.mark.parametrize("data", [{1: 2}, {20200101: 2}, {1.5: 2, 1e300: 3}])
def test_20_json_dict_round_trip_of_numbers(data):
    ts = TimeSeries(data)
    text = ts.to_json(dict_format=True)
    assert json.loads(text)
    assert TimeSeries.from_json(json_string=text) == ts
