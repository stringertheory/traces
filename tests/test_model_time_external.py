"""Compare everything that has to do with time with the reference model.

The rules are in ``docs/semantics.rst``, the model is in
``tests/reference_model.py``.
"""

import datetime
import functools
import itertools
import math
import operator
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from traces import UNKNOWN, TimeSeries, inf, infinity, utils
from traces.timeseries import day_of_week, hour_of_day

from . import reference_model as model_of
from .reference_model import Model, add_up, exact, number, weighted_mean
from .strategies_external import (
    ALL_AXES,
    CALENDAR_AXES,
    DATETIME64_AXES,
    EVERY_AXIS,
    NEW_YORK,
    NUMBER_AXES,
    REAL_TIME_AXES,
    UNKNOWN_OPTIONS,
    UTC,
    ZONE_AXES,
    any_values,
    axes,
    close,
    largest,
    numbers,
    numpy_numbers,
    same,
    same_histogram,
    same_items,
    windows,
)
from .strategies_external import optional_masks as optional_clock_masks
from .strategies_external import pairs as clock_pairs

REFUSED = object()
UNITS = ["years", "months", "weeks", "days", "hours", "minutes", "seconds"]
# in the order of the clock, which is what iterating and looking up go by
ORDERED_AXES = [name for name in EVERY_AXIS if name not in ZONE_AXES]
# also the one in which midnight is skipped
DAY_AXES = [
    n
    for n in ORDERED_AXES
    if n in CALENDAR_AXES + REAL_TIME_AXES + DATETIME64_AXES
]
DAY_AXES.append("America/Sao_Paulo")
# short enough for every unit, to limit the number of bins
SECONDS = dict(
    zip(
        UNITS,
        [365 * 86400, 28 * 86400, 604800, 86400, 3600, 60, 1],
        strict=True,
    )
)


def real(time):
    """The same moment in UTC, if the time zone is known. Durations are
    real time, also for a zone in which the clocks change. A datetime64 is
    a Timestamp, which is a datetime to the nanosecond.
    """
    if isinstance(time, np.datetime64):
        return pd.Timestamp(time)
    if getattr(time, "tzinfo", None) is None:
        return time
    return time.astimezone(UTC)


def _with_real_times(pair):
    ts, model = pair
    if ts is None:
        return pair
    result = Model([(real(t), v) for t, v in model.points], model.default)
    # Python can't tell apart the same clock time in a repeated hour
    assume(sorted(map(real, ts._d)) == result.times())
    return ts, result


def pairs(*args, **kwargs):
    """A TimeSeries, and its model with the times in UTC."""
    return clock_pairs(*args, **kwargs).map(_with_real_times)


def optional_masks(axis):
    return optional_clock_masks(axis).map(_with_real_times)


def resolve(start, end):
    """The boundaries in UTC, where None is the beginning or end of time."""
    return (
        None if start is None else real(start),
        None if end is None else real(end),
    )


def bound(time):
    """A time from traces in UTC, and None for an infinite one."""
    return None if infinity.is_infinite(time) else real(time)


def expected_or_refused(function):
    """What the model gives, or REFUSED if it raises a ValueError: no
    answer for an infinite time, or UNKNOWN time that isn't allowed.
    """
    try:
        return function()
    except ValueError:
        return REFUSED


def is_refused(expected, function):
    """If the model refused, check that traces raises a ValueError."""
    if expected is not REFUSED:
        return False
    with pytest.raises(ValueError):
        function()
    return True


def is_backwards(function, start, end):
    """If start >= end, check that `function` raises a ValueError."""
    if None in (start, end) or start < end:
        return False
    with pytest.raises(ValueError):
        function()
    return True


def first_time(ts, start, mask=None):
    """The start of a calculation, in its own time zone."""
    if start is None:
        source = ts if mask is None else mask
        return min(source._d, key=real)
    return start


def as_seconds(duration):
    if isinstance(duration, timedelta):
        return duration.total_seconds()
    return duration


def zone_of(axis, start):
    """The zone in which the calendar goes, for calculations from start."""
    if axis.name in ("zone", *REAL_TIME_AXES):
        return NEW_YORK
    if axis.name in ZONE_AXES:
        return ZoneInfo(axis.name)
    return getattr(start, "tzinfo", None)


def show_clock(axis, start, moment):
    """What the clock says at a moment, in the time zone of `start`."""
    zone = zone_of(axis, start)
    if zone is None:
        return moment
    return moment.astimezone(zone).replace(tzinfo=None, fold=0)


def when(wall, zone, fold=0):
    """The moment in UTC at which the clock says this. If the clocks skip
    it, the first moment after that. If the clocks say it twice, `fold` is
    0 for the first time and 1 for the second.
    """
    if zone is None:
        return wall
    while True:
        moment = wall.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if moment.astimezone(zone).replace(tzinfo=None, fold=0) == wall:
            return moment
        wall = wall.replace(second=0, microsecond=0) + timedelta(minutes=1)


def floor_in_real_time(moment, unit, n_units):
    """Step back until the clock says the right time."""
    wall = model_of.floor(moment.astimezone(NEW_YORK), unit, n_units)
    result = moment.replace(microsecond=0)
    if unit != "seconds":
        result = result.replace(second=0)
    if unit == "hours":
        result = result.replace(minute=0)
    while result.astimezone(NEW_YORK).replace(tzinfo=None, fold=0) != wall:
        result -= timedelta(**{unit: 1})
    return result


def bins_of(axis, start, end, unit, n_units=1):
    """List of the (start, end) of each bin, in UTC."""
    zone = zone_of(axis, start)
    is_date = axis.name == "date"
    if is_date:
        start = datetime.datetime.combine(start, datetime.time())
        end = datetime.datetime.combine(end, datetime.time())
    start, end = real(start), real(end)
    local = start if zone is None else start.astimezone(zone)

    edges = []
    if axis.name in REAL_TIME_AXES and unit in UNITS[4:]:
        # steps of a fixed length
        start = pd.Timestamp(start).to_pydatetime(warn=False)
        edge = floor_in_real_time(start, unit, n_units)
        while edge < end:
            edges.append(edge)
            edge += timedelta(**{unit: n_units})
    else:
        # steps by the clock or the calendar
        wall = model_of.floor(local, unit, n_units)
        fold = local.fold if unit in UNITS[4:] else 0
        while (edge := when(wall, zone, fold)) < end:
            # clock times that are skipped all end up at the same moment
            if edge not in edges:
                edges.append(edge)
            wall = model_of.next_boundary(wall, unit, n_units)
    edges.append(edge)
    if is_date:
        edges = [edge.date() for edge in edges]
    return list(zip(edges, edges[1:], strict=False))  # noqa: RUF007


# -- periods and slices -----------------------------------------------------


