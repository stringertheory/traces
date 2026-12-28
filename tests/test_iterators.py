import datetime
import pprint
import random

import pytest

from traces import UNKNOWN, TimeSeries, inf


def test_iterintervals():
    ts = TimeSeries()
    ts.set(datetime.datetime(2015, 3, 1), 1)
    ts.set(datetime.datetime(2015, 3, 2), 0)
    ts.set(datetime.datetime(2015, 3, 3), 1)
    ts.set(datetime.datetime(2015, 3, 4), 2)

    answer = [(1, 0), (0, 1), (1, 2)]
    result = []
    for (_t0, v0), (_t1, v1) in ts.iterintervals():
        result.append((v0, v1))
    assert answer == result


def test_iterperiods():
    # without start and end it's all of the time, also with no points
    ts = TimeSeries()
    assert list(ts.iterperiods()) == [(-inf, inf, UNKNOWN)]

    ts.set(datetime.datetime(2015, 3, 1), 1)
    ts.set(datetime.datetime(2015, 3, 2), 0)
    ts.set(datetime.datetime(2015, 3, 3), 1)
    ts.set(datetime.datetime(2015, 3, 4), 2)

    answer = [
        (datetime.datetime(2015, 3, 1), datetime.datetime(2015, 3, 2), 1),
        (datetime.datetime(2015, 3, 2), datetime.datetime(2015, 3, 3), 0),
        (datetime.datetime(2015, 3, 3), datetime.datetime(2015, 3, 4), 1),
    ]
    result = []
    for t0, t1, v0 in ts.iterperiods(
        start=datetime.datetime(2015, 3, 1), end=datetime.datetime(2015, 3, 4)
    ):
        result.append((t0, t1, v0))
    assert answer == result

    answer = [
        (datetime.datetime(2015, 3, 1), datetime.datetime(2015, 3, 2), 1),
        (datetime.datetime(2015, 3, 3), datetime.datetime(2015, 3, 4), 1),
    ]
    result = []
    for t0, t1, v0 in ts.iterperiods(
        start=datetime.datetime(2015, 3, 1),
        end=datetime.datetime(2015, 3, 4),
        value=1,
    ):
        result.append((t0, t1, v0))
    assert answer == result

    def filter_function(t0, t1, value):
        return bool(not value)

    answer = [
        (datetime.datetime(2015, 3, 2), datetime.datetime(2015, 3, 3), 0),
    ]
    result = []
    for t0, t1, v0 in ts.iterperiods(
        start=datetime.datetime(2015, 3, 1),
        end=datetime.datetime(2015, 3, 4),
        value=filter_function,
    ):
        result.append((t0, t1, v0))
    assert answer == result


def test_slice():
    ts = TimeSeries(default=1)
    ts[0] = 1
    ts[1] = 5
    ts[4] = 0
    ts[6] = 2

    assert list(ts.slice(0.5, 2.5).items()) == [(0.5, 1), (1, 5), (2.5, 5)]
    assert list(ts.slice(1.0, 2.5).items()) == [(1.0, 5), (2.5, 5)]
    assert list(ts.slice(-1, 1).items()) == [(-1, 1), (0, 1), (1, 5)]
    assert list(ts.slice(-1, 0.5).items()) == [(-1, 1), (0, 1), (0.5, 1)]

    pytest.raises(ValueError, ts.slice, 2.5, 0)


def make_random_timeseries():
    length = random.randint(1, 10)
    result = TimeSeries()
    t = 0
    for _i in range(length):
        t += random.randint(0, 5)
        x = random.randint(0, 5)
        result[t] = x
    return result


def test_merge():
    # since this is random, do it a bunch of times
    for _n_trial in range(1000):
        # make a list of TimeSeries that is anywhere from 0 to 5
        # long. Each TimeSeries is of random length between 0 and 20,
        # with random time points and random values.
        ts_list = []
        for _i in range(random.randint(1, 5)):
            ts_list.append(make_random_timeseries())

        method_a = list(TimeSeries.merge(ts_list, compact=False))
        method_b = list(TimeSeries.iter_merge(ts_list))

        msg = f"{pprint.pformat(method_a)} != {pprint.pformat(method_b)}"
        assert method_a == method_b, msg


def test_single_merges():
    # a single empty time series
    ts = TimeSeries()
    assert TimeSeries.merge([ts]) == TimeSeries(default=[UNKNOWN])

    # multiple empty time series
    ts_a = TimeSeries()
    ts_b = TimeSeries()
    assert TimeSeries.merge([ts_a, ts_b]) == TimeSeries(
        default=[UNKNOWN, UNKNOWN]
    )

    # test a single time series with only one measurement
    ts = TimeSeries()
    ts[21] = 42

    merged = TimeSeries.merge([ts])

    assert list(merged.items()) == [(21, [42])]

    # test an empty time series and a time series with one measurement
    ts_a = TimeSeries()
    ts_a[21] = 42
    ts_b = TimeSeries()

    ts = TimeSeries.merge([ts_a, ts_b])
    assert ts[20] == [UNKNOWN, UNKNOWN]
    assert ts[23] == [42, UNKNOWN]

    # test an empty time series and a time series with one entry
    ts_a = TimeSeries()
    ts_a[21] = 42
    ts_a[22] = 41
    ts_a[23] = 40

    ts_b = TimeSeries()
    ts_b[20] = 1
    ts_b[22] = 2
    ts_b[24] = 3

    merged = TimeSeries.merge([ts_a, ts_b])

    assert list(merged.items()) == [
        (20, [UNKNOWN, 1]),
        (21, [42, 1]),
        (22, [41, 2]),
        (23, [40, 2]),
        (24, [40, 3]),
    ]


