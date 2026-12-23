"""One test for each wrong answer found after the first 20.

The ones that need pandas or numpy are in ``test_found_bugs_external.py``.
"""

import copy
import datetime
from datetime import datetime as D
from datetime import timedelta
from fractions import Fraction

import pytest

from traces import EventSeries, Histogram, TimeSeries, inf, utils
from traces.operations import strict_sum

nan = float("nan")
NS = 1600000000000000000


# -- time series ------------------------------------------------------------


def test_sample_times_do_not_drift():
    ts = TimeSeries({0: 0, 0.8: 1, 1: 0})
    assert ts.sample(0.1)[8] == (0.8, 1)
    assert [t for t, _ in ts.sample(0.1)][-1] == 1
    assert ts.sample(0.1, 0, 0.3)[-1] == (0.3, 0)


def test_sample_datetimes_by_a_fraction_of_a_second():
    start, end = D(2020, 1, 1), D(2020, 1, 1, 1)
    samples = TimeSeries({start: 1, end: 2}).sample(1 / 3)
    assert len(samples) == 3 * 3600 + 1
    assert samples[-1] == (end, 2)


def test_sample_large_integer_times_by_a_non_integer():
    small = TimeSeries({0: 0, 10: 1})
    large = TimeSeries({NS: 0, NS + 10: 1})
    assert large.sample(2.5) == [
        (NS + Fraction(t), v) for t, v in small.sample(2.5)
    ]
    assert [v for _, v in large.moving_average(2.5)] == [
        v for _, v in small.moving_average(2.5)
    ]


@pytest.mark.parametrize("end", [inf, float("inf")])
def test_infinite_boundaries_raise(end):
    ts = TimeSeries({0: 1, 1: 2})
    with pytest.raises(ValueError):
        ts.sample(1, 0, end)
    with pytest.raises(ValueError):
        ts.mean(0, end)


def test_infinite_bins_raise():
    with pytest.raises(ValueError):
        TimeSeries({D(2020, 1, 1): 1}).bin("days", end=inf)


def test_linear_mean_of_a_microsecond():
    ts = TimeSeries({D(2020, 1, 1): 0, D(2020, 1, 1, 0, 0, 0, 1): 10})
    assert ts.mean(interpolate="linear") == 5


def test_linear_interpolation_at_a_measurement_ignores_the_next_one():
    ts = TimeSeries({0: 1, 1: None, 2: float("inf")})
    assert ts.get(0, "linear") == 1
    assert ts.get(1, "linear") is None


def test_delete_with_open_slice():
    ts = TimeSeries({0: 1, 5: 2, 9: 3})
    del ts[5:]
    assert ts.items() == [(0, 1)]
    del ts[:]
    assert ts.is_empty()


def test_delete_while_iterating():
    ts = TimeSeries({0: 1, 1: 1, 2: 2, 3: 0})
    for _, t1, value in ts.iterperiods():
        if ts[t1] == value:
            del ts[t1]
    assert ts.items() == [(0, 1), (2, 2), (3, 0)]


def test_set_many_compact_in_any_order():
    ts = TimeSeries()
    ts.set_many([(5, 1), (1, 1)], compact=True)
    assert ts.items() == [(1, 1)]


def test_nan_is_not_a_time():
    ts = TimeSeries({0: 1, 5: 2})
    for call in [
        lambda: ts.set(nan, 1),
        lambda: ts.set_many({nan: 1}),
        lambda: TimeSeries({1: 1, nan: 1}),
        lambda: ts.get(nan),
        lambda: ts.get(nan, "linear"),
        lambda: ts.set_interval(0, nan, 7),
        lambda: ts.remove_points_from_interval(nan, 5),
        lambda: list(ts.iterperiods(nan, 9)),
        lambda: ts.slice(nan, 9),
        lambda: ts.mean(0, nan),
        lambda: EventSeries([1, nan]),
        lambda: EventSeries([1]).append(nan),
        lambda: EventSeries([1]).extend([nan]),
        lambda: EventSeries([1]).events_between(nan, 2),
    ]:
        with pytest.raises(ValueError):
            call()
    assert ts.items() == [(0, 1), (5, 2)]


