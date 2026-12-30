import datetime
import functools
from zoneinfo import ZoneInfo

import pytest

import traces

key_list = [
    datetime.datetime(2012, 1, 7),
    datetime.datetime(2012, 2, 13),
    datetime.datetime(2012, 3, 20),
    datetime.datetime(2012, 4, 10),
]
numeric_types = {
    int: [1, 2, 3, 0],
    float: [1.0, 2.0, 3.0, 0.0],
    bool: [True, False, True, False],
}
non_numeric_hashable_types = {
    str: ["a", "b", "c", ""],
    tuple: [("a", 1), ("b", 2), ("c", 3), ()],
}
unhashable_types = {
    list: [[1, 1], [2, 2], [3, 3], []],
    dict: [{"a": 1}, {"b": 2}, {"c": 3}, {}],
    set: [{1}, {1, 2}, {1, 2, 3}, set()],
}
all_types = dict(
    list(numeric_types.items())
    + list(non_numeric_hashable_types.items())
    + list(unhashable_types.items())
)


def _make_ts(type_, key_list, value_list):
    ts = traces.TimeSeries()
    for t, v in zip(key_list, value_list, strict=False):
        ts[t] = v
    return ts


def frange(x, y, jump):
    while x < y:
        yield x
        x += jump


def test_mean():
    # numeric hashable types should work
    for type_, value_list in numeric_types.items():
        ts = _make_ts(type_, key_list, value_list)
        ts.distribution(key_list[0], key_list[-1])
        ts.mean(key_list[0], key_list[-1])

    # non-numeric hashable types should raise type error on mean, but
    # distribution should work
    for type_, value_list in non_numeric_hashable_types.items():
        ts = _make_ts(type_, key_list, value_list)
        ts.distribution(key_list[0], key_list[-1])
        pytest.raises(TypeError, ts.mean, key_list[0], key_list[1])

    # non-numeric unhashable types should raise error on distribution
    # and mean
    for type_, value_list in unhashable_types.items():
        ts = _make_ts(type_, key_list, value_list)
        pytest.raises(TypeError, ts.distribution, key_list[0], key_list[1])
        pytest.raises(TypeError, ts.mean, key_list[0], key_list[1])


def test_mean_interpolate():
    ts = traces.TimeSeries()
    ts[0] = 0
    ts[1] = 0
    ts[3] = 20
    assert ts.mean(0, 2, interpolate="linear") == pytest.approx(2.5)
    assert ts.mean(0, 2, interpolate="linear") == 2.5

    mask = traces.TimeSeries(default=False)
    mask[0] = True
    mask[0.5] = False
    mask[1] = True
    mask[3] = False

    assert ts.mean(0, 2, mask=mask, interpolate="linear") == pytest.approx(
        10 / 3.0
    )

    assert ts.mean(0, 3, mask=mask, interpolate="linear") == pytest.approx(8.0)


def test_sample():
    time_list = [
        datetime.datetime(2016, 1, 1, 1, 1, 2),
        datetime.datetime(2016, 1, 1, 1, 1, 3),
        datetime.datetime(2016, 1, 1, 1, 1, 8),
        datetime.datetime(2016, 1, 1, 1, 1, 10),
    ]
    ts = _make_ts(int, time_list, [1, 2, 3, 0])

    def curr_time(i):
        return datetime.datetime(2016, 1, 1, 1, 1, i)

    # Check first arguments
    assert dict(ts.sample(1, time_list[0], time_list[-1])) == {
        curr_time(i): ts[curr_time(i)] for i in range(2, 11)
    }

    assert dict(ts.sample(2, time_list[0], time_list[-1])) == {
        curr_time(i): ts[curr_time(i)] for i in range(2, 11, 2)
    }

    pytest.raises(ValueError, ts.sample, -1, time_list[0], time_list[-1])
    pytest.raises(ValueError, ts.sample, 20, time_list[0], time_list[-1])

    # Check second and third arguments
    pytest.raises(ValueError, ts.sample, 1, time_list[3], time_list[0])

    assert dict(ts.sample(1, curr_time(5), curr_time(10))) == {
        curr_time(i): ts[curr_time(i)] for i in range(5, 11)
    }

    assert dict(ts.sample(1, curr_time(2), curr_time(5))) == {
        curr_time(i): ts[curr_time(i)] for i in range(2, 6)
    }

    assert dict(ts.sample(1, curr_time(0), curr_time(13))) == {
        curr_time(i): ts[curr_time(i)] for i in range(0, 14)
    }

    # Check using int
    ts = traces.TimeSeries([[1, 2], [2, 3], [6, 1], [8, 4]])
    assert dict(ts.sample(1, 1, 8)) == {i: ts[i] for i in range(1, 9)}
    assert dict(ts.sample(0.5, 1, 8)) == {
        1 + i / 2.0: ts[1 + i / 2.0] for i in range(0, 15)
    }
    pytest.raises(ValueError, ts.sample, 0.5, -traces.inf, 8)
    pytest.raises(ValueError, ts.sample, 0.5, 1, traces.inf)


