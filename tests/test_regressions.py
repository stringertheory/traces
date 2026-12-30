"""Wrong answers and crashes that were fixed, which the property tests
don't reach: unusual sizes of numbers, dates, and arguments that are
wrong. The ones that need pandas, numpy or matplotlib are in
``test_regressions_external.py``.
"""

import datetime
import sys
from datetime import datetime as D
from datetime import timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from traces import UNKNOWN, TimeSeries, inf, utils

NS = 1600000000000000000


def test_sample_large_integer_times_by_a_non_integer():
    small = TimeSeries({0: 0, 10: 1})
    large = small.shift(NS)
    assert large.sample(2.5, NS, NS + 10) == [
        (NS + Fraction(t), v) for t, v in small.sample(2.5, 0, 10)
    ]
    assert [
        v
        for _, v in large.moving_average(
            2.5, start=NS, end=NS + 10, unknown="exclude"
        )
    ] == [
        v
        for _, v in small.moving_average(
            2.5, start=0, end=10, unknown="exclude"
        )
    ]


def test_period_as_long_as_the_time_except_for_rounding():
    ts = TimeSeries(default=1)
    assert ts.sample(0.4, 1.6, 2.0) == [(1.6, 1), (2.0, 1)]
    mask = TimeSeries({1.6: True, 2.0: False}, default=False)
    assert ts.sample(0.4, mask=mask) == [(1.6, 1), (2.0, 1)]


def test_window_starts_or_ends_exactly_at_the_time():
    ts = TimeSeries({0.2: 0, 1.8: 0})
    window = 0.7000000000000001
    right = ts.moving_average(
        0.5, window, 0.2, 1.8, placement="right", unknown="propagate"
    )
    assert right[0] == (0.2, UNKNOWN)
    left = ts.moving_average(0.5, window, 0.2, 1.8, placement="left")
    assert left[0] == (0.2, 0)


def test_linear_mean_of_a_microsecond():
    ts = TimeSeries({D(2020, 1, 1): 0, D(2020, 1, 1, 0, 0, 0, 1): 10})
    assert ts.mean(**ts.measured_span(), interpolate="linear") == 5


@pytest.mark.parametrize("end", [inf, float("inf")])
def test_infinite_boundaries_raise(end):
    ts = TimeSeries({0: 1, 1: 2})
    for call in (
        lambda: ts.sample(1, 0, end),
        lambda: ts.mean(0, end),
        lambda: ts.moving_average(1, start=0, end=end),
        lambda: TimeSeries({D(2020, 1, 1): 1}).bin("days", D(2020, 1, 1), end),
        lambda: TimeSeries(default=1).bin("days", -inf, D(2024, 1, 1)),
    ):
        with pytest.raises(ValueError):
            call()


def test_date_windows_are_whole_days():
    ts = TimeSeries({datetime.date(2020, 1, d): d for d in range(1, 6)})
    span = ts.measured_span()
    day = timedelta(days=1)
    with pytest.raises(ValueError):
        ts.moving_average(day, 3 * day, **span)
    with pytest.raises(ValueError):
        ts.moving_average(day, 1.5 * day, **span, placement="left")
    with pytest.raises(ValueError):
        ts.sample(3600, **span)
    with pytest.raises(ValueError, match="dates"):
        ts.distribution_by_hour_of_day(**span)
    with pytest.raises(ValueError, match="dates"):
        list(utils.datetime_range(span["start"], span["end"], "hours"))
    assert ts.moving_average(day, 2 * day, **span, unknown="exclude")[2] == (
        datetime.date(2020, 1, 3),
        2.5,
    )


def test_delete_with_open_slice():
    ts = TimeSeries({0: 1, 5: 2, 9: 3})
    del ts[5:]
    assert ts.items() == [(0, 1)]
    del ts[:]
    assert ts.is_empty()


def test_delete_while_iterating():
    ts = TimeSeries({0: 1, 1: 1, 2: 2, 3: 0})
    for _, t1, value in ts.iterperiods(0, 3):
        if ts[t1] == value:
            del ts[t1]
    assert ts.items() == [(0, 1), (2, 2), (3, 0)]


def test_slice_with_a_step():
    ts = TimeSeries({0: 1, 1: 2})
    with pytest.raises(ValueError):
        del ts[0:9:3]
    with pytest.raises(ValueError):
        ts[0:9:3] = 1
    assert ts.items() == [(0, 1), (1, 2)]


def test_merge_accepts_a_generator():
    a = TimeSeries({0: 1, 2: 3}, default=0)
    b = TimeSeries({1: 1}, default=0)
    assert TimeSeries.merge(ts for ts in [a, b]) == TimeSeries.merge([a, b])


