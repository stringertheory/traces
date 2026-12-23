"""The decisions about defaults, None, equality and clock changes.

A time series has a value at all times. The default is the value from the
beginning of time until the first measurement, but isn't a measurement.
"""

import operator
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from traces import EventSeries, TimeSeries, utils

NEW_YORK = ZoneInfo("America/New_York")
SPRING = datetime(2020, 3, 8, tzinfo=NEW_YORK)
FALL = datetime(2020, 11, 1, tzinfo=NEW_YORK)
HOUR = timedelta(hours=1)


# -- the default is a value -------------------------------------------------


def test_equality_includes_the_default():
    assert TimeSeries({0: 1}, default=0) == TimeSeries({0: 1}, default=0)
    assert TimeSeries({0: 1}, default=0) != TimeSeries({0: 1})
    assert TimeSeries(default=1) != TimeSeries(default=2)
    assert TimeSeries({0: 1}) != TimeSeries({0: 1, 5: 1})


def test_truth_includes_the_default():
    assert TimeSeries(default=0)
    assert TimeSeries({0: None})
    assert not TimeSeries()
    assert TimeSeries(default=0).is_empty()
    assert TimeSeries(default=0).n_points() == 0


def test_equals_on_part_of_the_time():
    a = TimeSeries({0: 1, 5: 2, 9: 3}, default=0)
    b = TimeSeries({0: 1, 2: 1, 5: 2, 9: 4}, default=7)
    assert not a.equals(b)
    assert a.equals(b, start=0, end=9)
    assert a.equals(b, 3, 6)
    assert not a.equals(b, start=0)
    assert not a.equals(b, end=9)
    assert not a.equals(b, -1, 9)
    assert not a.equals(b, 8, 10)
    b.default = 0
    assert a.equals(b, end=9)
    b[9] = 3
    assert a.equals(b)
    assert a != b
    with pytest.raises(ValueError):
        a.equals(b, 5, 5)
    with pytest.raises(TypeError):
        a.equals(1)


def test_an_operator_fails_on_defaults_like_on_values():
    a, b = TimeSeries({0: 1}, default=0), TimeSeries({0: 2}, default=0)
    with pytest.raises(ZeroDivisionError):
        a / b
    with pytest.raises(TypeError):
        TimeSeries({0: 1}, default="a") - 1
    assert a.operation(b, operator.truediv, default=None).items() == [(0, 0.5)]
    # one that is not known gives a result that is not known
    assert (a / TimeSeries({0: 2})).default is None
    assert TimeSeries({0: 1}).operation(3, max).default is None
    with pytest.raises(TypeError):
        TimeSeries.merge(
            [TimeSeries(default="a"), TimeSeries(default=1)], operation=sum
        )


@pytest.mark.parametrize(
    "function",
    [
        operator.add,
        operator.sub,
        operator.mul,
        operator.truediv,
        operator.pow,
        operator.and_,
        operator.or_,
        operator.xor,
    ],
)
def test_a_constant_is_a_series_with_only_a_default(function):
    ts = TimeSeries({0: 1, 2: 1, 3: None, 4: 5}, default=3)
    constant = TimeSeries(default=2)
    assert function(ts, 2).equals(function(ts, constant))
    assert function(2, ts).equals(function(constant, ts))


# -- None is not known ------------------------------------------------------


def test_sum_with_none_is_not_known():
    a = TimeSeries({0: 1, 1: None, 2: 3})
    b = TimeSeries({0: 10}, default=10)
    assert (a + b).items() == [(0, 11), (1, None), (2, 13)]
    assert (a + 1).items() == (1 + a).items() == [(0, 2), (1, None), (2, 4)]
    assert sum([a, b]) == a + b
    assert (a + b).default is None


def test_sum_raises_what_python_raises():
    with pytest.raises(TypeError):
        TimeSeries({0: 1}, default=0) + TimeSeries({0: "a"}, default=0)
    words = TimeSeries({0: "a"}) + TimeSeries({0: "b"})
    assert words[0] == "ab"


def test_logic_keeps_none():
    ts = TimeSeries({0: None, 1: 0, 2: 5})
    assert (~ts).items() == [(0, None), (1, True), (2, False)]
    assert ts.to_bool().items() == [(0, None), (1, False), (2, True)]
    assert (ts ^ True).items() == (~ts).items()


# -- durations are real time ------------------------------------------------


