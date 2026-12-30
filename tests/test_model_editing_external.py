"""Property tests for making, editing and looking at a TimeSeries.

Each one compares traces with the simple model in ``reference_model.py``.
The same edits are done to both, and then everything has to be the same.
"""

import copy
import datetime
import itertools
import math
import pickle
import warnings
import zoneinfo
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    rule,
)

from traces import UNKNOWN, TimeSeries
from traces.sorted_dict import SortedDict

from .reference_model import Model, equals, same_value
from .strategies_external import (
    ALL_AXES,
    NAN,
    TIMESTAMP_AXES,
    any_values,
    axes,
    close,
    largest,
    make_pair,
    numbers,
    other_values,
    pairs,
    points,
    same,
    same_items,
    ticks,
    times,
    windows,
)

EVERYWHERE = range(-3, 16)
ANY_AXIS = axes()
ANY_VALUE = any_values()
OTHER_VALUE = other_values()


def assert_same(ts, model, axis):
    """The same measurements, default, and value at every time."""
    assert same_items(ts.items(), model.points)
    assert same(ts.default, model.default)
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert same(ts[time], model.at(time))


def without_repeats(before, after, ts):
    """`after`, minus the measurements that weren't there `before` and
    only repeat the value just before them. NaN repeats NaN.
    """
    kept = Model(default=after.default)
    value = after.default
    for time, new_value in after.points:
        repeats = same(new_value, value)
        if not repeats or time in before.times():
            kept.set(time, new_value)
        value = new_value
    return kept


def outcome(function, *args):
    """The result of a function, or the type of the error it raises."""
    try:
        return function(*args)
    except Exception as error:
        return type(error)


# -- a random series of edits -----------------------------------------------


class Edits(RuleBasedStateMachine):
    """Do the same random edits to a TimeSeries and to the model."""

    @initialize(data=st.data(), axis=ANY_AXIS)
    def start(self, data, axis):
        self.axis = axis
        self.ts, self.model = data.draw(pairs(axis, ANY_VALUE))

    def compact_edit(self, edit_ts, edit_model):
        """Do an edit with compact=True, which can leave out points."""
        before = Model(self.model.points, self.model.default)
        edit_ts()
        edit_model()
        expected = without_repeats(before, self.model, self.ts)
        assert same_items(self.ts.items(), expected.points)
        for tick in EVERYWHERE:
            time = self.axis.time(tick)
            assert same(self.ts[time], self.model.at(time))
        self.model = expected

    @rule(tick=ticks(), value=ANY_VALUE, syntax=st.booleans())
    def set_one(self, tick, value, syntax):
        time = self.axis.time(tick)
        if syntax:
            self.ts[time] = value
        else:
            self.ts.set(time, value)
        self.model.set(time, value)

    @rule(tick=ticks(), value=ANY_VALUE)
    def set_one_compact(self, tick, value):
        time = self.axis.time(tick)
        self.compact_edit(
            lambda: self.ts.set(time, value, compact=True),
            lambda: self.model.set(time, value),
        )

    @rule(data=st.data(), compact=st.booleans(), kind=st.sampled_from("ldg"))
    def set_many(self, data, compact, kind):
        new = data.draw(points(self.axis, ANY_VALUE))
        given = {"l": list, "d": dict, "g": iter}[kind](new)

        def edit_model():
            for time, value in new:
                self.model.set(time, value)

        if compact:
            before = Model(self.model.points, self.model.default)
            self.ts.set_many(given, compact=True)
            edit_model()
            self.model = without_repeats(before, self.model, self.ts)
        else:
            self.ts.set_many(given)
            edit_model()

    @rule(data=st.data(), value=ANY_VALUE, syntax=st.booleans())
    def set_interval(self, data, value, syntax):
        start, end = data.draw(windows(self.axis))
        if syntax:
            self.ts[start:end] = value
        else:
            self.ts.set_interval(start, end, value)
        self.model.set_interval(start, end, value)

    @rule(data=st.data(), value=ANY_VALUE)
    def set_interval_compact(self, data, value):
        start, end = data.draw(windows(self.axis))
        self.compact_edit(
            lambda: self.ts.set_interval(start, end, value, compact=True),
            lambda: self.model.set_interval(start, end, value),
        )

    @rule()
    def compact(self):
        self.ts.compact()
        kept = Model(default=self.model.default)
        previous = self.model.default
        for time, value in self.model.points:
            if not same(value, previous):
                kept.set(time, value)
            previous = value
        self.model = kept

    @rule(tick=ticks(), syntax=st.booleans())
    def remove_one(self, tick, syntax):
        time = self.axis.time(tick)
        if time in self.model.times():
            if syntax:
                del self.ts[time]
            else:
                self.ts.remove(time)
        else:
            with pytest.raises(KeyError):
                self.ts.remove(time)
        self.model.points = [p for p in self.model.points if p[0] != time]

    @rule(data=st.data(), syntax=st.booleans())
    def remove_between(self, data, syntax):
        start, end = data.draw(windows(self.axis, optional=True))
        if syntax:
            del self.ts[start:end]
        else:
            self.ts.remove_points_from_interval(start, end)
        self.model.remove_between(start, end)

    @rule(value=ANY_VALUE)
    def change_default(self, value):
        self.ts.default = value
        self.model.default = value

    @rule(protocol=st.integers(0, pickle.HIGHEST_PROTOCOL))
    def go_through_pickle(self, protocol):
        text = pickle.dumps(self.ts, protocol)
        self.ts = pickle.loads(text)  # noqa: S301

    @rule(tick=ticks(), function=st.sampled_from([copy.copy, copy.deepcopy]))
    def edit_a_copy(self, tick, function):
        other = function(self.ts)
        assert same_items(other.items(), self.model.points)
        assert same(other.default, self.model.default)
        # the next check sees it if this changes the original too
        other[self.axis.time(tick)] = "copy"
        other.default = "copy"

    @invariant()
    def same_everywhere(self):
        if not hasattr(self, "ts"):
            return
        assert_same(self.ts, self.model, self.axis)
        n = len(self.model.points)
        assert len(self.ts) == self.ts.n_measurements() == n
        assert self.ts.is_empty() is (n == 0)
        # `in` is whether there's a measurement at that time
        for tick in EVERYWHERE:
            time = self.axis.time(tick)
            assert (time in self.ts) is (time in self.model.times())
        # and a series has no single truth value or number
        for convert in (bool, int, float):
            with pytest.raises(TypeError):
                convert(self.ts)
        assert same_items(iter(self.ts), self.model.points)


