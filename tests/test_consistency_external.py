"""A method that repeats another calculation gives what one call of that
calculation gives, with the same options (principle 7, completeness):

- `sample` is `get` at each time,
- `moving_average` is `mean` over each window,
- `bin` is `distribution` over each bin,
- `distribution_by_hour_of_day` and `distribution_by_day_of_week` are
  `distribution` with a calendar mask, and the groups add up to all of it,
- `rising_edges` and `falling_edges` are the transitions that go up or
  down,
- `all` and `any` are about the values in the distribution.

These compare traces with itself; the reference model checks each
underlying method on its own.
"""

import itertools
import operator
from datetime import timedelta

import pandas as pd
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from traces import UNKNOWN, TimeSeries
from traces.timeseries import _half, _minus, day_of_week, hour_of_day

from .strategies_external import (
    ALL_AXES,
    DATETIME64_AXES,
    NUMBER_AXES,
    UNKNOWN_OPTIONS,
    ZONE_AXES,
    axes,
    close,
    largest,
    numbers,
    optional_masks,
    same,
    windows,
)
from .test_model_time_external import (
    BIN_AXES,
    EVERY_AXIS,
    pairs,
    real,
    sampling,
)


def outcome(function):
    """What the function gives, or the type of error it raises."""
    try:
        return function()
    except (ValueError, TypeError) as error:
        return type(error)


def same_histograms(a, b, scale=0):
    """The same values, each for the same duration, apart from rounding."""
    if isinstance(a, type) or isinstance(b, type):
        return a is b
    a = {k: v for k, v in a.items() if v}
    b = {k: v for k, v in b.items() if v}
    return len(a) == len(b) and all(
        any(same(k, k_) and close(v, v_, scale) for k_, v_ in b.items())
        for k, v in a.items()
    )


@given(st.data())
def test_sample_is_get(data):
    """Each sample is `get` at its time, with the same interpolation. A
    mask only chooses the times.
    """
    axis = data.draw(axes(EVERY_AXIS))
    ts, _ = data.draw(pairs(axis, numbers(unknown=True, nan=True)))
    start, end = data.draw(windows(axis))
    mask, _ = data.draw(optional_masks(axis))
    interpolate = data.draw(st.sampled_from(["previous", "linear"]))
    argument, _ = data.draw(sampling(axis, real(start), real(end)))
    samples = outcome(
        lambda: ts.sample(
            argument, start, end, mask=mask, interpolate=interpolate
        )
    )
    assume(not isinstance(samples, type))
    for time, value in samples:
        assert same(value, ts.get(time, interpolate=interpolate))


@given(st.data())
def test_moving_average_is_mean(data):
    """Each result is `mean` over its window, with the same interpolation
    and the same choice for UNKNOWN. With left placement at t the window
    is [t, t + width), with center [t - width / 2, t + width / 2).
    """
    axis = data.draw(axes([*ALL_AXES, *ZONE_AXES]))
    ts, _ = data.draw(pairs(axis, numbers(unknown=True, nan=True)))
    start, end = data.draw(windows(axis))
    argument, period = data.draw(sampling(axis, real(start), real(end)))
    width = axis.duration(data.draw(st.integers(1, 8)))
    placement = data.draw(st.sampled_from(["left", "center", "right"]))
    if placement == "center" and isinstance(width, timedelta):
        assume(width / 2 * 2 == width)
    if placement == "center" and axis.name in DATETIME64_AXES:
        # half a nanosecond is rounded
        assume(pd.Timedelta(width).value % 2 == 0)
    interpolate = data.draw(st.sampled_from(["previous", "linear"]))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    options = {"interpolate": interpolate, "unknown": unknown}
    averages = outcome(
        lambda: ts.moving_average(
            argument, width, start, end, placement=placement, **options
        )
    )
    # half of an integer width is a Fraction, to keep it exact
    before = {"left": 0 * width, "center": _half(width, start), "right": width}[
        placement
    ]

    def window_of(time):
        # in real time, also when the clocks change
        time = real(time)
        return _minus(time, before), _minus(time, _minus(before, width))

    if isinstance(averages, type):
        # then some window has no answer either
        windows_ = [window_of(t) for t, _ in ts.sample(period, start, end)]
        assert any(
            isinstance(outcome(lambda w=w: ts.mean(*w, **options)), type)
            for w in windows_
        )
        return
    scale = largest([ts.default, *ts._d.values()])
    for time, average in averages:
        mean = ts.mean(*window_of(time), **options)
        assert same(average, mean) or close(average, mean, scale)