@pytest.mark.parametrize("day, hours", [(SPRING, 23), (FALL, 25)])
def test_a_day_with_a_clock_change(day, hours):
    next_day = day + timedelta(days=1)
    ts = TimeSeries({day: 0, day + 12 * HOUR: 1, next_day: 0})
    assert ts.distribution(normalized=False).total() == hours * 3600
    assert ts.mean() == 12 / hours
    in_utc = TimeSeries({t.astimezone(timezone.utc): v for t, v in ts})
    assert ts.mean(interpolate="linear") == in_utc.mean(interpolate="linear")
    assert [h.total() for h in ts.bin("days").values()] == [hours * 3600]

    samples = ts.sample(HOUR)
    assert len(samples) == hours + 1
    assert all(t.tzinfo is NEW_YORK for t, _ in samples)
    assert [
        (t.astimezone(timezone.utc), v) for t, v in samples
    ] == in_utc.sample(HOUR)
    for placement in ("left", "center", "right"):
        assert [
            v for _, v in ts.moving_average(HOUR / 2, placement=placement)
        ] == [
            v for _, v in in_utc.moving_average(HOUR / 2, placement=placement)
        ]
    for time, _ in samples:
        assert ts.get(time, "linear") == pytest.approx(
            in_utc.get(time.astimezone(timezone.utc), "linear")
        )


@pytest.mark.parametrize("unit, n", [("hours", 1), ("minutes", 15)])
@pytest.mark.parametrize("day, hours", [(SPRING, 23), (FALL, 25)])
def test_small_bins_on_a_day_with_a_clock_change(day, hours, unit, n):
    ts = TimeSeries({day: 1, day + timedelta(days=1): 0})
    bins = ts.bin(unit, n)
    totals = [h.total() for h in bins.values()]
    assert sum(totals) == hours * 3600
    assert min(totals) == {"hours": 3600, "minutes": 900}[unit]
    # the repeated hour has the same clock times, so it's the same bin
    assert len(bins) == (24 - (day is SPRING)) * (3600 // min(totals))


def test_measurements_in_the_repeated_hour():
    first = datetime(2020, 11, 1, 1, 50, tzinfo=NEW_YORK)
    second = datetime(2020, 11, 1, 1, 10, tzinfo=NEW_YORK, fold=1)
    end = datetime(2020, 11, 1, 2, tzinfo=NEW_YORK)
    ts = TimeSeries({first: 1, second: 2, end: 0})
    # 20 minutes from 1:50 to 1:10, and then 50 minutes to 2:00
    durations = dict(ts.distribution(first, end, normalized=False).items())
    assert durations == {1: 20 * 60, 2: 50 * 60}


def test_time_between_events_is_real_time():
    events = EventSeries([FALL, FALL + timedelta(days=1)])
    assert list(events.iter_interevent_times()) == [25 * HOUR]


def test_midnight_that_does_not_exist():
    zone = ZoneInfo("America/Sao_Paulo")
    start = datetime(2018, 11, 3, tzinfo=zone)
    end = datetime(2018, 11, 6, tzinfo=zone)
    ts = TimeSeries({start: 1, end: 0})
    bins = ts.bin("days")
    assert [(t.day, t.hour) for t in bins] == [(3, 0), (4, 1), (5, 0)]
    assert [h.total() / 3600 for h in bins.values()] == [24, 23, 24]
    late = datetime(2018, 11, 4, 5, tzinfo=zone)
    bins = ts.bin("days", start=late)
    assert [(t.day, t.hour) for t in bins] == [(4, 1), (5, 0)]
    assert utils.datetime_floor(late, "days").hour == 1


def test_a_constant_none_is_not_known():
    ts = TimeSeries(default=1)
    assert ts.operation(None, operator.add).default is None
    assert ts.operation(TimeSeries(), operator.add).default is None


def test_linear_interpolation_next_to_none_is_not_known():
    ts = TimeSeries({0: 1, 2: None, 4: 3, 6: 5})
    assert [v for _, v in ts.sample(1, interpolate="linear")] == [
        *(1, None, None, None),
        *(3, 4, 5),
    ]
    assert ts.mean(interpolate="linear") == 4


def test_slice_with_a_step():
    ts = TimeSeries({0: 1, 1: 2})
    with pytest.raises(ValueError):
        del ts[0:9:3]
    with pytest.raises(ValueError):
        ts[0:9:3] = 1
    assert ts.items() == [(0, 1), (1, 2)]