Edits.TestCase.settings = settings(stateful_step_count=15)
TestEdits = Edits.TestCase


# -- making a TimeSeries ----------------------------------------------------


@given(st.data())
def test_constructor(data):
    """All kinds of input give the same series, and the last one of two
    values at the same time wins.
    """
    axis = data.draw(ANY_AXIS)
    some = data.draw(points(axis, ANY_VALUE))
    default = data.draw(ANY_VALUE)
    model = Model(some, default)
    for given_data in (
        some,
        dict(some),
        iter(some),
        SortedDict(some),
        TimeSeries(some, default="other"),
    ):
        ts = TimeSeries(given_data, default=default)
        assert_same(ts, model, axis)
        ts[axis.time(0)] = "changed"
    # the input isn't changed by changing the series
    assert same_items(TimeSeries(some).items(), model.points)
    assert_same(TimeSeries(default=default), Model(default=default), axis)


@given(st.data())
def test_constructor_pandas(data):
    """A pandas Series becomes the same measurements, also if a time is
    in it more than once.
    """
    axis = data.draw(axes(TIMESTAMP_AXES))
    some = data.draw(points(axis, numbers(), min_size=1))
    series = pd.Series(
        [v for _, v in some], index=[t for t, _ in some], dtype=object
    )
    ts, model = TimeSeries(series), Model(some)
    assert_same(ts, model, axis)
    ts = TimeSeries({axis.time(20): 1})
    ts.set_many(series)
    model.set(axis.time(20), 1)
    assert_same(ts, model, axis)


@given(st.data())
def test_editing_input_afterwards(data):
    """A series doesn't change when the dict it was made from does."""
    axis = data.draw(ANY_AXIS)
    some = dict(data.draw(points(axis, ANY_VALUE)))
    model = Model(list(some.items()))
    for source in (some, SortedDict(some), TimeSeries(some)):
        ts = TimeSeries(source)
        source[axis.time(3)] = "changed"
        source[axis.time(20)] = "added"
        assert_same(ts, model, axis)


ARRAYS = [1, None, np.array([1, 1]), np.array([1, 2]), np.array([])]


OBJECTS = {"array": ARRAYS, "NA": [1, None, pd.NA]}


def assert_same_objects(ts, expected, axis):
    """The same value at every time, for values that don't have a simple
    `==`.
    """
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert repr(ts[time]) == repr(expected[time])


