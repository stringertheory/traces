"""Check plots, and the small functions that nothing else covers."""

import copy
import datetime
import pickle
from zoneinfo import ZoneInfo

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.dates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402
from matplotlib.cbook import STEP_LOOKUP_MAP  # noqa: E402

from traces import UNKNOWN, TimeSeries  # noqa: E402
from traces.plot import plot  # noqa: E402
from traces.utils import (  # noqa: E402
    check_ordered,
    check_time,
    convert_args_to_list,
    fine,
    floor_same_type,
    is_same,
    pairwise,
    plain,
    real_time,
    to_zone,
    wall_time,
)

from .reference_model import floor, is_nan  # noqa: E402
from .strategies_external import (  # noqa: E402
    ALL_AXES,
    NAN,
    any_values,
    axes,
    make_pair,
    numbers,
    points,
    same,
    ticks,
    windows,
)

# -- utils ------------------------------------------------------------------


@given(st.lists(st.integers() | st.none()), st.booleans())
def test_pairwise(items, lazy):
    """Every item with the next one."""
    result = list(pairwise(iter(items) if lazy else items))
    assert result == [(items[i], items[i + 1]) for i in range(len(items) - 1)]


PAIRS = st.tuples(st.integers(), st.integers()) | st.lists(
    st.integers(), min_size=2, max_size=2
)


@given(st.lists(PAIRS, min_size=1, max_size=4), st.sampled_from([list, tuple]))
def test_convert_args_to_list(pairs, kind):
    """Pairs can be separate arguments, or together in one list. A single
    pair can also be two arguments.
    """
    expected = [list(pair) for pair in pairs]
    assert convert_args_to_list(tuple(pairs)) == expected
    assert convert_args_to_list((kind(pairs),)) == expected
    assert convert_args_to_list(tuple(pairs[0])) == [list(pairs[0])]
    assert convert_args_to_list(()) == []


@given(st.lists(st.integers(), max_size=5).filter(lambda x: len(x) != 2))
def test_convert_args_to_list_needs_pairs(numbers):
    """Any other amount of numbers is refused."""
    if numbers:
        with pytest.raises(TypeError):
            convert_args_to_list(tuple(numbers))


@given(
    st.sampled_from(["int8", "uint8", "int64", "uint64", "float16", "bool"]),
    st.integers(0, 100),
    any_values(),
)
def test_plain(dtype, number, other):
    """A number from numpy becomes the same Python number, and anything
    else stays as it is.
    """
    result = plain(np.array([number], dtype)[0])
    assert type(result) in (int, float, bool)
    assert result == np.array([number], dtype)[0]
    assert plain(other) is other
    array = np.array([number, 2])
    assert plain(array) is array


@given(
    st.integers(-(10**9), 10**9),
    st.sampled_from(["s", "ms", "us", "ns"]),
    st.integers(1, 10**6),
)
def test_fine(n, unit, parts):
    """A duration stays the same, but can be divided in nanoseconds."""
    duration = pd.Timedelta(n, unit).as_unit(unit)
    assert fine(duration) == duration
    assert abs(fine(duration) / parts * parts - duration) <= parts * (
        pd.Timedelta(1, "ns")
    )
    delta = duration.to_pytimedelta()
    assert fine(delta) is delta
    assert fine(n) is n


@given(st.integers(-3000, 3000))
def test_fine_with_centuries(years):
    """The same for a duration that is too long for nanoseconds."""
    duration = pd.Timedelta(np.timedelta64(365 * years * 86400, "s"))
    assert fine(duration) == duration


@given(axes().flatmap(lambda a: st.lists(ticks().map(a.time))), st.data())
def test_check_ordered(times, data):
    """A value that can't be put in order, because it can't be compared
    with itself or is a set, is refused as a time, and nothing else. As a
    start or end, None means no limit.
    """
    check_ordered(*times, None)
    for time in times:
        check_time(time)
    bad = data.draw(
        st.sampled_from([
            NAN, np.float32("nan"), pd.NaT, np.datetime64("NaT"), pd.NA,
            1j, frozenset({1}), {}, object(),
        ])
    )  # fmt: skip
    index = data.draw(st.integers(0, len(times)))
    with pytest.raises((TypeError, ValueError), match="can't be a time"):
        check_ordered(*times[:index], bad, *times[index:])
    for refused in (bad, None):
        with pytest.raises((TypeError, ValueError), match="can't be a time"):
            check_time(refused)


@given(
    st.integers(0, pickle.HIGHEST_PROTOCOL),
    st.sampled_from([copy.copy, copy.deepcopy]),
    any_values(),
)
def test_unknown(protocol, function, other):
    """There is only one UNKNOWN: copies and pickles are the same object.
    It has no truth value, and is only equal to itself.
    """
    assert type(UNKNOWN)() is UNKNOWN
    assert pickle.loads(pickle.dumps(UNKNOWN, protocol)) is UNKNOWN  # noqa: S301
    assert function(UNKNOWN) is UNKNOWN
    assert function([UNKNOWN])[0] is UNKNOWN
    assert repr(UNKNOWN) == "UNKNOWN"
    with pytest.raises(TypeError, match="UNKNOWN"):
        bool(UNKNOWN)
    assert (other == UNKNOWN) is (other is UNKNOWN)
    assert hash(UNKNOWN) == hash(UNKNOWN)