@given(st.data())
def test_iterperiods(data):
    """The periods are the stretches between measurements, cut at start
    and end, and infinite without them.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    start, end = resolve(*window)
    compact = data.draw(st.booleans())
    if is_backwards(lambda: list(ts.iterperiods(*window)), start, end):
        return
    result = [
        (bound(a), bound(b), v)
        for a, b, v in ts.iterperiods(*window, compact=compact)
    ]
    expected = model.periods(start, end)
    if compact:
        joined = []
        for period in expected:
            if joined and same(joined[-1][2], period[2]):
                joined[-1] = (joined[-1][0], period[1], period[2])
            else:
                joined.append(period)
        expected = joined
    assert same_items(result, expected)

    # the periods with a value, which can be None or UNKNOWN
    periods = model.periods(start, end)
    constant = data.draw(st.sampled_from([v for _, _, v in periods]))
    assert same_items(
        [
            (bound(a), bound(b), v)
            for a, b, v in ts.iterperiods(*window, value=constant)
        ],
        [p for p in periods if same(p[2], constant)],
    )


@given(st.data())
def test_iter_transitions(data):
    """A transition is a measurement from start to end, with the value
    before it, and only one that changes the value unless compact=False.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    start, end = resolve(*window)
    compact = data.draw(st.booleans())
    include = {
        "include_start": data.draw(st.booleans()),
        "include_end": data.draw(st.booleans()),
    }
    if is_backwards(lambda: list(ts.iter_transitions(*window)), start, end):
        return
    result = [
        (real(t), v0, v1)
        for t, v0, v1 in ts.iter_transitions(
            *window, compact=compact, **include
        )
    ]
    expected = model.transitions(start, end, compact, **include)
    if not compact:
        # every measurement, as n_points counts them
        assert len(result) == ts.n_points(*window, **include)
    assert len(result) == len(expected)
    for (t, *values), (t_, *values_) in zip(result, expected, strict=True):
        assert t == t_
        assert all(map(same, values, values_))


@pytest.mark.parametrize(
    ("name", "compare"),
    [("rising_edges", operator.lt), ("falling_edges", operator.gt)],
)
@given(data=st.data())
def test_edges(data, name, compare):
    """An edge is a transition in which the value goes up (or down). One
    to or from UNKNOWN isn't, and values that can't be compared raise.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    start, end = resolve(*window)
    include = {
        "include_start": data.draw(st.booleans()),
        "include_end": data.draw(st.booleans()),
    }
    edges = functools.partial(getattr(ts, name), **include)
    if is_backwards(lambda: list(edges(*window)), start, end):
        return
    expected = []
    for t, v0, v1 in model.transitions(start, end, **include):
        if UNKNOWN in (v0, v1):
            continue
        try:
            if compare(v0, v1):
                expected.append((t, v0, v1))
        except TypeError:
            with pytest.raises(TypeError, match=name):
                list(edges(*window))
            return
    result = [(real(t), v0, v1) for t, v0, v1 in edges(*window)]
    assert len(result) == len(expected)
    for (t, *values), (t_, *values_) in zip(result, expected, strict=True):
        assert t == t_
        assert all(map(same, values, values_))


@given(st.data())
def test_slice(data):
    """A slice has measurements at start, at end and the ones in between,
    with the value of the original.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    start, end = data.draw(windows(axis))
    before = ts.items()
    result = ts.slice(start, end)
    items = [(real(t), v) for t, v in result]
    start, end = real(start), real(end)
    expected = [
        (t, model.at(t))
        for t in [start, *(t for t in model.times() if start < t < end), end]
    ]
    assert same_items(items, expected)
    assert same(result.default, ts.default)
    assert same_items(ts.items(), before)


@pytest.mark.parametrize("ends", [(3, 3), (4, 3)])
@pytest.mark.parametrize(
    "call",
    [
        lambda ts, a, b: list(ts.iterperiods(a, b)),
        lambda ts, a, b: ts.slice(a, b),
        lambda ts, a, b: ts.sample(1, a, b),
        lambda ts, a, b: ts.moving_average(1, start=a, end=b),
        lambda ts, a, b: ts.distribution(a, b),
        lambda ts, a, b: ts.mean(a, b),
        lambda ts, a, b: ts.n_points(a, b),
    ],
)
def test_start_not_before_end(call, ends):
    """A window that is empty or backwards is refused."""
    with pytest.raises(ValueError):
        call(TimeSeries({0: 1, 9: 2}), *ends)


# -- distribution and mean --------------------------------------------------


@given(st.data())
def test_distribution(data):
    """The distribution has the time spent at each value where the mask is
    truthy, or the fraction of the time. Without start or end the time is
    infinite, so there is no answer unless the mask makes it finite. Time
    at which the value or the mask is UNKNOWN is refused, left out or
    counted as UNKNOWN.
    """
    axis = data.draw(axes(EVERY_AXIS))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    start, end = resolve(*window)

    def calculate():
        return ts.distribution(*window, mask=mask, unknown=unknown)

    if is_backwards(calculate, start, end):
        return
    expected = expected_or_refused(
        lambda: model.distribution(start, end, mask_model, unknown=unknown)
    )
    if is_refused(expected, calculate):
        return
    assert same_histogram(calculate(), expected)
    assert same_histogram(calculate().normalized(), expected, normalized=True)


@given(st.data())
def test_mean(data):
    """The mean is weighted by time, also with linear interpolation, where
    each period counts at its average. It's UNKNOWN if part of the time
    is and that's asked for, or if no time is left.
    """
    axis = data.draw(axes(EVERY_AXIS))
    ts, model = data.draw(pairs(axis, numbers(unknown=True, nan=True)))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    linear = axis.name in ORDERED_AXES and data.draw(st.booleans())
    interpolate = "linear" if linear else "previous"
    start, end = resolve(*window)

    def calculate():
        return ts.mean(
            *window, mask=mask, interpolate=interpolate, unknown=unknown
        )

    if is_backwards(calculate, start, end):
        return
    weights = expected_or_refused(
        lambda: model.weights(start, end, mask_model, linear, unknown)
    )
    if is_refused(weights, calculate):
        return
    scale = largest([ts.default, *ts._d.values()])
    assert close(calculate(), weighted_mean(weights), scale)


