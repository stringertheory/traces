"""Hypothesis strategies shared by the property tests.

A test draws an ``Axis`` first, which is a family of times that can be
compared with each other. Times on an axis are numbered by a whole number,
the tick, so that measurements and windows easily fall on the same time::

    @given(st.data())
    def test_something(data):
        axis = data.draw(axes())
        ts, model = data.draw(pairs(axis, numbers()))
        start, end = data.draw(windows(axis))

The number of examples for each test is 100, always the same ones. Set the
environment variable ``HYPOTHESIS_EXAMPLES`` for a longer search with new
random examples each time.
"""

import datetime
import math
import os
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from traces import UNKNOWN, TimeSeries

from .reference_model import Model, add_up, is_nan, number, plain

EXAMPLES = os.environ.get("HYPOTHESIS_EXAMPLES")

settings.register_profile(
    "traces",
    deadline=None,
    max_examples=int(EXAMPLES or 100),
    derandomize=EXAMPLES is None,
    database=None,
    suppress_health_check=[
        HealthCheck.too_slow,
        HealthCheck.data_too_large,
        HealthCheck.filter_too_much,
    ],
)
settings.load_profile("traces")

UTC = datetime.timezone.utc
UNKNOWN_OPTIONS = ["raise", "exclude", "propagate"]
NAN = float("nan")
RELATIVE = 1e-9


# -- times ------------------------------------------------------------------


@dataclass(frozen=True)
class Axis:
    """Times `base`, `base + unit`, `base + 2 * unit`, and so on."""

    name: str
    base: Any
    unit: Any
    convert: Any = None

    def time(self, tick):
        result = self.base + tick * self.unit
        return self.convert(result, tick) if self.convert else result

    def duration(self, ticks):
        return ticks * self.unit

    def __repr__(self):
        return f"Axis({self.name}, base={self.base!r}, unit={self.unit!r})"


def _mixed_number(value, tick):
    """The same number as an int, float or Fraction."""
    if tick % 3 == 0:
        return float(value)
    if tick % 3 == 1 and value.denominator == 1:
        return int(value)
    return value


def _mixed_offset(value, tick):
    """The same moment with another UTC offset."""
    offset = datetime.timedelta(minutes=[0, 330, -480][tick % 3])
    return value.astimezone(datetime.timezone(offset))


def _in_zone(name):
    """Steps of real time, shown as datetimes with a ZoneInfo."""
    zone = ZoneInfo(name)

    def convert(value, tick):
        return value.astimezone(zone)

    return st.builds(
        Axis,
        st.just(name),
        st.sampled_from(MOMENTS).map(
            lambda t: t.replace(tzinfo=zone).astimezone(UTC)
        ),
        st.sampled_from(TIMEDELTAS),
        st.just(convert),
    )


def _is_ordered_by_clock(axis):
    clock = [axis.time(tick).replace(tzinfo=None) for tick in range(-60, 61)]
    return all(a < b for a, b in zip(clock, clock[1:], strict=False))  # noqa: RUF007


# interesting moments: leap day, ISO week 53, end of the year, a long month
# after a short one, just before the clocks change in New York
MOMENTS = [
    datetime.datetime(2020, 1, 1),
    datetime.datetime(2020, 2, 28, 22, 30),
    datetime.datetime(2020, 3, 7, 23, 59, 59, 999999),
    datetime.datetime(2020, 10, 31, 23),
    datetime.datetime(2020, 12, 27, 6),
    datetime.datetime(2021, 12, 31, 23, 59, 58),
    datetime.datetime(1969, 12, 31, 12),
    # midnight is skipped in Sao Paulo, 30 minutes are repeated on Lord Howe
    datetime.datetime(2018, 11, 3, 22),
    datetime.datetime(2020, 4, 4, 23, 15),
    # in the hour before the clocks go back in New York
    datetime.datetime(2020, 11, 1, 1, 10),
]
TIMEDELTAS = [
    datetime.timedelta(microseconds=2),
    datetime.timedelta(seconds=1),
    datetime.timedelta(minutes=10),
    datetime.timedelta(minutes=30),
    datetime.timedelta(hours=1),
    datetime.timedelta(hours=7),
    datetime.timedelta(days=1),
    datetime.timedelta(days=3, hours=5, seconds=1),
]
NEW_YORK = ZoneInfo("America/New_York")