def test_moving_average():
    time_list = [
        datetime.datetime(2016, 1, 1, 1, 1, 2),
        datetime.datetime(2016, 1, 1, 1, 1, 3),
        datetime.datetime(2016, 1, 1, 1, 1, 8),
        datetime.datetime(2016, 1, 1, 1, 1, 10),
    ]
    ts = _make_ts(int, time_list, [1, 2, 3, 0])

    def curr_time(i):
        return datetime.datetime(2016, 1, 1, 1, 1, i)

    # before the first measurement the average is UNKNOWN
    moving_average = functools.partial(ts.moving_average, unknown="propagate")

    def build_answer(step, interval):
        answer = {}
        for i in range(*interval):
            t = curr_time(i)
            answer[t] = ts.mean(t - step, t + step, unknown="propagate")
        return answer

    # Check first arguments
    output = dict(
        moving_average(
            sampling_period=1,
            window_size=2,
            start=time_list[0],
            end=time_list[-1],
        )
    )
    assert output == build_answer(datetime.timedelta(seconds=1), (2, 11))

    output = dict(moving_average(1, 0.2, time_list[0], time_list[-1]))
    assert output == build_answer(datetime.timedelta(seconds=0.1), (2, 11))

    pytest.raises(
        ValueError, ts.moving_average, 1, -1, time_list[0], time_list[-1]
    )

    # Check second arguments
    output = dict(moving_average(2, 1, time_list[0], time_list[-1]))
    assert output == build_answer(datetime.timedelta(seconds=0.5), (2, 11, 2))

    pytest.raises(
        ValueError, ts.moving_average, -1, 1, time_list[0], time_list[-1]
    )
    pytest.raises(
        ValueError, ts.moving_average, 20, 1, time_list[0], time_list[-1]
    )

    # Check third and fourth arguments
    pytest.raises(
        ValueError, ts.moving_average, 1, 1, time_list[3], time_list[0]
    )

    output = dict(moving_average(1, 2, curr_time(5), curr_time(10)))
    assert output == build_answer(datetime.timedelta(seconds=1), (5, 11))

    output = dict(moving_average(1, 2, curr_time(2), curr_time(5)))
    assert output == build_answer(datetime.timedelta(seconds=1), (2, 6))

    output = dict(moving_average(1, 2, curr_time(0), curr_time(13)))
    assert output == build_answer(datetime.timedelta(seconds=1), (0, 14))

    # Check using int
    ts = traces.TimeSeries([[1, 2], [2, 3], [6, 1], [8, 4]])

    assert dict(ts.moving_average(1, 2, 2, 8)) == {
        i: ts.mean(i - 1, i + 1) for i in range(2, 9)
    }
    assert dict(ts.moving_average(0.5, 2, 2, 8)) == {
        1 + i / 2.0: ts.mean(1 + i / 2.0 - 1, 1 + i / 2.0 + 1)
        for i in range(2, 15)
    }

    # Test using timedelta as sampling_period
    ts = _make_ts(int, time_list, [1, 2, 3, 0])
    sampling_period = datetime.timedelta(seconds=1)
    output = dict(moving_average(sampling_period, **ts.measured_span()))
    assert output == build_answer(datetime.timedelta(seconds=1), (2, 11))


def test_to_bool():
    answer = {}
    for type_, value_list in all_types.items():
        answer[type_] = [bool(i) for i in value_list]

    # numeric hashable types should work
    for type_, value_list in all_types.items():
        ts = _make_ts(type_, key_list, value_list)
        result = ts.to_bool()
        values = [v for (k, v) in result.items()]
        assert answer[type_] == values