@pytest.mark.parametrize("kind", OBJECTS)
@given(data=st.data())
def test_compact_other_objects(kind, data):
    """Compact never changes the value at any time, also if comparing two
    values doesn't give True or False.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from(OBJECTS[kind])
    some = data.draw(points(axis, values))
    new = data.draw(points(axis, values))
    start, end = data.draw(windows(axis))
    value = data.draw(values)
    for edit in (
        lambda ts, **compact: ts.set_many(new, **compact),
        lambda ts, **compact: ts.set(start, value, **compact),
        lambda ts, **compact: ts.set_interval(start, end, value, **compact),
    ):
        full, compacted = TimeSeries(some), TimeSeries(some)
        edit(full)
        edit(compacted, compact=True)
        assert_same_objects(compacted, full, axis)
        merged = TimeSeries.merge([full], operation=lambda values: values[0])
        assert_same_objects(merged, full, axis)
        compacted = copy.copy(full)
        compacted.compact()
        assert_same_objects(compacted, full, axis)


@pytest.mark.parametrize("kind", OBJECTS)
@given(data=st.data())
def test_merge_other_objects(kind, data):
    """Without an operation `merge` gives lists of the values, also if
    they're arrays or pandas.NA.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from(OBJECTS[kind])
    a, b = (TimeSeries(data.draw(points(axis, values))) for _ in range(2))
    merged = TimeSeries.merge([a, b])
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert repr(merged[time]) == repr([a[time], b[time]])


# -- looking things up ------------------------------------------------------


@given(st.data())
def test_get_previous(data):
    """The value at any time is that of the last measurement at or before
    it, or the default.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE))
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert same(ts.get(time), model.at(time))
        assert same(ts[time], model.at(time))
        assert same(ts.get(time, interpolate="previous"), model.at(time))


def real_time(time):
    """The same time in UTC, if it has a time zone."""
    if getattr(time, "tzinfo", None) is None:
        return time
    return time.astimezone(datetime.timezone.utc)


@given(st.data())
def test_get_linear(data):
    """With linear interpolation the value between two measurements is on
    the straight line between them. Durations are in real time, also if
    the clocks change.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, numbers()))
    in_utc = Model([(real_time(t), v) for t, v in model.points], ts.default)
    scale = largest([v for _, v in model.points])
    for tick in EVERYWHERE:
        time = axis.time(tick)
        got = ts.get(time, interpolate="linear")
        expected = in_utc.linear_at(real_time(time))
        if time in model.times() or time < min(model.times(), default=time):
            assert same(got, expected)
        else:
            assert close(got, expected, scale)


@given(st.data())
def test_items_by_index(data):
    """Items by index, the first and the last are the same as in a sorted
    list, and there's an IndexError in the same cases.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE, max_size=4))
    for index in range(-6, 7):
        got = outcome(ts.get_item_by_index, index)
        expected = outcome(model.points.__getitem__, index)
        if expected is IndexError:
            assert got is IndexError
        else:
            assert same_items([got], [expected])

    for name, index in (("first", 0), ("last", -1)):
        item, key, value = (
            getattr(ts, f"{name}_{part}") for part in ("item", "key", "value")
        )
        if model.points:
            assert same_items([item()], [model.points[index]])
            assert key() == model.points[index][0]
            assert same(value(), model.points[index][1])
        else:
            for function in (item, key, value):
                with pytest.raises(IndexError):
                    function()


@given(st.data(), st.integers(1, 5))
def test_iterintervals(data, n):
    """All groups of n measurements that follow each other, in order."""
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE))
    p = model.points
    expected = [tuple(p[i : i + n]) for i in range(len(p) - n + 1)]
    got = list(ts.iterintervals(n))
    assert len(got) == len(expected)
    for group, expected_group in zip(got, expected, strict=True):
        assert same_items(group, expected_group)
    if n == 2:
        assert len(list(ts.iterintervals())) == len(expected)


@given(st.data())
def test_is_not_none(data):
    """`is_not_none` (and its old name `exists`) is whether the value isn't
    None, also before the first measurement, and `is_known` whether it
    isn't UNKNOWN. Neither is ever UNKNOWN itself.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE))

    def is_not_none(v):
        return UNKNOWN if v is UNKNOWN else v is not None

    def is_known(v):
        return v is not UNKNOWN

    with pytest.warns(DeprecationWarning):
        old = ts.exists()
    for result, test in (
        (ts.is_not_none(), is_not_none),
        (old, is_not_none),
        (ts.is_known(), is_known),
    ):
        expected = Model(
            [(t, test(v)) for t, v in model.points], test(model.default)
        )
        assert_same(result, expected, axis)
    assert_same(ts, model, axis)