def _axis(name, bases, units, convert=None):
    return st.builds(
        Axis,
        st.just(name),
        st.sampled_from(bases),
        st.sampled_from(units),
        st.just(convert),
    )


def _aware(zone):
    return [moment.replace(tzinfo=zone) for moment in MOMENTS]


AXES = {
    "int": _axis("int", [0, -5, 1000], [1, 1, 2, 7]),
    "nanoseconds": _axis(
        "nanoseconds", [1700000000000000000, 2**62 + 1], [1, 3, 10**9, 10**13]
    ),
    # what you get from an array or a column of a DataFrame
    "numpy int64": _axis(
        "numpy int64",
        [np.int64(0), np.int64(1700000000000000001)],
        [np.int64(1), np.int64(10**9)],
    ),
    # sums of these are exact
    "float": _axis("float", [0.0, -2.5, 1e6], [0.25, 1.0, 3.0]),
    # sums of these are not
    "decimal float": _axis("decimal float", [0.0, 0.3, 1e3], [0.1, 0.7]),
    # only every other whole number exists
    "large float": _axis("large float", [1e16, 2.0**53], [2.0, 6.0]),
    "Fraction": _axis(
        "Fraction",
        [Fraction(0), Fraction(-1, 3), Fraction(10**20, 7)],
        [Fraction(1, 3), Fraction(5, 7), Fraction(2)],
    ),
    "Decimal": _axis(
        "Decimal",
        [Decimal(0), Decimal("-2.5"), Decimal("1e6")],
        [Decimal("0.1"), Decimal(1), Decimal("0.3")],
    ),
    "mixed number": _axis(
        "mixed number", [Fraction(0), Fraction(-3)], [Fraction(1, 2)]
    ).map(lambda a: Axis(a.name, a.base, a.unit, _mixed_number)),
    "date": _axis(
        "date",
        [datetime.date(2020, 2, 27), datetime.date(2020, 12, 26)],
        [datetime.timedelta(days=n) for n in (1, 2, 7)],
    ),
    "naive datetime": _axis("naive datetime", MOMENTS, TIMEDELTAS),
    "utc datetime": _axis("utc datetime", _aware(UTC), TIMEDELTAS),
    "fixed offset": _axis(
        "fixed offset",
        _aware(datetime.timezone(datetime.timedelta(hours=5, minutes=45))),
        TIMEDELTAS,
    ),
    "mixed offset": _axis(
        "mixed offset", _aware(UTC), TIMEDELTAS, _mixed_offset
    ),
    # without times in the hour that is repeated when the clocks go back,
    # because Python doesn't put those in the right order
    "zone": _in_zone("America/New_York").filter(_is_ordered_by_clock),
    "America/New_York": _in_zone("America/New_York"),
    "America/Sao_Paulo": _in_zone("America/Sao_Paulo"),
    "Australia/Lord_Howe": _in_zone("Australia/Lord_Howe"),
    "Timestamp": _axis(
        "Timestamp",
        [pd.Timestamp(moment) for moment in MOMENTS],
        [pd.Timedelta(delta) for delta in TIMEDELTAS],
    ),
    "utc Timestamp": _axis(
        "utc Timestamp",
        [pd.Timestamp(moment) for moment in _aware(UTC)],
        [pd.Timedelta(delta) for delta in TIMEDELTAS],
    ),
    "zone Timestamp": _axis(
        "zone Timestamp",
        [pd.Timestamp(moment, tz=NEW_YORK) for moment in MOMENTS],
        [pd.Timedelta(delta) for delta in TIMEDELTAS],
    ),
    "nanosecond Timestamp": _axis(
        "nanosecond Timestamp",
        [pd.Timestamp(1700000000000000001), pd.Timestamp(0)],
        [pd.Timedelta(n, unit="ns") for n in (2, 7, 1001, 10**9 + 1)],
    ),
    # what you get from .values of a column of datetimes
    "datetime64": _axis(
        "datetime64",
        [np.datetime64(moment, "us") for moment in MOMENTS],
        [np.timedelta64(delta, "us") for delta in TIMEDELTAS],
    ),
    "nanosecond datetime64": _axis(
        "nanosecond datetime64",
        [np.datetime64(1700000000000000001, "ns"), np.datetime64(0, "ns")],
        [np.timedelta64(n, "ns") for n in (2, 7, 1001, 10**9 + 1)],
    ),
    "day datetime64": _axis(
        "day datetime64",
        [np.datetime64("2020-02-27"), np.datetime64("2020-12-26")],
        [np.timedelta64(n, "D") for n in (1, 2, 7)],
    ),
}