@given(st.data())
def test_bin_is_distribution(data):
    """Each bin is `distribution` over the part of it from start to end,
    with the same mask and the same choice for UNKNOWN.
    """
    axis = data.draw(axes([*BIN_AXES, *NUMBER_AXES]))
    ts, _ = data.draw(pairs(axis, numbers(unknown=True)))
    mask, _ = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(UNKNOWN_OPTIONS))
    if axis.name in NUMBER_AXES and data.draw(st.booleans()):
        start, end = data.draw(windows(axis))
        width = axis.duration(data.draw(st.integers(1, 5)))
        bins = outcome(
            lambda: ts.bin(width, start, end, mask=mask, unknown=unknown)
        )
        assume(not isinstance(bins, type))
        spans = [(max(k, start), min(k + width, end)) for k in bins]
    else:
        ticks = data.draw(st.sets(st.integers(-3, 15), min_size=2, max_size=6))
        edges = [axis.time(t) for t in sorted(ticks)]
        assume(all(real(a) < real(b) for a, b in itertools.pairwise(edges)))
        assume(len(set(edges[:-1])) == len(edges) - 1)
        bins = outcome(lambda: ts.bin(edges, mask=mask, unknown=unknown))
        assume(not isinstance(bins, type))
        spans = list(itertools.pairwise(edges))
    for histogram, (b0, b1) in zip(bins.values(), spans, strict=True):
        expected = ts.distribution(b0, b1, mask=mask, unknown=unknown)
        assert same_histograms(histogram, expected)


@pytest.mark.parametrize(
    ("by", "mask_of", "groups"),
    [("hour_of_day", hour_of_day, 24), ("day_of_week", day_of_week, 7)],
)
@given(data=st.data())
def test_distribution_by_is_distribution(by, mask_of, groups, data):
    """Each group is `distribution` with a calendar mask, and all of them
    add up to the distribution of the whole time.
    """
    axis = data.draw(axes([*BIN_AXES, *ZONE_AXES]))
    ts, _ = data.draw(pairs(axis, numbers(unknown=True)))
    start, end = data.draw(windows(axis))
    unknown = data.draw(st.sampled_from(["raise", "exclude"]))
    if by == "hour_of_day" and axis.name == "date":
        with pytest.raises(ValueError, match="no hours"):
            ts.distribution_by_hour_of_day(start=start, end=end)
        return
    result = outcome(
        lambda: getattr(ts, f"distribution_by_{by}")(
            start=start, end=end, unknown=unknown
        )
    )
    whole = outcome(lambda: ts.distribution(start, end, unknown=unknown))
    if isinstance(result, type) or isinstance(whole, type):
        assert result is whole
        return
    assert [group for group, _ in result] == list(range(groups))
    total = {}
    for group, histogram in result:
        mask = mask_of(start, end, group)
        expected = ts.distribution(start, end, mask=mask, unknown=unknown)
        assert same_histograms(histogram, expected)
        for value, duration in histogram.items():
            total[value] = total.get(value, 0) + duration
    assert same_histograms(total, whole, scale=sum(whole.values()))


@pytest.mark.parametrize(
    ("name", "goes"),
    [("rising_edges", operator.lt), ("falling_edges", operator.gt)],
)
@given(data=st.data())
def test_edges_are_transitions(name, goes, data):
    """The edges are the transitions that go up (or down), with the same
    ends. A measurement that repeats the value isn't one, so
    compact=False adds none.
    """
    axis = data.draw(axes(EVERY_AXIS))
    ts, _ = data.draw(pairs(axis, numbers(unknown=True, nan=True)))
    window = data.draw(windows(axis, optional=True))
    assume(None in window or real(window[0]) < real(window[1]))
    ends = {
        "include_start": data.draw(st.booleans()),
        "include_end": data.draw(st.booleans()),
    }
    edges = list(getattr(ts, name)(*window, **ends))
    for compact in (True, False):
        transitions = ts.iter_transitions(*window, compact=compact, **ends)
        expected = [
            (t, v0, v1)
            for t, v0, v1 in transitions
            if v0 is not UNKNOWN and v1 is not UNKNOWN and goes(v0, v1)
        ]
        assert edges == expected


@given(st.data())
def test_all_and_any_are_about_the_distribution(data):
    """Over a finite time, `all` is whether every value in the distribution
    is truthy and `any` whether one is, with the same mask and the same
    choice for UNKNOWN.
    """
    axis = data.draw(axes(ALL_AXES))
    ts, _ = data.draw(pairs(axis, st.sampled_from([0, 1, 2, UNKNOWN])))
    start, end = data.draw(windows(axis))
    mask, _ = data.draw(optional_masks(axis))
    unknown = data.draw(st.sampled_from(["raise", "exclude"]))
    options = {"mask": mask, "unknown": unknown}
    histogram = outcome(lambda: ts.distribution(start, end, **options))
    if isinstance(histogram, type):
        assert outcome(lambda: ts.all(start, end, **options)) is histogram
        return
    values = [value for value, duration in histogram.items() if duration]
    assert ts.all(start, end, **options) is all(values)
    assert ts.any(start, end, **options) is any(values)


def test_sample_is_get_example():
    """The example in #306."""
    ts = TimeSeries({0: 0, 10: 10}, default=0)
    for mode in ("previous", "linear"):
        assert ts.sample(5, 0, 10, interpolate=mode) == [
            (t, ts.get(t, interpolate=mode)) for t in (0, 5, 10)
        ]