@given(st.data())
def test_equality(data):
    """Two series are equal if they have equal measurements and equal
    defaults. `equals` is whether the values are the same at every time
    from `start` up to `end`, whatever the measurements are.
    """
    axis = data.draw(ANY_AXIS)
    # NaN is the same as NaN, also when it's another NaN object
    values = st.sampled_from([0, 1, None, UNKNOWN]) | st.builds(
        float, st.just("nan")
    )
    size = {"max_size": 4, "high": 4}
    a, model_a = data.draw(pairs(axis, values, **size))
    b, model_b = data.draw(pairs(axis, values, **size))
    if data.draw(st.booleans()):
        # the same values, but perhaps other measurements or default
        default = data.draw(st.sampled_from([model_a.default, 1]))
        shuffled = data.draw(st.permutations(model_a.points))
        b, model_b = make_pair(shuffled, default)
        for tick in data.draw(st.lists(ticks(0, 6), max_size=2)):
            time = axis.time(tick)
            b[time] = value = model_b.at(time)
            model_b.set(time, value)

    expected = (
        len(model_a.points) == len(model_b.points)
        and same_value(model_a.default, model_b.default)
        and all(
            t0 == t1 and same_value(v0, v1)
            for (t0, v0), (t1, v1) in zip(
                model_a.points, model_b.points, strict=True
            )
        )
    )
    assert (a == b) is (b == a) is expected
    assert (a != b) is (b != a) is not expected
    for other in (None, 0, dict(model_a.points), model_a.points):
        assert (a == other) is False
        assert (a != other) is True

    start, end = data.draw(windows(axis, optional=True, low=-1, high=6))
    expected = equals(model_a, model_b, start, end)
    assert a.equals(b, start, end) is b.equals(a, start, end) is expected
    assert a.equals(b) is equals(model_a, model_b)
    if start is not None:
        for wrong_end in (start, axis.time(-3)):
            with pytest.raises(ValueError):
                a.equals(b, start, wrong_end)
    with pytest.raises(TypeError):
        a.equals(1)


# -- errors leave the series as it was --------------------------------------


@given(st.data())
def test_empty_interval(data):
    """An interval that ends before or when it starts is an error, and
    nothing changes.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE))
    end, start = data.draw(windows(axis))
    start = data.draw(st.sampled_from([start, end]))
    compact = data.draw(st.booleans())
    with pytest.raises(ValueError):
        ts.set_interval(start, end, 1, compact=compact)
    with pytest.raises(ValueError):
        ts[start:end] = 1
    with pytest.raises(ValueError):
        ts.remove_points_from_interval(start, end)
    with pytest.raises(ValueError):
        del ts[start:end]
    with pytest.raises(ValueError):
        ts[end:start]
    assert_same(ts, model, axis)


def not_a_time(axis):
    return pd.NaT if axis.name in TIMESTAMP_AXES else NAN


NOT_DATETIME = [
    n for n in ALL_AXES if "datetime" not in n and "offset" not in n
]
NOT_DATETIME.remove("zone")

# method name -> calls with NaN as a time
WITH_NAN = {
    "set": lambda ts, nan, t: ts.set(nan, 1),
    "setitem": lambda ts, nan, t: ts.__setitem__(nan, 1),
    "set_many": lambda ts, nan, t: ts.set_many([(t, 5), (nan, 1)]),
    "set_many compact": lambda ts, nan, t: ts.set_many(
        {t: 5, nan: 1}, compact=True
    ),
    "set compact": lambda ts, nan, t: ts.set(nan, ts[t], compact=True),
    "get": lambda ts, nan, t: ts.get(nan),
    "get linear": lambda ts, nan, t: ts.get(nan, interpolate="linear"),
    "getitem": lambda ts, nan, t: ts[nan],
    "set_interval start": lambda ts, nan, t: ts.set_interval(nan, t, 1),
    "set_interval end": lambda ts, nan, t: ts.set_interval(t, nan, 1),
    "remove_points start": lambda ts, nan, t: ts.remove_points_from_interval(
        nan, t
    ),
    "remove_points end": lambda ts, nan, t: ts.remove_points_from_interval(
        t, nan
    ),
    "del slice start": lambda ts, nan, t: ts.__delitem__(slice(nan, None)),
    "del slice end": lambda ts, nan, t: ts.__delitem__(slice(None, nan)),
}


@pytest.mark.parametrize("name", WITH_NAN)
@given(data=st.data())
def test_nan_as_time(name, data):
    """NaN or NaT as a time is a ValueError, and nothing changes."""
    axis = data.draw(axes(NOT_DATETIME))
    ts, model = data.draw(pairs(axis, st.integers(0, 3), min_size=1))
    time = axis.time(data.draw(ticks()))
    with pytest.raises(ValueError):
        WITH_NAN[name](ts, not_a_time(axis), time)
    assert_same(ts, model, axis)


@given(st.data())
def test_times_that_cannot_be_compared(data):
    """A time of another kind is a TypeError, and nothing changes."""
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE, min_size=1))
    time = axis.time(data.draw(ticks()))
    compact = data.draw(st.booleans())
    for edit in (
        lambda: ts.set("time", 1, compact=compact),
        lambda: ts.set_many([(time, 1), ("time", 1)], compact=compact),
        lambda: ts.set_interval("time", time, 1, compact=compact),
        lambda: ts.set_interval(time, "time", 1, compact=compact),
        lambda: ts.remove_points_from_interval("time", None),
        lambda: ts.remove_points_from_interval(None, "time"),
        lambda: ts.get("time"),
    ):
        with pytest.raises(TypeError):
            edit()
    assert_same(ts, model, axis)


def test_numpy_nanoseconds_without_warning():
    """Nanosecond times from numpy are valid, so there's no warning."""
    now = 1700000000000000000
    times = np.arange(now, now + 9)
    # an error inside of SortedDict could be caught, so look at warnings
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        ts = TimeSeries(zip(times, range(9), strict=True))
    assert ts[now + 4] == 4
    assert not caught