NUMBER_AXES = (
    "int",
    "nanoseconds",
    "numpy int64",
    "float",
    "decimal float",
    "large float",
    "Fraction",
    "Decimal",
    "mixed number",
)
DATETIME_AXES = (
    "naive datetime",
    "utc datetime",
    "fixed offset",
    "mixed offset",
    "zone",
)
TIMESTAMP_AXES = ("Timestamp", "utc Timestamp", "nanosecond Timestamp")
CALENDAR_AXES = DATETIME_AXES + TIMESTAMP_AXES
# not datetimes, but the methods that use the calendar take them
DATETIME64_AXES = ("datetime64", "nanosecond datetime64", "day datetime64")
ALL_AXES = NUMBER_AXES + CALENDAR_AXES + DATETIME64_AXES
# These can have times in the hour that is repeated.
ZONE_AXES = ("America/New_York", "America/Sao_Paulo", "Australia/Lord_Howe")
# These know their UTC offset, so arithmetic and order are in real time.
REAL_TIME_AXES = ("zone Timestamp",)

try:
    import pytz
except ImportError:
    pass
else:

    def _normalize(value, tick):
        return value.tzinfo.normalize(value)

    _new_york = pytz.timezone("America/New_York")
    AXES["pytz"] = _axis(
        "pytz",
        [_new_york.localize(moment) for moment in MOMENTS],
        TIMEDELTAS,
        _normalize,
    )
    REAL_TIME_AXES += ("pytz",)

# also the ones with exceptions: dates can't be used with part of a day
EVERY_AXIS = (*ALL_AXES, *ZONE_AXES, *REAL_TIME_AXES, "date")


def axes(names=ALL_AXES):
    """A family of times that can be compared with each other."""
    return st.sampled_from(names).flatmap(AXES.__getitem__)


def ticks(low=0, high=12):
    return st.integers(low, high)


def times(axis, low=0, high=12):
    return ticks(low, high).map(axis.time)


# -- values -----------------------------------------------------------------


def numbers(unknown=False, nan=False):
    """Numbers up to a million, with many ties, and UNKNOWN if `unknown`."""
    options = [
        st.integers(-2, 3),
        st.integers(-(10**6), 10**6),
        st.sampled_from([0.0, 1.0, 2.0, 0.1, -0.5]),
        st.floats(-1e6, 1e6, allow_subnormal=False),
        st.fractions(-100, 100, max_denominator=12),
    ]
    if unknown:
        options.insert(0, st.just(UNKNOWN))
    if nan:
        options.append(st.just(NAN))
    return st.one_of(options)


def numpy_numbers():
    """Numbers that wrap around when they get too large or below zero."""
    return st.one_of(
        st.integers(-(10**6), 10**6).map(np.int64),
        st.integers(-(2**31), 2**31 - 1).map(np.int32),
        st.integers(0, 255).map(np.uint8),
        st.integers(-128, 127).map(np.int8),
        st.floats(-1e6, 1e6, allow_subnormal=False).map(np.float64),
    )


def other_values():
    """Values you can't calculate with, or not even put in order. `None`
    is an ordinary value like these.
    """
    return st.one_of(
        st.none(),
        st.sampled_from(["", "a", "b", "on"]),
        st.booleans(),
        st.frozensets(st.integers(0, 2), max_size=2),
        st.integers(-1, 2),
    )


def any_values():
    return st.one_of(numbers(unknown=True, nan=True), other_values())


# -- a TimeSeries and its model ---------------------------------------------


def points(axis, values, min_size=0, max_size=8, low=0, high=12):
    """List of (time, value) in any order. Times can be repeated."""
    return st.lists(
        st.tuples(times(axis, low, high), values),
        min_size=min_size,
        max_size=max_size,
    )