def test_date_windows_are_whole_days():
    ts = TimeSeries({datetime.date(2020, 1, d): d for d in range(1, 6)})
    day = timedelta(days=1)
    with pytest.raises(ValueError):
        ts.moving_average(day, 3 * day)
    with pytest.raises(ValueError):
        ts.moving_average(day, 1.5 * day, placement="left")
    with pytest.raises(ValueError):
        ts.sample(3600)
    assert ts.moving_average(day, 2 * day)[2] == (
        datetime.date(2020, 1, 3),
        2.5,
    )


def test_bin_dates():
    ts = TimeSeries({datetime.date(2020, 1, d): d for d in range(1, 6)})
    assert list(ts.bin("days", 2)) == [
        datetime.date(2020, 1, d) for d in (1, 3)
    ]
    by_day = dict(ts.distribution_by_day_of_week())
    assert by_day[2].items() == [(1, 1.0)]


def test_bin_by_calendar_units():
    ts = TimeSeries({D(2020, 1, 15): 1, D(2020, 3, 5): 0})
    days = {t: h.total() / 86400 for t, h in ts.bin("months").items()}
    assert days == {D(2020, 1, 1): 17, D(2020, 2, 1): 29, D(2020, 3, 1): 4}
    assert ts.bin("years").peekitem(0)[1].total() == 50 * 86400


def test_bin_from_smaller_bins_gives_the_same_bins():
    ts = TimeSeries({D(2020, 1, 29, 5): 1, D(2020, 2, 6): 0})
    direct = ts.bin("days", 2)
    added_up = ts.bin("days", 2, smaller=ts.bin("hours"))
    assert list(direct) == list(added_up)
    assert direct == added_up


def test_means_can_not_be_added_up():
    ts = TimeSeries({D(2020, 1, 1): 10, D(2020, 1, 3): 0})
    by_hour = ts.bin("hours", transform="mean")
    assert set(by_hour.values()) == {10}
    with pytest.raises(ValueError):
        ts.bin("days", smaller=by_hour, transform="mean")


def test_bin_stays_within_the_mask_boundaries():
    ts = TimeSeries({D(2020, 1, 1): 1, D(2020, 1, 5): 2})
    mask = TimeSeries({D(2020, 1, 1, 12): True, D(2020, 1, 2, 12): True})
    for default in (True, False):
        mask.default = default
        binned = ts.bin("days", mask=mask)
        assert [h.total() for h in binned.values()] == [43200, 43200]


def test_merge_with_an_operation_that_fails_for_the_defaults():
    merged = TimeSeries.merge(
        [TimeSeries({0: 1}), TimeSeries({0: 2})], operation=sum
    )
    assert merged.items() == [(0, 3)]
    assert merged.default is None


def test_zero_plus_series():
    ts = TimeSeries({0: None, 1: 2})
    assert (0 + ts).items() == (ts + 0).items()
    assert (0 + ts).default == (ts + 0).default
    total = sum([ts])
    total[5] = 9
    assert ts.items() == [(0, None), (1, 2)]