# -- text -------------------------------------------------------------------

NAMES = {
    "Decimal": Decimal,
    "Fraction": Fraction,
    "Timestamp": pd.Timestamp,
    "datetime": datetime,
    "zoneinfo": zoneinfo,
    "frozenset": frozenset,
    "nan": math.nan,
    "np": np,
    "UNKNOWN": UNKNOWN,
}


@given(st.data())
def test_repr(data):
    """Reading back the `repr` gives the same measurements and default,
    which is only shown if it isn't UNKNOWN.
    """
    axis = data.draw(ANY_AXIS)
    ts, model = data.draw(pairs(axis, ANY_VALUE))
    text = repr(ts)
    end = "" if model.default is UNKNOWN else f", default={model.default!r}"
    assert text.startswith("TimeSeries(") and text.endswith(end + ")")
    items = eval(text[len("TimeSeries(") : -len(end) - 1], NAMES)  # noqa: PGH001, S307
    assert same_items(items.items(), model.points)
    assert same(eval(repr(ts.default), NAMES), model.default)  # noqa: PGH001, S307


@given(st.integers(0, 45), st.one_of(OTHER_VALUE, st.just(UNKNOWN)))
def test_str(n, default):
    """`str` shows everything up to 20 measurements. Of a longer series
    it shows the first and last 10 and how many there are in between.
    """
    ts = TimeSeries({t: t * t for t in range(n)}, default=default)
    texts = [f"{t}: {t * t}" for t in range(n)]
    if n > 20:
        middle = ", ".join(texts[10:-10])
        count = f"<...{n - 20} items...>"
        texts[10:-10] = [min(count, middle, key=len)]
    shown = "" if default is UNKNOWN else f", default={default!r}"
    expected = f"TimeSeries({{{', '.join(texts)}}}{shown})"
    assert str(ts) == expected


# -- SortedDict -------------------------------------------------------------