@given(st.data())
def test_all_and_any(data):
    """Whether the value is truthy at all or some times, where UNKNOWN only
    matters if the answer depends on it.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    include_end = data.draw(st.booleans())
    start, end = resolve(*window)
    for name in ("all", "any"):

        def calculate(name=name):
            return getattr(ts, name)(
                *window, unknown=unknown, mask=mask, include_end=include_end
            )

        if is_backwards(calculate, start, end):
            return
        expected = expected_or_refused(
            lambda name=name: getattr(model, name)(
                start, end, unknown, mask=mask_model, include_end=include_end
            )
        )
        if not is_refused(expected, calculate):
            assert calculate() is expected


@given(st.data())
def test_equals_with_a_mask(data):
    """Two series are equal where the mask is truthy if they have the same
    value at every time in those stretches; a mask that's UNKNOWN raises.
    """
    axis = data.draw(axes(ORDERED_AXES))
    a, a_model = data.draw(pairs(axis, st.sampled_from([0, 1, UNKNOWN])))
    b, b_model = data.draw(pairs(axis, st.sampled_from([0, 1, UNKNOWN])))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    include_end = data.draw(st.booleans())
    start, end = resolve(*window)

    def value(model, time):
        return model.default if time is None else model.at(time)

    def expected():
        for s0, s1 in a_model.known_stretches(start, end, mask_model):
            times = {s0} | {
                t
                for m in (a_model, b_model)
                for t in m.times()
                if (s0 is None or t > s0) and (s1 is None or t < s1)
            }
            if include_end and s1 is not None:
                times.add(s1)
            if not all(
                same(value(a_model, t), value(b_model, t)) for t in times
            ):
                return False
        return True

    options = {"mask": mask, "include_end": include_end}
    result = expected_or_refused(expected)
    if is_refused(result, lambda: a.equals(b, *window, **options)):
        return
    assert a.equals(b, *window, **options) is result
    assert b.equals(a, *window, **options) is result


@given(st.data())
def test_measured_span(data):
    """From the first to the last measurement in real time, which gives
    reductions a finite range. A series without measurements has none.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, numbers()))
    if not model.points:
        with pytest.raises(ValueError):
            ts.measured_span()
        return
    span = ts.measured_span()
    assert set(span) == {"start", "end"}
    times = [real(t) for t in model.times()]
    assert real(span["start"]) == min(times)
    assert real(span["end"]) == max(times)
    if span["start"] != span["end"]:
        assert same(ts.mean(**span), ts.mean(span["start"], span["end"]))


@given(st.data())
def test_unknown_intervals_and_is_known(data):
    """Where the value is UNKNOWN, and a series of whether it's known.
    With a mask, only where it's truthy; a mask that's UNKNOWN raises.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, numbers(unknown=True)))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    start, end = resolve(*window)
    expected = expected_or_refused(
        lambda: model.unknown_intervals(start, end, mask_model)
    )
    if is_refused(expected, lambda: ts.unknown_intervals(*window, mask=mask)):
        return
    result = ts.unknown_intervals(*window, mask=mask)
    assert [(bound(a), bound(b)) for a, b in result] == expected
    known = ts.is_known()
    assert known.default is (model.default is not UNKNOWN)
    assert [v for _, v in known] == [v is not UNKNOWN for _, v in model.points]


@given(st.data())
def test_numpy_values(data):
    """Numbers from an array don't wrap around, as they do in numpy when
    they get too large for their type.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, numpy_numbers(), defaults=numbers()))
    start, end = data.draw(windows(axis))
    scale = largest([ts.default, *ts._d.values()])
    expected = model.mean(real(start), real(end))
    assert close(ts.mean(start, end), expected, scale)
    distribution = ts.distribution(start, end)
    assert close(distribution.mean(), expected, scale)
    assert close(
        ts.mean(start, end, interpolate="linear"),
        weighted_mean(model.weights(real(start), real(end), linear=True)),
        scale,
    )

    period = real(end) - real(start)
    assert close(
        ts.moving_average(period, None, start, end, "left")[0][1],
        expected,
        scale,
    )
    if axis.name in CALENDAR_AXES and axis.name != "mixed offset":
        check_intervals(
            lambda: ts.sample_interval(period, start, end),
            model,
            [real(start), real(end)],
            "mean",
            "raise",
            scale,
        )


@given(st.data())
def test_large_integers_give_the_same_as_small_ones(data):
    """The mean and distribution don't change if the times are shifted."""
    shift = data.draw(st.sampled_from([10**18, 1700000000000000001, -(2**63)]))
    axis = data.draw(axes(["int"]))
    ts, _ = data.draw(pairs(axis, numbers(), defaults=numbers(), min_size=1))
    start, end = data.draw(windows(axis))
    shifted = ts.shift(shift)
    window = start + shift, end + shift
    assert shifted.mean(*window) == ts.mean(start, end)
    assert shifted.distribution(*window) == ts.distribution(start, end)
    for placement in ("left", "center", "right"):
        assert [
            (t - shift, v)
            for t, v in shifted.moving_average(1, 3, *window, placement)
        ] == ts.moving_average(1, 3, start, end, placement)


# -- counting points --------------------------------------------------------