def test_get_item_by_index():
    ts = traces.TimeSeries(default=0)
    ts[0] = 1
    ts[2] = 3
    ts[5] = 10

    assert ts.get_item_by_index(0) == (0, 1)
    assert ts.first_item() == (0, 1)

    assert ts.get_item_by_index(1) == (2, 3)

    assert ts.get_item_by_index(-1) == (5, 10)
    assert ts.last_item() == (5, 10)


def test_bin():
    # make some random dates
    start = datetime.datetime(2018, 12, 13, 7, 43, 15)
    end = datetime.datetime(2019, 2, 3, 8, 45, 10)

    # make a timeseries
    span = end - start
    ts = traces.TimeSeries()
    ts[start - span / 2] = 2
    ts[start] = 12
    ts[start + span / 3] = 5
    ts[end - span / 4] = 14
    ts[end + span] = None
    # pytest.raises(KeyError, ts.bin, 'days')

    # make a mask
    mask = traces.TimeSeries(default=False)
    mask[start] = True
    mask[end] = False
    mask[start + 3 * span / 10] = False
    mask[start + 5 * span / 10] = True

    binned = ts.bin("weeks", mask=mask)
    first, *_, last = binned.items()

    # the mask ends in the middle of the last week, which counts too
    assert len(binned) == 8
    assert first[0] == datetime.datetime(2018, 12, 10, 0, 0)
    assert last[0] == datetime.datetime(2019, 1, 28, 0, 0)
    assert int(binned[datetime.datetime(2019, 1, 21, 0, 0)][5]) == 30581

    masked_time = sum(
        (t1 - t0 for t0, t1, _ in mask.iterperiods(value=True)),
        datetime.timedelta(),
    )
    total = sum(histogram.total() for histogram in binned.values())
    assert total == pytest.approx(masked_time.total_seconds())


@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("5min", ("minutes", 5)),
        ("5minutes", ("minutes", 5)),
        ("2 hr", ("hours", 2)),
        ("2 hours", ("hours", 2)),
        ("2hr", ("hours", 2)),
        ("hour", ("hours", 1)),
        ("Day", ("days", 1)),
        ("3mo", ("months", 3)),
        ("q", ("months", 3)),
        ("2 quarters", ("months", 6)),
        ("10 years", ("years", 10)),
        (" 15 s ", ("seconds", 15)),
    ],
)
def test_bin_sizes(text, size):
    assert traces.utils.parse_bin_size(text) == size


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("m", "minutes or months"),
        ("2m", "minutes or months"),
        ("0 hours", "at least 1"),
        ("2.5 hours", "isn't a bin size"),
        ("fortnight", "isn't a bin size"),
        ("7min", "evenly"),
        ("5 hours", "evenly"),
        ("2 days", "evenly"),
        ("2 weeks", "evenly"),
        ("5 months", "evenly"),
        ("3 quarters", "evenly"),
    ],
)
def test_bin_sizes_that_raise(text, match):
    with pytest.raises(ValueError, match=match):
        traces.utils.parse_bin_size(text)


def test_bin_of_numbers_and_edges():
    ts = traces.TimeSeries({0: 1, 15: 2, 27: 3}, default=0)
    by_width = ts.bin(10, 3, 30)
    assert {start: h.mean() for start, h in by_width.items()} == {
        0: 1,
        10: 1.5,
        20: 2.3,
    }
    by_edges = ts.bin([0, 5, 20, 30])
    assert list(by_edges) == [0, 5, 20]
    assert by_edges[5].total() == 15


@pytest.mark.parametrize(
    ("call", "error"),
    [
        (lambda ts: ts.bin([0, 10], 0, 10), TypeError),
        (lambda ts: ts.bin([0, 5, 5]), ValueError),
        (lambda ts: ts.bin(0, 0, 10), ValueError),
        (lambda ts: ts.bin(-1, 0, 10), ValueError),
        (lambda ts: ts.bin(True, 0, 10), TypeError),
        (lambda ts: ts.bin("days", 0, 10), TypeError),
        (lambda ts: ts.bin(object(), 0, 10), TypeError),
    ],
)
def test_bin_arguments_that_raise(call, error):
    with pytest.raises(error):
        call(traces.TimeSeries({0: 1}, default=0))