def make_pair(some_points, default=UNKNOWN):
    """The TimeSeries and the Model of the same measurements."""
    ts = TimeSeries(default=default)
    for time, value in some_points:
        ts[time] = value
    some_points = [(plain(t), plain(v)) for t, v in some_points]
    return ts, Model(some_points, plain(default))


@st.composite
def pairs(draw, axis, values, defaults=None, **kwargs):
    """A (TimeSeries, Model) with values and a default from `values`."""
    some_points = draw(points(axis, values, **kwargs))
    default = draw(values if defaults is None else defaults)
    return make_pair(some_points, default)


def masks(axis, **kwargs):
    """A (TimeSeries, Model) to use as mask. Values repeat, can be `None`,
    UNKNOWN or another number than 0 and 1, and the default can be truthy.
    """
    kwargs = {"min_size": 1, "low": -3, "high": 15, **kwargs}
    values = st.sampled_from([True, False, True, None, 0, 2, 1, UNKNOWN])
    return pairs(axis, values, **kwargs)


def optional_masks(axis, **kwargs):
    return st.one_of(st.just((None, None)), masks(axis, **kwargs))


@st.composite
def windows(draw, axis, optional=False, low=-3, high=15):
    """A (start, end) with start < end, on, between or outside of the
    measurements. Either can be None if `optional`.
    """
    a = draw(ticks(low, high - 1))
    b = draw(ticks(a + 1, high))
    start, end = axis.time(a), axis.time(b)
    if optional:
        start = draw(st.sampled_from([start, None]))
        end = draw(st.sampled_from([end, None]))
    return start, end


# -- comparing --------------------------------------------------------------


def same(a, b):
    """Equal, or both NaN. `None` only equals `None`, and UNKNOWN only
    UNKNOWN.
    """
    if a is None or b is None or a is UNKNOWN or b is UNKNOWN:
        return a is b
    return bool(a == b) or (is_nan(a) and is_nan(b))


def same_items(items, expected):
    """Equal lists of tuples, where NaN equals NaN."""
    items, expected = list(items), list(expected)
    return len(items) == len(expected) and all(
        len(x) == len(y) and all(map(same, x, y))
        for x, y in zip(items, expected, strict=True)
    )


def close(got, expected, scale=0):
    """Equal apart from rounding errors relative to the largest of
    `expected` and `scale`, which is the size of what went into it.
    """
    if UNKNOWN in (got, expected) or got is None or expected is None:
        return got is expected
    if is_nan(got) or is_nan(expected):
        return is_nan(got) and is_nan(expected)
    if math.isinf(got) or math.isinf(expected):
        return bool(got == expected)
    size = max(abs(number(expected)), number(scale))
    return abs(number(got) - number(expected)) <= Fraction(RELATIVE) * size


def largest(values):
    """The scale of a list of numbers, to use in `close`."""
    known = [
        abs(plain(v))
        for v in values
        if v is not None and v is not UNKNOWN and not is_nan(v)
    ]
    return max(known, default=0)


def _merge_nan(rows):
    """Count all NaN as the same value."""
    return add_up([(NAN if is_nan(v) else v, n) for v, n in rows])


def same_histogram(histogram, rows, normalized=False, scale=None):
    """Whether a Histogram has the same time at each value as `rows`, a
    list of (value, exact time).

    The rounding error allowed is relative to the total time, which is
    much smaller than any period in the tests. Values have to be equal,
    unless there is a `scale`: then values can have a rounding error too.
    """
    total = sum(n for _, n in rows)
    if normalized and total:
        rows = [(v, n / total) for v, n in rows]
        total = 1
    difference = _merge_nan(
        [(v, number(n)) for v, n in histogram.items()]
        + [(v, -number(n)) for v, n in rows]
    )
    if scale is None:
        errors = [n for _, n in difference]
    else:
        errors = [n for v, n in difference if is_nan(v) or v is UNKNOWN]
        known = sorted(
            (v, n) for v, n in difference if not is_nan(v) and v is not UNKNOWN
        )
        previous = None
        for value, n in known:
            if previous is not None and close(value, previous, scale):
                errors[-1] += n
            else:
                errors.append(n)
            previous = value
    return all(abs(n) <= Fraction(RELATIVE) * total for n in errors)