class SortedDictEdits(RuleBasedStateMachine):
    """Do the same to a SortedDict and to a plain dict."""

    @initialize(data=st.data(), axis=ANY_AXIS)
    def start(self, data, axis):
        self.axis = axis
        some = data.draw(points(axis, OTHER_VALUE))
        self.d, self.plain = SortedDict(some), dict(some)

    def keys(self):
        return sorted(self.plain)

    @rule(tick=ticks(), value=OTHER_VALUE)
    def set_item(self, tick, value):
        self.d[self.axis.time(tick)] = value
        self.plain[self.axis.time(tick)] = value

    @rule(tick=ticks())
    def look_up_and_delete(self, tick):
        key = self.axis.time(tick)
        assert (key in self.d) is (key in self.plain)
        if key in self.plain:
            assert same(self.d[key], self.plain[key])
            del self.d[key], self.plain[key]
        else:
            with pytest.raises(KeyError):
                self.d[key]
            with pytest.raises(KeyError):
                del self.d[key]

    @rule(
        data=st.data(),
        kind=st.sampled_from([list, dict, iter, SortedDict, TimeSeries]),
    )
    def update(self, data, kind):
        new = data.draw(points(self.axis, OTHER_VALUE))
        self.d.update(kind(new))
        self.plain.update(new)

    @rule(
        a=st.none() | ticks(-1, 13),
        b=st.none() | ticks(-1, 13),
        inclusive=st.tuples(st.booleans(), st.booleans()),
        delete=st.booleans(),
    )
    def key_range(self, a, b, inclusive, delete):
        low = None if a is None else self.axis.time(a)
        high = None if b is None else self.axis.time(b)
        expected = [
            key
            for key in self.keys()
            if (low is None or key > low or (inclusive[0] and key == low))
            and (high is None or key < high or (inclusive[1] and key == high))
        ]
        assert list(self.d.irange(low, high, inclusive)) == expected
        if inclusive == (True, True):
            assert list(self.d.irange(low, high)) == expected
        if delete:
            self.d.delete_range(low, high, inclusive)
            for key in expected:
                del self.plain[key]

    @rule(tick=ticks(-1, 13))
    def bisect(self, tick):
        key = self.axis.time(tick)
        keys = self.keys()
        assert self.d.bisect_left(key) == sum(k < key for k in keys)
        assert self.d.bisect_right(key) == sum(k <= key for k in keys)

    @rule(
        a=st.none() | st.integers(-9, 9),
        b=st.none() | st.integers(-9, 9),
    )
    def by_index(self, a, b):
        assert list(self.d.islice(a, b)) == self.keys()[a:b]
        for index in (a, b, -1):
            if index is None:
                continue
            key = outcome(self.keys().__getitem__, index)
            got = outcome(self.d.peekitem, index)
            if key is IndexError:
                assert got is IndexError
            else:
                assert same_items([got], [(key, self.plain[key])])
        assert outcome(self.d.peekitem) == outcome(self.d.peekitem, -1)

    @rule(tick=ticks())
    def compare(self, tick):
        other = SortedDict(dict(reversed(self.plain.items())))
        assert self.d == other
        assert (self.d != other) is False
        other[self.axis.time(tick)] = "changed"
        assert self.d != other
        assert self.d != self.plain

    @invariant()
    def same_as_dict(self):
        if not hasattr(self, "d"):
            return
        items = [(key, self.plain[key]) for key in self.keys()]
        assert same_items(self.d.items(), items)
        assert list(self.d) == list(self.d.keys()) == self.keys()
        assert self.d.values() == [value for _, value in items]
        assert len(self.d) == len(items)
        assert bool(self.d) is bool(items)
        pieces = ", ".join(f"{k!r}: {v!r}" for k, v in items)
        assert repr(self.d) == f"SortedDict({{{pieces}}})"


SortedDictEdits.TestCase.settings = settings(stateful_step_count=15)
TestSortedDictEdits = SortedDictEdits.TestCase


@given(st.data())
def test_sorted_dict_refuses(data):
    """Keys that can't be sorted are an error, and nothing changes."""
    axis = data.draw(axes(NOT_DATETIME))
    some = dict(data.draw(points(axis, OTHER_VALUE, min_size=1)))
    key, bad = data.draw(times(axis)), not_a_time(axis)
    d = SortedDict(some)
    pairs_in_any_order = data.draw(
        st.permutations([(key, 1), (bad, 1), (axis.time(20), 1)])
    )
    for function, error in (
        (lambda: d.update(pairs_in_any_order), ValueError),
        (lambda: SortedDict(pairs_in_any_order), ValueError),
        (lambda: d.__setitem__(bad, 1), ValueError),
        (lambda: d.update({key: 1, "text": 1}), TypeError),
        (lambda: d.__setitem__("text", 1), TypeError),
    ):
        with pytest.raises(error):
            function()
    assert d.items() == sorted(some.items(), key=lambda item: item[0])


@given(st.permutations([math.inf, -math.inf, 0, 1e308, -1e308, 10**400]))
def test_sorted_dict_extreme_keys(keys):
    """Infinite and very large numbers are fine as keys."""
    for n in range(len(keys)):
        assert SortedDict(dict.fromkeys(keys[:n])).keys() == sorted(keys[:n])
    ts, model = make_pair(list(zip(keys, itertools.count())))
    assert ts.items() == model.points