def test_bin_edges_that_are_the_same_by_the_clock():
    """1:00 before and after the clocks go back are both 1:00."""
    zone = ZoneInfo("America/New_York")
    first = datetime.datetime(2020, 11, 1, 1, tzinfo=zone)
    second = first.replace(fold=1)
    ts = traces.TimeSeries(default=0)
    with pytest.raises(ValueError, match="same time by the clock"):
        ts.bin([first, second, second + datetime.timedelta(hours=1)])


def test_bin_of_datetimes_takes_a_unit():
    ts = traces.TimeSeries(default=0)
    start = datetime.datetime(2024, 1, 1)
    end = datetime.datetime(2024, 1, 2)
    for size in (6, datetime.timedelta(hours=6)):
        with pytest.raises(TypeError, match="6 hours"):
            ts.bin(size, start, end)


def test_npoints():
    ts = traces.TimeSeries()
    ts[0] = 4
    ts[1] = 2
    ts[2] = 1
    ts[5] = 2
    ts[8] = 4

    assert ts.n_points() == 5
    assert (
        ts.n_points(start=0, end=8, include_start=False, include_end=False) == 3
    )
    assert (
        ts.n_points(start=0, end=8, include_start=False, include_end=True) == 4
    )
    assert (
        ts.n_points(start=0, end=8, include_start=True, include_end=False) == 4
    )
    assert (
        ts.n_points(start=0, end=8, include_start=True, include_end=True) == 5
    )
    assert (
        ts.n_points(start=1, end=8, include_start=False, include_end=False) == 2
    )
    assert (
        ts.n_points(start=1, end=8, include_start=False, include_end=True) == 3
    )
    assert (
        ts.n_points(start=1, end=8, include_start=True, include_end=False) == 3
    )
    assert (
        ts.n_points(start=1, end=8, include_start=True, include_end=True) == 4
    )

    ts = traces.TimeSeries()

    assert ts.n_points() == 0
    assert ts.n_points(include_start=False) == 0
    assert ts.n_points(include_end=False) == 0


def test_radd():
    ts1 = traces.TimeSeries(default=0)
    ts1[0] = 1
    ts1[2] = 0
    ts1[3] = 1
    ts1[4] = 0

    ts2 = traces.TimeSeries(default=0)
    ts2[-1] = 1
    ts2[2] = 0
    ts2[3] = 1
    ts2[4] = 0

    ts3 = ts1 + ts2

    assert list(ts3.items()) == [(-1, 1), (0, 2), (2, 0), (3, 2), (4, 0)]

    assert sum([ts1, ts2]) == ts3
    assert (1 + ts3).items() == [(t, 1 + v) for t, v in ts3]


def test_repr():
    ts = traces.TimeSeries()
    t = datetime.date(2000, 1, 1)
    for i in range(1000):
        ts[t] = i
        t += datetime.timedelta(days=i)

    assert "<..." not in repr(ts)

    assert "<..." in str(ts)


def test_moving_average_with_linear_interpolation():
    ts = traces.TimeSeries({0: 0, 10: 10})
    left = ts.moving_average(10, 10, start=0, end=10, placement="left")
    assert left[0] == (0, 0)
    linear = ts.moving_average(
        10, 10, start=0, end=10, placement="left", interpolate="linear"
    )
    assert linear[0] == (0, 5)
    assert linear[0][1] == ts.mean(0, 10, interpolate="linear")


def test_distribution_has_no_linear_interpolation():
    """A ramp has no histogram that's right, only a right mean."""
    ts = traces.TimeSeries({0: 0, 10: 10})
    with pytest.raises(TypeError):
        ts.distribution(0, 10, interpolate="linear")


def test_map_with_a_default():
    """The function isn't called for the default if one is given."""
    ts = traces.TimeSeries({0: 2, 5: 4}, default=0)
    with pytest.raises(ZeroDivisionError):
        ts.map(lambda x: 1 / x)
    for default in (traces.UNKNOWN, None, 1):
        result = ts.map(lambda x: 1 / x, default=default)
        assert result.default is default
        assert list(result.items()) == [(0, 0.5), (5, 0.25)]
    # compact compares the first measurement with the chosen default
    assert len(ts.map(lambda x: 1 / x, default=0.5, compact=True)) == 1
    assert traces.TimeSeries().map(str, default="x").default == "x"