@given(any_values(), any_values())
def test_is_same(x, y):
    """The same as == for anything that isn't an array."""
    assert is_same(x, y) is (x == y)
    assert is_same(x, x) is (x == x)


ARRAYS = st.lists(st.integers(0, 1), max_size=2).map(np.array)


def same_arrays(x, y):
    return np.array_equal(x, y) if np.ndim(x) == np.ndim(y) else False


@given(ARRAYS, st.one_of(ARRAYS, st.integers(0, 1), st.none()))
def test_is_same_for_arrays(x, y):
    """Two arrays are the same if they have the same shape and elements,
    and an array isn't the same as a number.
    """
    assert is_same(x, y) is same_arrays(x, y)
    assert is_same(y, x) is same_arrays(x, y)
    assert is_same(x, x.copy())


@given(
    st.dates(datetime.date(2019, 1, 1), datetime.date(2021, 12, 31)),
    st.sampled_from(["days", "weeks", "months", "years"]),
    st.integers(1, 5),
)
def test_floor_same_type(date, unit, n_units):
    """The latest boundary, as a date for a date."""
    moment = datetime.datetime.combine(date, datetime.time(5, 6))
    expected = floor(moment, unit, n_units)
    assert floor_same_type(moment, unit, n_units) == expected
    result = floor_same_type(date, unit, n_units)
    assert type(result) is datetime.date
    assert result == expected.date()


# the clocks change on the second and the last but one
DAYS = [(2020, 1, 1), (2020, 3, 8), (2020, 6, 1), (2020, 11, 1), (2021, 7, 4)]


@given(
    st.sampled_from(DAYS),
    st.sampled_from([None, "UTC", "America/New_York"]),
    st.sampled_from([datetime.datetime, pd.Timestamp]),
    st.integers(0, 23),
)
def test_wall_time(day, zone, kind, hour):
    """The first moment of the day when the clock has reached the hour."""
    if zone is None:
        midnight = kind(*day)
        assert wall_time(midnight, hour) == midnight.replace(hour=hour)
        return
    midnight = kind(*day, tzinfo=ZoneInfo(zone))
    moment = midnight.astimezone(datetime.timezone.utc)
    while moment.astimezone(midnight.tzinfo).hour < hour:
        moment += datetime.timedelta(hours=1)
    result = wall_time(midnight, hour)
    assert result.astimezone(datetime.timezone.utc) == moment


@given(st.sampled_from(DAYS), st.integers(0, 47), st.integers(0, 1))
def test_real_time_and_to_zone(day, half_hours, fold):
    """Datetimes with a ZoneInfo are converted to UTC and back. All others
    can be subtracted already and stay the same.
    """
    zone = ZoneInfo("America/New_York")
    naive = datetime.datetime(*day) + half_hours * datetime.timedelta(
        minutes=30
    )
    utc = datetime.timezone.utc
    moment = naive.replace(tzinfo=zone, fold=fold)
    result = real_time(moment)
    assert result.tzinfo is utc
    assert result == moment.astimezone(utc)
    back = to_zone(result, zone)
    assert back.tzinfo is zone
    assert back.astimezone(utc) == result
    fixed = moment.astimezone(utc)
    for other in (half_hours, naive, naive.date(), fixed, pd.Timestamp(fixed)):
        assert real_time(other) is other
        assert to_zone(other, getattr(other, "tzinfo", None)) is other


# -- comparing two series ---------------------------------------------------


@given(st.data(), st.booleans())
def test_equals(data, similar):
    """Two series are equal from start to end if they have the same value
    at every time in it. Without start that includes the defaults.
    """
    axis = data.draw(axes())
    values = st.sampled_from([0, 1, None])
    a_points, b_points = (data.draw(points(axis, values)) for _ in "ab")
    if similar:
        b_points = a_points + b_points[:1]
    a, a_model = make_pair(a_points, data.draw(values))
    b, b_model = make_pair(b_points, data.draw(values))
    start, end = data.draw(windows(axis, optional=True))
    expected = all(
        same(a_model.at(time), b_model.at(time))
        for time in map(axis.time, range(-4, 20))
        if (start is None or start <= time) and (end is None or time < end)
    )
    assert a.equals(b, start, end) is expected
    assert b.equals(a, start, end) is expected


# -- plot -------------------------------------------------------------------


def as_floats(values):
    """What a line should have as coordinates."""
    if any(isinstance(v, datetime.datetime | np.datetime64) for v in values):
        return matplotlib.dates.date2num(values)
    return [np.nan if v is UNKNOWN else float(v) for v in values]