@pytest.mark.parametrize("n", [12, 14, 18, 20])
def test_quantile_of_normalized_counts(n):
    ts = TimeSeries({i: i for i in range(n + 1)})
    expected = (n - 1) / 2
    distribution = ts.distribution(0, n)
    assert distribution.median(alpha=0) == expected
    assert distribution.normalized().median(alpha=0) == expected


def test_bins_after_a_skipped_midnight():
    """The day the clocks skip midnight starts at 1am."""
    zone = ZoneInfo("America/Sao_Paulo")
    start = D(2018, 11, 4, 12, tzinfo=zone)
    end = D(2018, 11, 6, 12, tzinfo=zone)
    ts = TimeSeries(default=1)
    assert list(ts.bin("days", start=start, end=end)) == [
        D(2018, 11, 4, 1, tzinfo=zone),
        D(2018, 11, 5, tzinfo=zone),
        D(2018, 11, 6, tzinfo=zone),
    ]


def test_wrong_arguments():
    ts = TimeSeries({0: 1, 5: 2})
    with pytest.raises(ValueError, match="placement"):
        ts.moving_average(1, start=0, end=5, placement="middle")
    with pytest.raises(ValueError, match="interpolate"):
        ts.mean(0, 5, interpolate="cubic")


@pytest.mark.parametrize(
    "method, arguments",
    [
        ("sample_interval", {"sampling_period": 1, "start": 0, "end": 5}),
        ("plot", {}),
    ],
)
def test_missing_optional_dependency(monkeypatch, method, arguments):
    monkeypatch.setitem(sys.modules, "pandas", None)
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "matplotlib.pyplot", None)
    ts = TimeSeries({0: 1, 5: 2})
    with pytest.raises(ImportError, match=r"pandas|matplotlib"):
        getattr(ts, method)(**arguments)


def test_json_with_nanoseconds_without_pandas(monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", None)
    text = '{"2020-01-01T00:00:00.123456": 1}'
    ts = TimeSeries.from_json(json_string=text)
    assert ts.first_key() == D(2020, 1, 1, 0, 0, 0, 123456)


def test_moving_average_window_of_large_floats():
    """The end of the window was rounded to the start of it."""
    ts = TimeSeries({1e16: 0}, default=1)
    average = ts.moving_average(2.0, start=1e16, end=1e16 + 2)
    assert average[0] == (1e16, 0.5)


def test_unary_error_does_not_blame_none():
    """The error said None might be the cause, because the unary functions
    were called with None as a second value.
    """
    with pytest.raises(TypeError) as error:
        -TimeSeries({0: "a"})
    assert "None" not in str(error.value)


def test_bins_do_not_depend_on_start():
    """With a count that doesn't divide the next larger unit evenly, the
    first bin started at a rounded start but later bins didn't, so the same
    day was in a different bin depending on `start`. Those counts raise.
    """
    ts = TimeSeries(default=1)
    with pytest.raises(ValueError, match="evenly"):
        ts.bin("2 days", D(2024, 1, 27), D(2024, 2, 4))
    with pytest.raises(ValueError, match="evenly"):
        ts.bin("5 months", D(2024, 1, 1), D(2025, 4, 1))
    # counts that divide evenly give the same bins from any start
    from_january = ts.bin("3 months", D(2024, 1, 1), D(2025, 1, 1))
    from_march = ts.bin("3 months", D(2024, 3, 15), D(2025, 1, 1))
    assert list(from_march) == list(from_january)


def test_two_hour_bins_after_the_clocks_skip_an_hour():
    """In New York, 2am was skipped on 2020-03-08, so the bin from 2am
    starts at 3am, and the next bins started at 5am and 7am.
    """
    zone = ZoneInfo("America/New_York")
    ts = TimeSeries(default=1)
    bins = ts.bin(
        "2 hours",
        D(2020, 3, 8, 3, 9, tzinfo=zone),
        D(2020, 3, 8, 8, tzinfo=zone),
    )
    assert [t.hour for t in bins] == [3, 4, 6]


def test_bins_of_a_float_width_start_with_the_bin_of_start():
    """By rounding, the first bin was the one before that of start."""
    start = -3 * 0.1
    bins = TimeSeries(default=1).bin(0.1, start, 0)
    assert len(bins) == 3
    assert next(iter(bins)) <= start


def test_linear_mean_of_a_window_of_large_floats():
    """A Fraction minus a float was a float, so the difference of 1 from
    1e16 was lost, and the window counted as no time after 1e16.
    """
    ts = TimeSeries({1e16: 0, 1e16 + 2: 1})
    window = (Fraction(10**16) - 1, Fraction(10**16) + 1)
    assert ts.mean(*window, interpolate="linear", unknown="exclude") == 0.25