def test_csv_with_a_blank_line_or_nothing(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("time,value\n2020-01-01 00:00:00,5\n\n")
    assert TimeSeries.from_csv(path).items() == [(D(2020, 1, 1), "5")]
    path.write_text("")
    assert TimeSeries.from_csv(path).is_empty()


@pytest.mark.parametrize("key", ["1_000", " 5 ", "٣", "infinity", "NaN"])
def test_json_keys_that_only_look_like_numbers(key):
    with pytest.raises(ValueError):
        TimeSeries.from_json(json_string=f'{{"{key}": 1}}')


# -- histogram --------------------------------------------------------------


def test_quantile_with_one_tiny_count():
    histogram = Histogram.from_dict({1: 1e-9, 2: 1e8, 3: 1e8, 4: 1e8})
    assert histogram.median() == 3


@pytest.mark.parametrize("n", [12, 14, 18, 20])
def test_quantile_of_normalized_counts(n):
    ts = TimeSeries({i: i for i in range(n + 1)})
    expected = (n - 1) / 2
    assert ts.distribution(normalized=False).median(alpha=0) == expected
    assert ts.distribution().median(alpha=0) == expected


def test_zero_counts_are_not_observed():
    histogram = Histogram.from_dict({nan: 0, inf: 0, -5: 0, 1: 2, 3: 2})
    assert histogram.mean() == 2
    assert histogram.variance() == 1
    assert histogram.min() == 1
    assert histogram.quantiles([0, 1], alpha=0) == [1, 3]


def test_nan_values():
    histogram = Histogram([1.0, nan, float("nan"), 0.5])
    assert histogram[nan] == 2
    for statistic in ("min", "max", "mean", "median"):
        result = getattr(histogram, statistic)()
        assert result != result


def test_quantile_of_strings():
    assert Histogram(["a", "b"]).quantiles([0, 0.2, 1], alpha=0) == [
        "a",
        "a",
        "b",
    ]


def test_values_without_an_order():
    histogram = Histogram([1, "a"])
    for statistic in ("min", "max", "median"):
        with pytest.raises(TypeError):
            getattr(histogram, statistic)()


@pytest.mark.parametrize("alpha", [-0.1, 0.6, 1])
def test_invalid_alpha(alpha):
    with pytest.raises(ValueError):
        Histogram([1, 2]).median(alpha=alpha)


def test_histogram_repr():
    assert repr(Histogram([1, 1, 2])) == "Histogram({1: 2, 2: 1})"


# -- events -----------------------------------------------------------------


def test_events_stay_sorted():
    events = EventSeries([1, 5])
    events.append(3)
    events.insert(0, 4)
    events += [0]
    events[0] = 6
    assert events == [1, 3, 4, 5, 6]
    assert copy.copy(events) == copy.deepcopy(events) == events
    events *= 2
    assert events == [1, 1, 3, 3, 4, 4, 5, 5, 6, 6]
    events.sort()
    for call in (events.reverse, lambda: events.sort(reverse=True)):
        with pytest.raises(TypeError):
            call()


def test_no_events_between_reversed_boundaries():
    assert EventSeries([1, 2, 3]).events_between(3, 1) == 0


# -- infinity, utils and operations -----------------------------------------


def test_infinity_like_float():
    assert 0.5**inf == 0
    assert inf**-1 == 0
    assert (-inf) ** 3 == -inf
    assert -5 // inf == -1
    assert 5 % inf == 5
    assert -5 % inf == inf
    assert hash(inf) == hash(float("inf"))
    assert not inf > nan
    assert not -inf < nan
    with pytest.raises(ZeroDivisionError):
        inf / 0
    for call in (
        lambda: float("inf") - inf,
        lambda: float("inf") + -inf,
        lambda: float("inf") / inf,
        lambda: inf * nan,
    ):
        with pytest.raises(TypeError):
            call()


def test_strict_sum_of_an_iterator():
    assert strict_sum(iter([1, 2, 3])) == 6
    assert strict_sum(iter([1, None])) is None


def test_midpoint_of_large_integers():
    assert utils.time_midpoint(NS + 1, NS + 2) == NS + Fraction(3, 2)
    assert utils.time_midpoint(0, 3) == 1.5


@pytest.mark.parametrize("n_units", [0, -2])
def test_floor_needs_a_positive_number_of_units(n_units):
    with pytest.raises(ValueError):
        utils.datetime_floor(D(2020, 5, 6), "days", n_units)
