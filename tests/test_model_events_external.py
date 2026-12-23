"""Compare EventSeries with a plain list that is sorted all the time."""

import copy
import datetime
import pickle

import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from traces import EventSeries, TimeSeries

from .strategies_external import NAN, axes, ticks, times

INDEXES = st.integers(-10, 10)
SLICES = st.builds(
    slice,
    st.none() | INDEXES,
    st.none() | INDEXES,
    st.none() | st.sampled_from([1, 1, -1, 2, -2, 3]),
)


def events(axis, max_size=8):
    return st.lists(times(axis), max_size=max_size)


@st.composite
def pairs(draw):
    """An axis, an EventSeries and a sorted list of the same events."""
    axis = draw(axes())
    data = draw(events(axis))
    return axis, EventSeries(data), sorted(data)


def delete(series, index):
    del series[index]


def set_item(series, index, value):
    series[index] = value


def in_place_add(series, values):
    series += values
    return len(series)


def in_place_multiply(series, n):
    series *= n
    return len(series)


def changes(axis):
    """A function that changes a list, and its arguments."""
    time, many = times(axis), events(axis, max_size=4)
    return st.one_of(
        st.tuples(st.just(list.append), time),
        st.tuples(st.just(list.insert), INDEXES, time),
        st.tuples(st.just(list.extend), many),
        st.tuples(st.just(in_place_add), many),
        st.tuples(st.just(in_place_multiply), st.integers(-1, 2)),
        st.tuples(st.just(set_item), INDEXES, time),
        st.tuples(st.just(set_item), SLICES, many),
        st.tuples(st.just(delete), st.one_of(INDEXES, SLICES)),
        st.tuples(st.just(list.pop)),
        st.tuples(st.just(list.pop), INDEXES),
        st.tuples(st.just(list.remove), time),
        st.tuples(st.just(list.clear)),
        st.tuples(st.just(list.sort)),
    )


def attempt(function, series, *arguments):
    """The result, or the type of the exception."""
    if hasattr(list, function.__name__):
        # the method of the EventSeries and not that of list
        function = getattr(type(series), function.__name__)
    try:
        return function(series, *arguments)
    except (IndexError, ValueError, TypeError) as error:
        return type(error)


@given(st.data())
def test_every_change_keeps_the_events_sorted(data):
    """Whatever you do to an EventSeries, the events are the same as those
    in a normal list, and in order.
    """
    axis = data.draw(axes())
    initial = data.draw(events(axis))
    series, expected = EventSeries(iter(initial)), sorted(initial)
    for function, *arguments in data.draw(
        st.lists(changes(axis), min_size=1, max_size=8)
    ):
        assert attempt(function, series, *arguments) == attempt(
            function, expected, *arguments
        )
        expected.sort()
        assert list(series) == expected
        assert type(series) is EventSeries


@given(pairs(), st.sampled_from([NAN, pd.NaT, "text", {}]), INDEXES)
def test_values_without_order_are_refused(pair, bad, index):
    """An event that can't be put in order gives an error, and leaves the
    events as they were.
    """
    axis, series, expected = pair
    extra = axis.time(3)
    errors = (TypeError, ValueError)
    series.append(extra)
    expected = sorted([*expected, extra])
    with pytest.raises(errors):
        EventSeries([extra, bad])
    with pytest.raises(errors):
        series.append(bad)
    with pytest.raises(errors):
        series.extend(iter([extra, bad]))
    with pytest.raises(errors):
        series += [extra, bad]
    with pytest.raises(errors):
        series.insert(index, bad)
    with pytest.raises(errors):
        series[:] = [extra, bad]
    if len(series) > 1:
        with pytest.raises(errors):
            series[0] = bad
    assert list(series) == expected


@given(pairs())
def test_reverse_and_other_orders_are_refused(pair):
    """An EventSeries can't be put in another order."""
    _, series, expected = pair
    with pytest.raises(TypeError):
        series.reverse()
    with pytest.raises(TypeError):
        series.sort(reverse=True)
    with pytest.raises(TypeError):
        series.sort(key=lambda event: 0)
    assert list(series) == expected
    assert list(reversed(series)) == expected[::-1]