def check_plot(some_points, default, interpolate):
    ts, model = make_pair(some_points, default)
    before = ts.items()
    figure, axes_ = ts.plot(interpolate=interpolate)
    try:
        (line,) = axes_.lines
        x, y = line.get_xdata(orig=False), line.get_ydata(orig=False)
        times, values = model.times(), [v for _, v in model.points]
        np.testing.assert_array_equal(x, as_floats(times))
        np.testing.assert_array_equal(y, as_floats(values))
        assert line.get_marker() == "o"
        assert ts.items() == before
        check_line(line, x, y, interpolate)
        check_limits(axes_, x, y)
    finally:
        plt.close(figure)


def check_line(line, x, y, interpolate):
    """The line has the value of the series between any two measurements."""
    style = line.get_drawstyle()
    drawn_x, drawn_y = STEP_LOOKUP_MAP[style](x, y)
    for i in range(len(x) - 1):
        if is_nan(y[i]) or is_nan(y[i + 1]):
            continue
        middle = (x[i] + x[i + 1]) / 2
        if not x[i] < middle < x[i + 1]:
            continue  # closer together than a float can show
        got = np.interp(middle, drawn_x, drawn_y)
        if interpolate == "previous":
            assert got == y[i]
        else:
            share = (middle - x[i]) / (x[i + 1] - x[i])
            expected = y[i] + share * (y[i + 1] - y[i])
            assert got == pytest.approx(expected, abs=1e-6)


def check_limits(axes_, x, y):
    """Every measurement is in view."""
    shown = ~np.isnan(y)
    for low_high, data in ((axes_.get_xlim(), x), (axes_.get_ylim(), y)):
        low, high = low_high
        assert np.all((low <= data[shown]) & (data[shown] <= high))


@given(st.data(), st.sampled_from(["previous", "linear"]))
def test_plot_shows_the_data(data, interpolate):
    """The points of the line are the measurements, the line between them
    has the value of the series, and all of it is in view.
    """
    axis = data.draw(axes(ALL_AXES))
    some_points = data.draw(points(axis, numbers(unknown=True)))
    if len({time for time, _ in some_points}) == 1:
        some_points.append((axis.time(20), 1))
    default = data.draw(st.just(UNKNOWN) | st.integers(0, 3))
    check_plot(some_points, default, interpolate)


@given(st.data(), st.sampled_from(["previous", "linear"]))
def test_plot_of_one_measurement(data, interpolate):
    """A series with one measurement is one point."""
    axis = data.draw(axes(["int", "naive datetime"]))
    point = data.draw(points(axis, numbers(), min_size=1, max_size=1))
    check_plot(point, UNKNOWN, interpolate)


@given(st.integers(1, 100), st.sampled_from(["minutes", "hours"]))
def test_plot_labels_of_datetimes(n, unit):
    """Two different times on the axis have different labels."""
    start = datetime.datetime(2020, 1, 1)
    end = start + datetime.timedelta(**{unit: n})
    figure, axes_ = TimeSeries({start: 1, end: 2}).plot()
    try:
        figure.canvas.draw()
        labels = [label.get_text() for label in axes_.get_xticklabels()]
        assert len(set(labels)) == len(labels)
    finally:
        plt.close(figure)


@given(
    st.floats(2, 20),
    st.floats(0.5, 4),
    st.sampled_from(["o", "s", "."]),
    st.floats(1, 9),
    st.sampled_from(["#ff0000", "blue"]),
    st.sampled_from([0.1, 0.5]),
)
def test_plot_options(width, linewidth, marker, markersize, color, ratio):
    """The options of plot end up in the figure."""
    ts = TimeSeries({0: 1, 1: 3, 5: 2})
    options = {
        "figure_width": width,
        "linewidth": linewidth,
        "marker": marker,
        "markersize": markersize,
        "color": color,
    }
    figure, axes_ = plot(ts, aspect_ratio=ratio, **options)
    other, other_axes = ts.plot(**options)
    try:
        assert figure.get_size_inches() == pytest.approx((width, ratio * width))
        assert other.get_size_inches()[0] == pytest.approx(width)
        for line in (axes_.lines[0], other_axes.lines[0]):
            assert line.get_linewidth() == linewidth
            assert line.get_marker() == marker
            assert line.get_markersize() == markersize
            assert line.get_color() == color
    finally:
        plt.close(figure)
        plt.close(other)


@given(st.text(max_size=8).filter(lambda t: t not in ("previous", "linear")))
def test_plot_with_an_unknown_interpolation(name):
    """Any other kind of interpolation is refused."""
    n_figures = len(plt.get_fignums())
    with pytest.raises(ValueError):
        TimeSeries({0: 1, 1: 3}).plot(interpolate=name)
    assert len(plt.get_fignums()) == n_figures