def test_merge_with_a_default():
    """A ratio of two series that's not defined before either has a
    measurement, but is after.
    """
    a = traces.TimeSeries({1: 2, 3: 0}, default=0)
    b = traces.TimeSeries({2: 4}, default=0)
    with pytest.raises(ZeroDivisionError):
        traces.TimeSeries.merge([a, b], operation=lambda v: v[1] / v[0])
    ratio = traces.TimeSeries.merge(
        [a, b], operation=lambda v: v[0] / (v[1] or 1), default=traces.UNKNOWN
    )
    assert ratio.default is traces.UNKNOWN
    assert list(ratio.items()) == [(1, 2), (2, 0.5), (3, 0)]
    # a zero later still raises
    with pytest.raises(ZeroDivisionError):
        traces.TimeSeries.merge(
            [a, b], operation=lambda v: v[1] / v[0], default=traces.UNKNOWN
        )
    with pytest.raises(TypeError, match="only for the operation"):
        traces.TimeSeries.merge([a, b], default=0)


def test_mask_on_all_any_equals_and_unknown_intervals():
    occupied = traces.TimeSeries(
        {1: True, 3: False, 5: True, 7: False}, default=False
    )
    alarm = traces.TimeSeries({0: False, 4: True, 5: False})
    assert alarm.any(mask=occupied) is False
    assert (~alarm).all(mask=occupied) is True
    off = traces.TimeSeries(default=False)
    assert alarm.equals(off, mask=occupied) is True
    assert alarm.equals(off, 0, 10) is False
    assert traces.TimeSeries().unknown_intervals(mask=occupied) == [
        (1, 3),
        (5, 7),
    ]
    # no time selected
    never = traces.TimeSeries(default=False)
    assert alarm.all(mask=never) is True
    assert alarm.any(mask=never) is False
    # a repeated truthy measurement doesn't split an interval
    repeated = traces.TimeSeries({1: True, 2: True, 3: False}, default=False)
    assert traces.TimeSeries().unknown_intervals(mask=repeated) == [(1, 3)]
    # a mask that isn't known
    with pytest.raises(ValueError, match="mask"):
        alarm.equals(
            off, 0, 10, mask=traces.TimeSeries({0: True, 5: traces.UNKNOWN})
        )


def test_include_start_and_end():
    switch = traces.TimeSeries({0: False, 5: True, 10: False})
    assert switch.n_points(5, 10) == 1
    assert switch.n_points(5, 10, include_start=False) == 0
    assert switch.n_points(5, 10, include_end=True) == 2
    off = traces.TimeSeries({0: False})
    assert switch.any(0, 5) is False
    assert switch.any(0, 5, include_end=True) is True
    assert switch.all(5, 10) is True
    assert switch.all(5, 10, include_end=True) is False
    assert switch.equals(off, 0, 5) is True
    assert switch.equals(off, 0, 5, include_end=True) is False
    # the end of time adds nothing
    assert switch.all(5, include_end=True) is False
    assert list(switch.rising_edges(5, 10, include_start=False)) == []
    assert list(switch.falling_edges(5, 10, include_end=True)) == [
        (10, True, False)
    ]
    assert switch.sample(5, 0, 10, include_end=False) == [(0, False), (5, True)]
    assert switch.sample(5, 0, 10, include_start=False) == [
        (5, True),
        (10, False),
    ]


def test_include_end_with_unknown_at_the_end():
    ts = traces.TimeSeries({0: True, 5: traces.UNKNOWN})
    assert ts.all(0, 5) is True
    with pytest.raises(ValueError, match="include_end"):
        ts.all(0, 5, include_end=True)
    assert ts.all(0, 5, include_end=True, unknown="exclude") is True
    assert ts.all(0, 5, include_end=True, unknown="propagate") is traces.UNKNOWN


def test_remove_points_from_interval_with_ends():
    ts = traces.TimeSeries({0: 0, 5: 5, 10: 10})
    ts.remove_points_from_interval(0, 10, include_start=False)
    assert list(ts) == [(0, 0), (10, 10)]
    ts = traces.TimeSeries({0: 0, 5: 5, 10: 10})
    ts.remove_points_from_interval(5, 10, include_end=True)
    assert list(ts) == [(0, 0)]


def test_events_between_with_ends():
    events = traces.EventSeries([1, 1, 4, 5, 5])
    assert events.events_between(1, 5) == 5
    assert events.events_between(1, 5, include_start=False) == 3
    assert events.events_between(1, 5, include_end=False) == 3
    assert (
        events.events_between(1, 5, include_start=False, include_end=False) == 1
    )
