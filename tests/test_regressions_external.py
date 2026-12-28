"""Wrong answers and crashes that were fixed, with pandas, numpy or pytz,
which the property tests don't reach.
"""

import copy
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from traces import Histogram, TimeSeries, utils

NEW_YORK = "America/New_York"


def test_numpy_scalar_times_series():
    ts = TimeSeries({1: 10, 2: 20}, default=1)
    for two in (np.int64(2), np.float64(2)):
        doubled = two * ts
        assert isinstance(doubled, TimeSeries)
        assert doubled.items() == [(1, 20), (2, 40)]


@pytest.mark.parametrize("dtype", ["int64", "int32", "uint8", "float16"])
def test_statistics_do_not_overflow_small_numpy_types(dtype):
    high, low = np.array([200, 100], dtype)
    days = [datetime(2020, 1, 1), datetime(2020, 3, 1), datetime(2020, 4, 30)]
    ts = TimeSeries(zip(days, [high, low, low], strict=True))
    month = timedelta(days=30)
    assert ts.sample_interval(month, **ts.measured_span()).tolist() == [
        200,
        200,
        100,
        100,
    ]
    ns = TimeSeries(
        {np.int64(10**15 * i): v for i, v in enumerate([high, low, low])}
    )
    assert ns.mean(**ns.measured_span()) == 150
    assert ns.mean(**ns.measured_span(), interpolate="linear") == 125
    histogram = Histogram([high, low])
    assert histogram.mean() == 150
    assert histogram.variance() == 2500
    assert histogram.quantile(0.5, alpha=0) == 150


@pytest.mark.skipif(
    not hasattr(pd.Timestamp, "as_unit"), reason="needs units other than ns"
)
@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
def test_timestamp_units(unit):
    times = pd.date_range("2020-01-01", periods=5, freq="s").as_unit(unit)
    ts = TimeSeries(zip(times, range(5), strict=True))
    span = ts.measured_span()
    assert ts.mean(**span, interpolate="linear") == 2
    second = pd.Timedelta(1, "s").as_unit(unit)
    averages = ts.moving_average(second, **span, unknown="exclude")
    assert [v for _, v in averages] == [0, 0.5, 1.5, 2.5, 3.5]
    assert utils.time_midpoint(times[0], times[1]) == pd.Timestamp(
        "2020-01-01 00:00:00.5"
    )


@pytest.mark.skipif(
    int(pd.__version__.split(".")[0]) < 3, reason="pandas 2 only has ns"
)
def test_sample_interval_in_the_far_future():
    ts = TimeSeries({datetime(3000, 1, 1): 1, datetime(3000, 1, 2): 3})
    assert ts.sample_interval(43200, **ts.measured_span()).tolist() == [1, 1]


def test_nat_is_not_a_time():
    """GitHub issue 230."""
    start = pd.Timestamp("2018-10-15")
    with pytest.raises(ValueError):
        TimeSeries({start: 1, pd.NaT: 3})
    with pytest.raises(ValueError):
        TimeSeries({start: 1})[pd.NaT]
    with pytest.raises(ValueError):
        pd.NaT in TimeSeries({start: 1})  # noqa: B015


def test_pandas_data():
    """GitHub issue 123: a DataFrame isn't clear, one column is."""
    frame = pd.DataFrame({"value": [1, 2]}, index=[10, 20])
    with pytest.raises(TypeError, match="DataFrame"):
        TimeSeries(frame)
    assert TimeSeries(frame["value"]).items() == [(10, 1), (20, 2)]
    series = pd.Series([1, 2, 3], index=[10, 10, 20])
    assert TimeSeries(series).items() == [(10, 2), (20, 3)]
    # and a pandas Series isn't a constant
    with pytest.raises(TypeError, match="TimeSeries"):
        TimeSeries({0: 1}) + series


def test_arrays_as_values():
    a, b = np.array([1, 2]), np.array([3, 4])
    ts = TimeSeries({0: a, 1: a.copy(), 2: b})
    ts.compact()
    assert [t for t, _ in ts] == [0, 2]
    total = ts + ts
    assert total[2].tolist() == [6, 8]


@pytest.mark.parametrize("value", [np.array([1, 2]), pd.NA])
def test_merge_and_compare_unusual_values(value):
    a = TimeSeries({0: value, 1: value})
    b = TimeSeries({0: 1})
    assert [t for t, _ in TimeSeries.merge([a, b], compact=True)] == [0]
    same = TimeSeries({0: value, 1: copy.copy(value)})
    assert a == same
    assert a != TimeSeries({0: value, 1: 5})


def _zones():
    yield ZoneInfo(NEW_YORK), datetime
    yield NEW_YORK, pd.Timestamp
    pytz = pytest.importorskip("pytz")
    yield pytz.timezone(NEW_YORK), datetime


@pytest.mark.parametrize("kind", [0, 1, 2])
def test_bins_across_a_clock_change(kind):
    zone, make = list(_zones())[kind]

    def local(*args):
        if make is pd.Timestamp:
            naive = pd.Timestamp(*args)
            return naive.tz_localize(zone, ambiguous=True)
        if hasattr(zone, "localize"):
            return zone.localize(datetime(*args), is_dst=True)
        return datetime(*args, tzinfo=zone)

    ts = TimeSeries({local(2020, 10, 31): 1, local(2020, 11, 4): 0})
    span = ts.measured_span()
    days = ts.bin("days", **span)
    assert list(days) == [
        local(2020, 10, 31),
        *(local(2020, 11, d) for d in (1, 2, 3)),
    ]
    total = sum(h.total() for h in days.values())
    assert total == ts.distribution(**span, normalized=False).total()
    assert sum(h.total() for h in ts.bin("hours", **span).values()) == total

    ts = TimeSeries({local(2020, 1, 1): 1, local(2020, 5, 1): 0})
    months = ts.bin("months", **ts.measured_span())
    assert list(months) == [local(2020, m, 1) for m in (1, 2, 3, 4)]

    # a value for each hour of the day has to come back in that hour
    ts = TimeSeries()
    for day in (30, 31):
        for hour in range(24):
            ts[local(2020, 10, day, hour)] = hour
    for day in (1, 2, 3):
        for hour in range(24):
            ts[local(2020, 11, day, hour)] = hour
    by_hour = ts.distribution_by_hour_of_day(**ts.measured_span())
    for hour, histogram in by_hour:
        assert list(histogram) == [hour]


def test_floor_in_the_repeated_hour():
    pytz = pytest.importorskip("pytz")
    zone = pytz.timezone(NEW_YORK)
    for is_dst in (True, False):
        moment = zone.localize(datetime(2020, 11, 1, 1, 45), is_dst=is_dst)
        floor = utils.datetime_floor(moment, "hours")
        assert moment - floor == timedelta(minutes=45)
    later = datetime(2020, 11, 1, 1, 45, tzinfo=ZoneInfo(NEW_YORK), fold=1)
    assert utils.datetime_floor(later, "hours").fold == 1


def test_sample_interval_of_dates():
    ts = TimeSeries({date(2024, 1, 1): 5, date(2024, 1, 3): 2})
    index = pd.date_range("2024-01-01", periods=5, freq="12h")
    assert ts.sample_interval(idx=index).tolist() == [5, 5, 5, 5]
    span = ts.measured_span()
    assert ts.sample_interval(86400, **span).tolist() == [5, 5]
    with pytest.raises(ValueError):
        ts.sample_interval(3600, **span)
    out_of_order = pd.DatetimeIndex(["2024-01-01", "2024-01-03", "2024-01-02"])
    with pytest.raises(ValueError):
        ts.sample_interval(idx=out_of_order)