def test_iter_merge_transitions_empty():
    assert list(TimeSeries.iter_merge_transitions([])) == []


def test_iter_merge_transitions_single():
    ts = TimeSeries(default=0)
    ts[1] = 10
    ts[3] = 20

    result = list(TimeSeries.iter_merge_transitions([ts]))
    assert result == [
        (1, 0, 0, 10),
        (3, 0, 10, 20),
    ]


def test_iter_merge_transitions_multiple():
    ts_a = TimeSeries(default=0)
    ts_a[1] = 1
    ts_a[3] = 2

    ts_b = TimeSeries(default=0)
    ts_b[2] = 5
    ts_b[4] = 6

    result = list(TimeSeries.iter_merge_transitions([ts_a, ts_b]))
    # Should yield transitions in time order
    assert result == [
        (1, 0, 0, 1),  # ts_a: 0 -> 1
        (2, 1, 0, 5),  # ts_b: 0 -> 5
        (3, 0, 1, 2),  # ts_a: 1 -> 2
        (4, 1, 5, 6),  # ts_b: 5 -> 6
    ]


def test_iter_merge_transitions_tied_times():
    ts_a = TimeSeries(default=0)
    ts_a[1] = 10

    ts_b = TimeSeries(default=0)
    ts_b[1] = 20

    result = list(TimeSeries.iter_merge_transitions([ts_a, ts_b]))
    # Both transitions at t=1, ordered by index (priority queue)
    assert len(result) == 2
    assert result[0] == (1, 0, 0, 10)
    assert result[1] == (1, 1, 0, 20)


def test_iter_merge_transitions_preserves_previous_value():
    ts = TimeSeries(default="off")
    ts[1] = "on"
    ts[2] = "off"
    ts[3] = "on"

    result = list(TimeSeries.iter_merge_transitions([ts]))
    assert result == [
        (1, 0, "off", "on"),
        (2, 0, "on", "off"),
        (3, 0, "off", "on"),
    ]


def test_count_by_value_empty():
    assert TimeSeries.count_by_value([]) == {}


def test_count_by_value_boolean():
    ts_a = TimeSeries(default=False)
    ts_a[1] = True
    ts_a[3] = False

    ts_b = TimeSeries(default=False)
    ts_b[2] = True
    ts_b[4] = False

    ts_c = TimeSeries(default=False)
    ts_c[1] = True
    ts_c[5] = False

    result = TimeSeries.count_by_value([ts_a, ts_b, ts_c])

    assert set(result.keys()) == {True, False}

    true_ts = result[True]
    false_ts = result[False]

    # Before anything: 0 True, 3 False
    assert true_ts.default == 0
    assert false_ts.default == 3

    # t=1: ts_a and ts_c become True -> 2 True, 1 False
    assert true_ts[1] == 2
    assert false_ts[1] == 1

    # t=2: ts_b becomes True -> 3 True, 0 False
    assert true_ts[2] == 3
    assert false_ts[2] == 0

    # t=3: ts_a becomes False -> 2 True, 1 False
    assert true_ts[3] == 2
    assert false_ts[3] == 1

    # t=4: ts_b becomes False -> 1 True, 2 False
    assert true_ts[4] == 1
    assert false_ts[4] == 2

    # t=5: ts_c becomes False -> 0 True, 3 False
    assert true_ts[5] == 0
    assert false_ts[5] == 3


def test_count_by_value_multi_state():
    ts_a = TimeSeries(default="idle")
    ts_a[1] = "running"
    ts_a[3] = "idle"

    ts_b = TimeSeries(default="idle")
    ts_b[2] = "error"
    ts_b[4] = "idle"

    result = TimeSeries.count_by_value([ts_a, ts_b])

    assert result["idle"].default == 2
    assert result["running"].default == 0
    assert result["error"].default == 0

    # t=1: ts_a goes to running
    assert result["idle"][1] == 1
    assert result["running"][1] == 1

    # t=2: ts_b goes to error
    assert result["idle"][2] == 0
    assert result["running"][2] == 1
    assert result["error"][2] == 1

    # t=3: ts_a goes back to idle
    assert result["idle"][3] == 1
    assert result["running"][3] == 0

    # t=4: ts_b goes back to idle
    assert result["idle"][4] == 2
    assert result["error"][4] == 0


def test_count_by_value_single_series():
    ts = TimeSeries(default=0)
    ts[1] = 1
    ts[2] = 0

    result = TimeSeries.count_by_value([ts])

    assert result[0].default == 1
    assert result[1].default == 0
    assert result[0][1] == 0
    assert result[1][1] == 1
    assert result[0][2] == 1
    assert result[1][2] == 0