@given(pairs(), pairs(), SLICES, INDEXES, st.integers(-1, 3))
def test_reading_is_like_a_list(pair, other_pair, some, index, n):
    """Everything that doesn't change the events works as in a list."""
    axis, series, expected = pair
    other, other_expected = other_pair[1:]
    assert len(series) == len(expected)
    assert bool(series) == bool(expected)
    assert series[some] == expected[some]
    assert attempt(list.__getitem__, series, index) == attempt(
        list.__getitem__, expected, index
    )
    for tick in range(-1, 14):
        time = axis.time(tick)
        assert (time in series) == (time in expected)
        assert series.count(time) == expected.count(time)
        assert attempt(list.index, series, time) == attempt(
            list.index, expected, time
        )
    assert series + other == expected + other_expected
    assert series * n == n * series == expected * n
    assert (series == other) == (expected == other_expected)
    assert (series != other) == (expected != other_expected)
    assert series == expected


@given(pairs())
def test_copies(pair):
    """A copy has the same events and can be changed on its own."""
    axis, series, expected = pair
    functions = [
        copy.copy,
        copy.deepcopy,
        lambda x: pickle.loads(pickle.dumps(x)),  # noqa: S301
        EventSeries,
        list.copy,
    ]
    for function in functions:
        other = function(series)
        assert other == expected
        other.append(axis.time(0))
        assert len(other) == len(expected) + 1
        assert series == expected


@given(pairs(), ticks(-2, 14))
def test_bisect(pair, tick):
    """bisect_left is the number of events before a time, and bisect_right
    the number of events before or at it.
    """
    axis, series, expected = pair
    time = axis.time(tick)
    assert series.bisect_left(time) == sum(t < time for t in expected)
    assert series.bisect_right(time) == sum(t <= time for t in expected)


@given(pairs(), ticks(-2, 14), ticks(-2, 14))
def test_events_between(pair, a, b):
    """The number of events from start to end, including both."""
    axis, series, expected = pair
    start, end = axis.time(a), axis.time(b)
    result = series.events_between(start, end)
    assert result == sum(start <= t <= end for t in expected)


@given(pairs(), st.sampled_from([NAN, pd.NaT]), st.booleans())
def test_events_between_needs_times(pair, bad, bad_start):
    """There are no events before or after NaN or NaT."""
    axis, series, _ = pair
    ends = [bad, axis.time(1)] if bad_start else [axis.time(1), bad]
    with pytest.raises(ValueError):
        series.events_between(*ends)


@given(pairs())
def test_cumulative_sum(pair):
    """At every time, the number of events until then. It's 0 before the
    first one, and there is one measurement for each different time.
    """
    axis, series, expected = pair
    for result in (series.cumulative_sum(), series.cumsum()):
        assert type(result) is TimeSeries
        assert result.default == 0
        for tick in range(-2, 15):
            time = axis.time(tick)
            assert result[time] == sum(t <= time for t in expected)
        assert [t for t, _ in result.items()] == [
            t for i, t in enumerate(expected) if t not in expected[:i]
        ]


def in_utc(time):
    """Python subtracts two UTC datetimes in real time."""
    aware = getattr(time, "tzinfo", None) is not None
    return time.astimezone(datetime.timezone.utc) if aware else time


@given(pairs())
def test_interevent_times(pair):
    """The real time that passed from every event to the next one."""
    _, series, expected = pair
    result = list(series.iter_interevent_times())
    assert len(result) == max(0, len(expected) - 1)
    for i, duration in enumerate(result):
        assert duration == in_utc(expected[i + 1]) - in_utc(expected[i])


@given(st.data())
def test_count_active(data):
    """At every time, the number of events opened minus the number closed,
    also when there are none yet, or more are closed than opened.
    """
    axis = data.draw(axes())
    opened, closed = data.draw(events(axis)), data.draw(events(axis))
    a, b = EventSeries(opened), EventSeries(closed)
    active = EventSeries.count_active(a, b)
    assert active.default == 0
    for tick in range(-2, 15):
        time = axis.time(tick)
        assert active[time] == sum(t <= time for t in opened) - sum(
            t <= time for t in closed
        )
    assert list(a) == sorted(opened)
    assert list(b) == sorted(closed)