@given(st.data())
def test_n_points(data):
    """Each measurement in the masked time counts once. The ends of a
    stretch count if asked for. Without start and end, that's all time.
    """
    axis = data.draw(axes(ORDERED_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    include = {
        "include_start": data.draw(st.booleans()),
        "include_end": data.draw(st.booleans()),
    }
    start, end = resolve(*window)

    def calculate():
        return ts.n_points(*window, mask=mask, **include)

    if is_backwards(calculate, start, end):
        return
    expected = expected_or_refused(
        lambda: model.n_points(start, end, mask_model, **include)
    )
    if is_refused(expected, calculate):
        return
    assert calculate() == expected


# -- sampling ---------------------------------------------------------------


@st.composite
def sampling(draw, axis, start, end, high=9):
    """A period that fits at least once between start and end, sometimes as
    a number of seconds instead of a timedelta.
    """
    period = axis.duration(draw(st.integers(1, high)))
    assume(period <= end - start)
    if isinstance(period, timedelta) and draw(st.booleans()):
        assume(timedelta(seconds=as_seconds(period)) == period)
        return as_seconds(period), period
    return period, period


@given(st.data())
def test_sample(data):
    """There is a sample at start + k * period, up to and including end,
    starting again in each stretch of the mask. That needs a finite time.
    Linear samples are on the line between two measurements.
    """
    axis = data.draw(axes(EVERY_AXIS))
    ts, model = data.draw(pairs(axis, numbers(unknown=True)))
    window = data.draw(windows(axis, optional=True))
    mask, mask_model = data.draw(optional_masks(axis))
    linear = mask is None and data.draw(st.booleans())
    start, end = resolve(*window)
    if is_backwards(lambda: ts.sample(axis.unit, *window), start, end):
        return
    stretches = expected_or_refused(
        lambda: model.known_stretches(start, end, mask_model)
    )
    if stretches is not REFUSED and any(
        None in stretch for stretch in stretches
    ):
        stretches = REFUSED
    if is_refused(stretches, lambda: ts.sample(axis.unit, *window, mask=mask)):
        return
    assume(stretches)
    argument, period = data.draw(
        sampling(axis, stretches[0][0], stretches[-1][1])
    )
    times = model.sample_times(period, start, end, mask_model)
    interpolate = "linear" if linear else "previous"
    result = ts.sample(argument, *window, mask=mask, interpolate=interpolate)
    assert [real(t) for t, _ in result] == times
    # leaving out the sample at exactly start or end, and no other
    for include_start, include_end in [(False, True), (True, False)]:
        fewer = ts.sample(
            argument,
            *window,
            mask=mask,
            interpolate=interpolate,
            include_start=include_start,
            include_end=include_end,
        )
        assert [(real(t), v) for t, v in fewer] == [
            (real(t), v)
            for t, v in result
            if (include_start or real(t) != start)
            and (include_end or real(t) != end)
        ]
    scale = largest([ts.default, *ts._d.values()])
    for t, (_, value) in zip(times, result, strict=True):
        expected = model.linear_at(t) if linear else model.at(t)
        assert close(value, expected, scale)


@given(st.data(), st.floats(0.01, 1e6))
def test_sample_by_seconds(data, seconds):
    """Any number of seconds works for datetimes. Rounding to microseconds
    doesn't add up.
    """
    names = set(
        CALENDAR_AXES + ZONE_AXES + REAL_TIME_AXES + DATETIME64_AXES
    ) - {"nanosecond Timestamp"}
    axis = data.draw(axes(sorted(names)))
    ts, model = data.draw(pairs(axis, any_values()))
    start, end = data.draw(windows(axis))
    window = start, end
    start, end = real(start), real(end)
    length = exact(end - start)
    assume(seconds <= length < 200 * seconds)

    def step(k):
        if axis.name in DATETIME64_AXES:
            # to the nanosecond
            nanoseconds = round(Fraction(k * seconds) * 10**9)
            return pd.Timedelta(nanoseconds, unit="ns")
        return timedelta(seconds=k * seconds)

    expected = []
    k = 0
    while start + step(k) <= end:
        time = start + step(k)
        expected.append((time, model.at(time)))
        k += 1
    result = ts.sample(seconds, *window)
    assert same_items([(real(t), v) for t, v in result], expected)


def test_sample_float_times_by_a_fraction():
    """Rounding errors don't add up, whatever the type of the period."""
    ts = TimeSeries({0.7: 1, 2.7: 2})
    assert ts.sample(Fraction(1, 10), 0.7, 2.7)[-1] == (2.7, 2)


def test_sample_just_before_the_end():
    """0.7 + 2 * 0.1 is less than 0.9 by rounding, but it's the end."""
    assert TimeSeries({0.7: 1, 0.9: 5}).sample(0.1, 0.7, 0.9)[-1] == (0.9, 5)


def exact_model(model):
    """The same model with exact times, if they are numbers."""
    return Model([(number(t), v) for t, v in model.points], model.default)


@given(st.data())
def test_moving_average(data):
    """The mean over a window that is around, after or before the times of
    the samples.
    """
    axis = data.draw(axes(EVERY_AXIS))
    # rounding errors move the ends of the window a tiny bit, and then
    # UNKNOWN can become the value on the other side
    unknown_values = axis.name != "decimal float"
    ts, model = data.draw(
        pairs(axis, numbers(unknown=unknown_values, nan=unknown_values))
    )
    start, end = data.draw(windows(axis))
    real_start, real_end = real(start), real(end)
    argument, period = data.draw(sampling(axis, real_start, real_end))
    size = data.draw(st.none() | st.integers(1, 8))
    width = period if size is None else axis.duration(size)
    placement = data.draw(st.sampled_from(["left", "center", "right"]))
    if placement == "center" and isinstance(width, timedelta):
        assume(width / 2 * 2 == width)
        assume(axis.name != "date" or width.days % 2 == 0)
    if placement == "center" and axis.name in DATETIME64_AXES:
        # half a nanosecond is rounded
        assume(pd.Timedelta(width).value % 2 == 0)
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    linear = data.draw(st.booleans())

    def calculate():
        return ts.moving_average(
            argument,
            None if size is None else width,
            start,
            end,
            placement=placement,
            interpolate="linear" if linear else "previous",
            unknown=unknown,
        )

    times = model.sample_times(period, real_start, real_end)
    exact_times, exact_width, exact = times, width, model
    if axis.name in NUMBER_AXES:
        exact = exact_model(model)
        exact_times = [number(t) for t in times]
        exact_width = number(width)
    if axis.name in DATETIME64_AXES:
        # numpy rounds half of a timedelta64 to its unit
        exact_width = pd.Timedelta(width)
    offset = {
        "left": 0 * exact_width,
        "center": exact_width / 2,
        "right": exact_width,
    }
    expected = expected_or_refused(
        lambda: [
            exact.mean(
                t - offset[placement],
                t - offset[placement] + exact_width,
                linear=linear,
                unknown=unknown,
            )
            for t in exact_times
        ]
    )
    if is_refused(expected, calculate):
        return
    result = calculate()
    assert [real(t) for t, _ in result] == times
    scale = largest([ts.default, *ts._d.values()])
    for (_, value), mean in zip(result, expected, strict=True):
        assert close(value, mean, scale)
    # leaving out the result at exactly start or end, and no other
    without_ends = ts.moving_average(
        argument,
        None if size is None else width,
        start,
        end,
        placement=placement,
        interpolate="linear" if linear else "previous",
        unknown=unknown,
        include_start=False,
        include_end=False,
    )
    assert [real(t) for t, _ in without_ends] == [
        real(t) for t, _ in result if real(t) not in (real_start, real_end)
    ]


def test_moving_average_of_large_floats():
    """The window is [1e16 - 1, 1e16 + 1), half of it before the first
    measurement.
    """
    ts = TimeSeries({1e16: 10, 1e16 + 2: 0}, default=0)
    assert ts.moving_average(2, start=1e16, end=1e16 + 2)[0] == (1e16, 5)


FIRST = datetime.datetime(2020, 11, 1, 1, 50, tzinfo=NEW_YORK)
SECOND = datetime.datetime(2020, 11, 1, 1, 10, tzinfo=NEW_YORK, fold=1)


@pytest.mark.parametrize("method", ["moving_average", "sample_interval"])
def test_from_one_repeated_hour_to_the_next(method):
    """There are 20 minutes from 1:50 to the second 1:10."""
    ts = TimeSeries({FIRST: 1, SECOND: 1}, default=1)
    result = getattr(ts, method)(600, start=FIRST, end=SECOND)
    assert len(result) == {"moving_average": 3, "sample_interval": 2}[method]


def test_hour_of_day_in_the_repeated_hour():
    """All of these 20 minutes are in hour 1."""
    ts = TimeSeries({FIRST: 1, SECOND: 1})
    result = dict(ts.distribution_by_hour_of_day(**ts.measured_span()))
    assert dict(result[1].items()) == {1: 20 * 60}


def test_real_time_without_measurements():
    """A series with only a default is in real time too."""
    day = datetime.datetime(2020, 3, 8, tzinfo=NEW_YORK)
    window = day, day + timedelta(days=1)
    ts = TimeSeries(default=1)
    distribution = ts.distribution(*window)
    assert distribution.total() == 23 * 3600
    assert len(ts.sample(3600, *window)) == 24


def test_bin_time_zone_with_an_end_and_a_mask():
    """The bins are in the time zone of the start."""
    day = timedelta(days=1)
    start = datetime.datetime(2020, 1, 1)
    mask = TimeSeries({start.replace(tzinfo=UTC): 1}, default=1)
    start = start.replace(tzinfo=NEW_YORK)
    ts = TimeSeries({start: 1, start + day: 2})
    assert list(ts.bin("days", start=start, end=start + day, mask=mask)) == [
        start
    ]


def expected_intervals(model, index, operation, unknown):
    """What `sample_interval` gives for the intervals between the times of
    `index`, which raises Unknown if a value is UNKNOWN and that's not
    allowed.
    """
    result = []
    for t0, t1 in zip(index, index[1:], strict=False):  # noqa: RUF007
        weights = [
            (v, n) for v, n in model.weights(t0, t1, unknown=unknown) if n
        ]
        if model_of.is_unknown(weights):
            result.append(UNKNOWN)
        elif operation == "mean":
            result.append(weighted_mean(weights))
        else:
            function = {"max": max, "min": min}[operation]
            result.append(function(v for v, _ in weights))
    return result


def check_intervals(calculate, model, index, operation, unknown, scale):
    """Compare the result of `sample_interval` for the times `index`."""
    expected = expected_or_refused(
        lambda: expected_intervals(model, index, operation, unknown)
    )
    if is_refused(expected, calculate):
        return
    result = calculate()
    assert [real(t) for t in result.index] == index[:-1]
    for value, mean in zip(result, expected, strict=True):
        assert close(value, mean, scale)


@given(st.data())
def test_sample_interval(data):
    """The mean, largest or smallest value in each whole period."""
    axis = data.draw(
        axes(CALENDAR_AXES + ZONE_AXES + REAL_TIME_AXES + DATETIME64_AXES)
    )
    ts, model = data.draw(pairs(axis, numbers(unknown=True)))
    window = data.draw(windows(axis))
    start, end = resolve(*window)
    argument, period = data.draw(sampling(axis, start, end))
    operation = data.draw(st.sampled_from(["mean", "max", "min"]))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    scale = largest([ts.default, *ts._d.values()])
    index = model.sample_times(period, start, end)
    check_intervals(
        lambda: ts.sample_interval(
            argument, *window, operation=operation, unknown=unknown
        ),
        model,
        index,
        operation,
        unknown,
        scale,
    )


@given(st.data())
def test_sample_interval_with_index(data):
    """The same for the intervals between the times of an index."""
    axis = data.draw(
        axes(CALENDAR_AXES + ZONE_AXES + REAL_TIME_AXES + DATETIME64_AXES)
    )
    ts, model = data.draw(pairs(axis, numbers(unknown=True)))
    ticks = data.draw(
        st.lists(st.integers(-3, 15), min_size=2, max_size=6, unique=True)
    )
    index = [real(axis.time(tick)) for tick in sorted(ticks)]
    given_index = pd.DatetimeIndex(index)
    if index[0].tzinfo is not None:
        zone = data.draw(st.sampled_from([UTC, zone_of(axis, index[0])]))
        given_index = given_index.tz_convert(zone)
    operation = data.draw(st.sampled_from(["mean", "max", "min"]))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    scale = largest([ts.default, *ts._d.values()])
    check_intervals(
        lambda: ts.sample_interval(
            idx=given_index, operation=operation, unknown=unknown
        ),
        model,
        index,
        operation,
        unknown,
        scale,
    )


def test_sample_interval_with_different_offsets():
    """Times can have different UTC offsets, like everywhere else."""
    utc = UTC
    start = datetime.datetime(2020, 1, 1, tzinfo=utc)
    end = (start + timedelta(hours=2)).astimezone(NEW_YORK)
    ts = TimeSeries({start: 1, end: 2})
    assert ts.sample_interval(3600, start, end).tolist() == [1, 1]


# -- bins -------------------------------------------------------------------


# the counts of each unit that divide the next larger one evenly
EVEN_COUNTS = {
    "years": range(1, 9),
    "months": (1, 2, 3, 4, 6, 12),
    "weeks": (1,),
    "days": (1,),
    "hours": (1, 2, 3, 4, 6, 8, 12, 24),
    "minutes": (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60),
    "seconds": (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60),
}


@st.composite
def bin_sizes(draw, axis, start, end, limit=30):
    """A (unit, n_units) that gives only a few bins."""
    seconds = exact(real(end) - real(start))
    units = UNITS[:4] if axis.name == "date" else UNITS
    units = [u for u in units if seconds / SECONDS[u] < 8 * limit]
    unit = draw(st.sampled_from(units))
    n_units = draw(st.sampled_from(EVEN_COUNTS[unit]))
    assume(seconds / SECONDS[unit] / n_units < limit)
    return unit, n_units


def as_text(size):
    """The bin size as `bin` takes it, like "6 hours"."""
    unit, n_units = size
    return f"{n_units} {unit}"


def expected_bins(model, bins, start, end, mask, unknown):
    """The (value, time) rows of the distribution in each of `bins`."""
    return [
        model.weights(max(start, b0), min(end, b1), mask, unknown=unknown)
        for b0, b1 in bins
    ]


def check_bins(axis, calculate, model, window, mask, size, unknown):
    """Compare the result of `bin`."""
    start, end = window
    bins = bins_of(axis, start, end, *size)
    check_bins_in(axis, calculate, model, window, mask, bins, unknown)


def check_bins_in(
    axis, calculate, model, window, mask, bins, unknown, keys=None
):
    """Compare the result of `bin` with these (start, end) bins, and with
    `keys` as the starts if given.
    """
    start, end = window
    expected = expected_or_refused(
        lambda: expected_bins(
            model, bins, real(start), real(end), mask, unknown
        )
    )
    if is_refused(expected, calculate):
        return
    result = calculate()
    assert [real(b) for b in result] == [b0 for b0, _ in bins]
    if keys is not None:
        assert list(result) == keys
    # still in the time zone of `start`, if bin worked out the edges
    for b0 in result if keys is None else ():
        if getattr(b0, "tzinfo", None) is not None:
            clock = b0.replace(tzinfo=None, fold=0)
            assert clock == show_clock(axis, start, real(b0))
    for value, rows in zip(result.values(), expected, strict=True):
        assert same_histogram(value, add_up(rows))


BIN_AXES = (
    *CALENDAR_AXES,
    *ZONE_AXES,
    *REAL_TIME_AXES,
    *DATETIME64_AXES,
    "date",
)


@given(st.data())
def test_bin(data):
    """Bins of equal length from the floor of start, that count only the
    time between start and end where the mask is truthy.
    """
    axis = data.draw(axes(BIN_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    # equal by the clock counts as no time at all
    assume(window[0] != window[1])
    size = data.draw(bin_sizes(axis, *window))
    check_bins(
        axis,
        lambda: ts.bin(
            as_text(size),
            *window,
            mask=mask,
            unknown=unknown,
        ),
        model,
        window,
        mask_model,
        size,
        unknown,
    )
    if mask is None:
        return
    # without a window, the bins go from where the mask first counts to
    # where it last does
    # in the time zone of the mask, which the model doesn't keep
    stretches = [
        (t0, t1)
        for t0, t1, value in mask.iterperiods()
        if value is UNKNOWN or value
    ]
    if not stretches:
        assert len(ts.bin(as_text(size), mask=mask)) == 0
        return
    first, last = stretches[0][0], stretches[-1][1]
    if any(t is None or infinity.is_infinite(t) for t in (first, last)):
        with pytest.raises(ValueError, match="infinite"):
            ts.bin(as_text(size), mask=mask, unknown=unknown)
        return
    options = {"mask": mask, "unknown": unknown}
    try:
        expected = ts.bin(as_text(size), first, last, **options)
    except ValueError:
        with pytest.raises(ValueError):
            ts.bin(as_text(size), **options)
        return
    assert same_bins(ts.bin(as_text(size), **options), expected)


def same_bins(a, b):
    return list(a) == list(b) and all(
        same(x, y) or x == y
        for x, y in zip(a.values(), b.values(), strict=True)
    )


@given(st.data())
def test_bin_of_no_time(data):
    """There are no bins if start and end are equal."""
    axis = data.draw(axes(BIN_AXES))
    ts, _ = data.draw(pairs(axis, numbers()))
    time = axis.time(data.draw(st.integers(-3, 15)))
    assert list(ts.bin("days", start=time, end=time)) == []


@given(st.data())
def test_bin_of_numbers(data):
    """For number times, bins of a width are at whole multiples of it."""
    axis = data.draw(axes(NUMBER_AXES))
    ts, model = data.draw(pairs(axis, any_values()))
    start, end = data.draw(windows(axis))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    width = axis.duration(data.draw(st.integers(1, 5)))

    def calculate():
        return ts.bin(width, start, end, mask=mask, unknown=unknown)

    try:
        starts = list(calculate())
    except ValueError:
        # only to find what the model expects for any bins
        edges = [start, end]
    else:
        # the bins are the multiples of the width that start and end are in
        k = round(exact(starts[0]) / exact(width))
        assert starts == [(k + i) * width for i in range(len(starts))]
        edges = [*starts, (k + len(starts)) * width]
        assert edges[0] <= start < edges[1]
        assert edges[-2] < end <= edges[-1]
    bins = list(itertools.pairwise(edges))
    check_bins_in(
        axis,
        calculate,
        model,
        (start, end),
        mask_model,
        bins,
        unknown,
    )


@given(st.data())
def test_bin_with_edges(data):
    """Bins from each of the edges to the next, which give start and end."""
    axis = data.draw(axes([*BIN_AXES, *NUMBER_AXES]))
    ts, model = data.draw(pairs(axis, any_values()))
    ticks_ = data.draw(st.sets(st.integers(-3, 15), min_size=2, max_size=6))
    edges = [axis.time(t) for t in sorted(ticks_)]
    # equal by the clock counts as no time at all
    assume(all(real(a) < real(b) for a, b in itertools.pairwise(edges)))
    mask, mask_model = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    if len(set(edges[:-1])) < len(edges) - 1:
        # the same by the clock, in the hour that is repeated
        with pytest.raises(ValueError, match="same time by the clock"):
            ts.bin(edges)
        return
    bins = [(real(a), real(b)) for a, b in itertools.pairwise(edges)]
    check_bins_in(
        axis,
        lambda: ts.bin(edges, mask=mask, unknown=unknown),
        model,
        (edges[0], edges[-1]),
        mask_model,
        bins,
        unknown,
        keys=edges[:-1],
    )


# -- hour of the day and day of the week ------------------------------------


@pytest.mark.parametrize("by", ["hour_of_day", "day_of_week"])
@given(data=st.data())
def test_distribution_by_hour_of_day_and_day_of_week(by, data):
    """For each hour of the day or day of the week, the distribution of
    the time when the clock shows that hour, or on that day.
    """
    is_hour = by == "hour_of_day"
    axis = data.draw(axes(DAY_AXES if is_hour else [*DAY_AXES, "date"]))
    ts, model = data.draw(pairs(axis, any_values()))
    window = data.draw(windows(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    start, end = resolve(*window)
    assume(exact(end - start) < 20 * 86400)
    last_one = 23 if is_hour else 6
    first = data.draw(st.integers(0, last_one))
    last = data.draw(st.integers(first, last_one))

    def calculate():
        method = getattr(ts, f"distribution_by_{by}")
        return method(first, last, *window, unknown=unknown)

    def expected():
        rows = {key: [] for key in range(last_one + 1)}
        unit = "hours" if is_hour else "days"
        for t0, t1 in bins_of(axis, window[0], end, unit):
            clock = show_clock(axis, window[0], t0)
            key = clock.hour if is_hour else clock.weekday()
            rows[key] += model.weights(
                max(t0, start), min(t1, end), unknown="propagate"
            )
        for key in range(first, last + 1):
            if any(v is UNKNOWN for v, n in rows[key] if n):
                if unknown == "raise":
                    raise model_of.Unknown
                if unknown == "exclude":
                    rows[key] = [
                        (v, n) for v, n in rows[key] if v is not UNKNOWN
                    ]
        return rows

    rows = expected_or_refused(expected)
    if is_refused(rows, calculate):
        return
    result = calculate()
    assert [key for key, _ in result] == list(range(first, last + 1))
    for key, histogram in result:
        assert same_histogram(histogram, rows[key])


def test_pytz_hour_that_is_skipped():
    """On this day the clock goes from 1:59 to 3:00."""
    pytz = pytest.importorskip("pytz")
    zone = pytz.timezone("America/New_York")
    start = zone.localize(datetime.datetime(2020, 3, 8))
    ts = TimeSeries({start: 1, start + timedelta(hours=4): 0})
    hours = [
        h for h, x in ts.distribution_by_hour_of_day(**ts.measured_span()) if x
    ]
    assert hours == [0, 1, 3, 4]


def test_pytz_floor_when_midnight_is_skipped():
    """In 2018 this day started at 1:00 in Sao Paulo."""
    pytz = pytest.importorskip("pytz")
    zone = pytz.timezone("America/Sao_Paulo")
    noon = zone.localize(datetime.datetime(2018, 11, 4, 12))
    expected = zone.localize(datetime.datetime(2018, 11, 4, 1))
    assert utils.datetime_floor(noon) == expected


def test_day_of_week_after_a_skipped_midnight():
    """Later days start at midnight, also if the first one didn't."""
    zone = ZoneInfo("America/Sao_Paulo")
    start = datetime.datetime(2018, 11, 4, 12, tzinfo=zone)
    end = datetime.datetime(2018, 11, 12, 12, tzinfo=zone)
    sundays = day_of_week(start, end, "sunday")
    assert sundays[datetime.datetime(2018, 11, 11, 0, 30, tzinfo=zone)]
    assert not sundays[datetime.datetime(2018, 11, 12, 0, 30, tzinfo=zone)]


def test_bin_days_when_the_first_midnight_is_skipped():
    """The next day starts at midnight again."""
    noon = pd.Timestamp("2018-11-04 12:00", tz="America/Sao_Paulo")
    ts = TimeSeries({noon: 1, noon + timedelta(days=1): 0})
    assert [str(t) for t in ts.bin("days", **ts.measured_span())] == [
        "2018-11-04 01:00:00-02:00",
        "2018-11-05 00:00:00-02:00",
    ]


DAY_NAMES = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]


@given(st.data())
def test_hour_of_day_and_day_of_week(data):
    """These masks are True at the times on that hour or day, and False
    from the end.
    """
    axis = data.draw(
        axes([n for n in BIN_AXES if n in ORDERED_AXES and n != "date"])
    )
    start, end = data.draw(windows(axis))
    hour = data.draw(st.integers(0, 23))
    day = data.draw(st.integers(0, 6))
    name = data.draw(st.sampled_from([day, DAY_NAMES[day]]))
    hours = hour_of_day(start, end, hour)
    days = day_of_week(start, end, name)
    for mask in (hours, days):
        assert (mask.first_key(), mask.last_key()) == (start, end)
        assert mask[end] is False
        assert mask.default is False
    # the clock and the day are the ones in the time zone of `start`
    for tick in range(-3, 16):
        t = axis.time(tick)
        if start <= t < end:
            local = show_clock(axis, start, real(t))
            assert hours[t] is (local.hour == hour)
            assert days[t] is (local.weekday() == day)


# -- small functions --------------------------------------------------------


@given(st.data())
def test_scaled_time_and_linear_interpolate(data):
    """The share of the way from t0 to t1, and the value at that share."""
    axis = data.draw(axes(EVERY_AXIS))
    t0, t1 = data.draw(windows(axis))
    t = axis.time(data.draw(st.integers(-3, 15)))
    share = TimeSeries.scaled_time(t0, t1, t)
    t0, t1, t = real(t0), real(t1), real(t)
    assert close(share, exact(t - t0) / exact(t1 - t0), 1)

    v0, v1 = data.draw(numbers()), data.draw(numbers())
    s = data.draw(st.fractions(0, 1, max_denominator=50))
    s = data.draw(st.sampled_from([s, float(s)]))
    value = TimeSeries.linear_interpolate(v0, v1, s)
    expected = number(v0) * (1 - number(s)) + number(v1) * number(s)
    assert close(value, expected, largest([v0, v1]))


@given(st.data())
def test_duration_to_number(data):
    """Numbers stay the same, other durations are in seconds."""
    axis = data.draw(axes(EVERY_AXIS))
    t0, t1 = data.draw(windows(axis))
    duration = t1 - t0
    result = utils.duration_to_number(duration)
    if isinstance(duration, Decimal):
        assert result == Fraction(duration)
    elif is_timedelta(duration):
        assert close(result, exact(duration))
    else:
        assert result == duration
    assert close(utils.duration_to_number(t0 - t1), -exact(duration))


def test_duration_to_number_refuses():
    """Infinity, unknown types and unknown units are errors."""
    for infinite in (inf, -inf):
        with pytest.raises(ValueError):
            utils.duration_to_number(infinite)
    with pytest.raises(TypeError):
        utils.duration_to_number("1")
    with pytest.raises(NotImplementedError):
        utils.duration_to_number(timedelta(1), units="hours")


@given(st.data())
def test_time_midpoint(data):
    """The middle of two times, exact unless the times can't hold it."""
    axis = data.draw(axes(ALL_AXES + ZONE_AXES + REAL_TIME_AXES))
    t0, t1 = data.draw(windows(axis))
    middle = utils.time_midpoint(t0, t1)
    t0, t1, middle = real(t0), real(t1), real(middle)
    assert t0 <= middle <= t1
    if is_timedelta(t1 - t0):
        # half a microsecond (or nanosecond) is rounded
        step = Fraction(1, 10**6)
        if isinstance(t0, pd.Timestamp | np.datetime64):
            step = Fraction(1, 10**9)
        difference = exact(middle - t0) - exact(t1 - t0) / 2
        assert abs(difference) <= step / 2
    elif axis.name in ("decimal float", "large float"):
        # the nearest float to the middle, or the one next to it
        expected = (number(t0) + number(t1)) / 2
        assert abs(number(middle) - expected) <= math.ulp(t1)
    else:
        assert middle == (number(t0) + number(t1)) / 2


def is_timedelta(duration):
    """A timedelta, or a numpy timedelta64."""
    kind = getattr(getattr(duration, "dtype", None), "kind", None)
    return isinstance(duration, timedelta) or kind == "m"


# -- calendar ---------------------------------------------------------------


@st.composite
def moments(draw):
    """An (axis, time), where the time can be far from the others."""
    names = CALENDAR_AXES + ZONE_AXES + REAL_TIME_AXES
    axis = draw(axes(names))
    if draw(st.booleans()) or isinstance(axis.base, pd.Timestamp):
        return axis, axis.time(draw(st.integers(-50, 50)))
    naive = st.datetimes(
        datetime.datetime(1970, 1, 1), datetime.datetime(2035, 1, 1)
    )
    moment = draw(naive)
    if axis.name == "naive datetime":
        return axis, moment
    zone = axis.time(0).tzinfo
    return axis, moment.replace(tzinfo=UTC).astimezone(zone)


@given(moments(), st.sampled_from(UNITS), st.integers(1, 40))
def test_datetime_floor(axis_and_moment, unit, n_units):
    """The latest boundary that isn't after the moment, in its zone."""
    axis, moment = axis_and_moment
    result = utils.datetime_floor(moment, unit, n_units)
    end = real(moment) + timedelta(microseconds=1)
    (expected, _), *_ = bins_of(axis, moment, end, unit, n_units)
    assert real(result) == expected
    assert real(result) <= real(moment)
    # days and fixed zones can have another object for the same zone
    assert str(result.tzinfo) == str(moment.tzinfo)
    assert type(result) in (type(moment), datetime.datetime)
    assert real(utils.floor_datetime(moment, unit, n_units)) == expected
    assert real(utils.floor_same_type(moment, unit, n_units)) == expected


@given(st.dates(), st.sampled_from(UNITS[:4]), st.integers(1, 40))
def test_datetime_floor_of_date(date, unit, n_units):
    """A date is the same as the start of that day."""
    assume(date.year > 60)
    midnight = datetime.datetime(date.year, date.month, date.day)
    result = utils.datetime_floor(date, unit, n_units)
    assert result == model_of.floor(midnight, unit, n_units)


@pytest.mark.parametrize("unit", UNITS)
@pytest.mark.parametrize("n_units", [0, -1, -2])
def test_datetime_floor_needs_a_positive_number(unit, n_units):
    """There are no boundaries for zero or a negative number of units."""
    with pytest.raises(ValueError):
        utils.datetime_floor(datetime.datetime(2020, 2, 4), unit, n_units)


def test_datetime_floor_of_other_things():
    """Infinity stays infinite, anything else is an error."""
    assert utils.datetime_floor(inf) == inf
    assert utils.datetime_floor(-inf) == -inf
    with pytest.raises(ValueError):
        utils.datetime_floor(3)
    with pytest.raises(ValueError):
        utils.datetime_floor(datetime.datetime(2020, 1, 1), "fortnights")


def shifted(wall, unit, amount):
    """Step through the months one day at a time. The day of the month is
    the same, or the last one if the month is too short.
    """
    if unit not in ("months", "years"):
        return wall + timedelta(**{unit: amount})
    day = timedelta(days=1)
    first = wall - (wall.day - 1) * day
    for _ in range(abs(amount) * (12 if unit == "years" else 1)):
        first += day if amount > 0 else -day
        while first.day != 1:
            first += day if amount > 0 else -day
    result = first
    while result.day < wall.day and (result + day).month == first.month:
        result += day
    return result


def shifted_moments(axis, moment, unit, amount):
    """Where a number of steps ends up, in UTC. There are two answers if
    that's in an hour that is repeated.
    """
    if axis.name in REAL_TIME_AXES and unit in UNITS[4:]:
        return [real(moment) + timedelta(**{unit: amount})]
    zone = zone_of(axis, moment)
    if zone is None:
        return [shifted(moment, unit, amount)]
    wall = real(moment).astimezone(zone).replace(tzinfo=None, fold=0)
    wall = shifted(wall, unit, amount)
    return [when(wall, zone, fold) for fold in (0, 1)]


@given(moments(), st.sampled_from(UNITS), st.integers(-30, 30))
def test_datetime_shift(axis_and_moment, unit, amount):
    """Steps of a unit by the clock, forwards or backwards. Steps shorter
    than a day are real time for pandas and pytz.
    """
    axis, moment = axis_and_moment
    result = utils.datetime_shift(moment, unit, amount)
    # pytz doesn't know the changes after that
    assume(result.year < 2037)
    assert real(result) in shifted_moments(axis, moment, unit, amount)


@given(
    st.dates(datetime.date(1960, 1, 1), datetime.date(2040, 1, 1)),
    st.sampled_from(UNITS[:4]),
    st.integers(-30, 30),
)
def test_datetime_shift_date(date, unit, amount):
    """The same for dates."""
    result = utils.datetime_shift(date, unit, amount)
    assert result == shifted(date, unit, amount)


@given(st.data(), st.sampled_from(UNITS), st.integers(1, 5), st.booleans())
def test_datetime_range(data, unit, n_units, inclusive):
    """Steps from start up to end, which is only there if asked for."""
    axis = data.draw(axes(CALENDAR_AXES + REAL_TIME_AXES))
    start = axis.time(data.draw(st.integers(-20, 20)))
    count = data.draw(st.integers(-1, 8))
    end = utils.datetime_shift(start, unit, count * n_units)
    step = data.draw(st.sampled_from([0, 0, 1, -1])) * axis.duration(1)
    # not at a time that the clocks skip
    end = real(end) + step
    if start.tzinfo is not None:
        end = end.astimezone(start.tzinfo)
    assume(exact(real(end) - real(start)) / SECONDS[unit] / n_units < 60)
    # pytz doesn't know the changes after that
    assume(end.year + 5 < 2037)

    expected = []
    while True:
        moment = shifted_moments(axis, start, unit, len(expected) * n_units)
        # not in a repeated hour
        assume(len(set(moment)) == 1)
        after = moment[0] > real(end)
        if after or (moment[0] == real(end) and not inclusive):
            break
        expected.append(moment[0])
    result = utils.datetime_range(
        start, end, unit, n_units=n_units, inclusive_end=inclusive
    )
    assert [real(t) for t in result] == expected


@given(moments(), st.sampled_from(UNITS), st.integers(1, 5), st.data())
def test_bin_edges(axis_and_moment, unit, n_units, data):
    """The start of each bin, and the end of the last."""
    axis, start = axis_and_moment
    seconds = SECONDS[unit] * n_units * data.draw(st.floats(0.1, 9))
    end = start + timedelta(seconds=seconds)
    assume(real(start) < real(end))
    first = utils.datetime_floor(start, unit, n_units)
    expected = bins_of(axis, start, end, unit, n_units)
    edges = utils.bin_edges(first, end, unit, n_units)
    assert [real(edge) for edge in edges] == [
        *(t0 for t0, _ in expected),
        expected[-1][1],
    ]


@given(moments(), st.integers(0, 24))
def test_wall_time(axis_and_moment, hours):
    """The first time that the clock says this on a day, or the first time
    after it if that is skipped.
    """
    axis, moment = axis_and_moment
    zone = zone_of(axis, moment)
    midnight = utils.datetime_floor(moment)
    wall = model_of.floor(show_clock(axis, moment, real(moment)), "days")
    expected = when(wall + timedelta(hours=hours), zone)
    assert real(utils.wall_time(midnight, hours)) == expected


@given(moments())
def test_real_time_and_to_zone(axis_and_moment):
    """The same moment in UTC, and back again."""
    axis, moment = axis_and_moment
    result = utils.real_time(moment)
    assert real(result) == real(moment)
    if axis.name in ("zone", *ZONE_AXES):
        assert result.tzinfo is UTC
        back = utils.to_zone(result, moment.tzinfo)
        assert (back, back.fold) == (moment, moment.fold)
    else:
        assert result is moment
        assert utils.to_zone(moment, moment.tzinfo) is moment
    assert utils.real_time(3) == utils.to_zone(3, None) == 3


@given(
    st.dates(datetime.date(1960, 1, 1), datetime.date(2040, 1, 1)),
    st.integers(-5, 200),
    st.sampled_from(UNITS[:4]),
    st.integers(1, 5),
    st.booleans(),
)
def test_datetime_range_of_dates(start, days, unit, n_units, inclusive):
    """The same for dates."""
    end = start + timedelta(days=days)
    expected = []
    current = start
    while current < end or (inclusive and current == end):
        expected.append(current)
        current = shifted(start, unit, len(expected) * n_units)
    result = utils.datetime_range(start, end, unit, n_units, inclusive)
    assert list(result) == expected


@pytest.mark.parametrize("n_units", [0, -1])
def test_datetime_range_needs_a_step(n_units):
    """A range that doesn't go forward is refused."""
    start = datetime.datetime(2020, 1, 1)
    with pytest.raises(ValueError):
        list(utils.datetime_range(start, start, "days", n_units))


@given(st.integers(0, 6), st.data())
def test_weekday_number(day, data):
    """Monday is 0, whatever the case of the letters."""
    letters = [
        data.draw(st.sampled_from([c, c.upper()])) for c in DAY_NAMES[day]
    ]
    assert utils.weekday_number("".join(letters)) == day
    assert utils.weekday_number(day) == day


@pytest.mark.parametrize("value", [-1, 7, "", "mon", "someday", None, 1.5])
def test_weekday_number_refuses(value):
    """Anything else isn't a day."""
    with pytest.raises(ValueError):
        utils.weekday_number(value)
