"""The examples in ``docs/principles.md``, one test for each principle.

The property tests compare everything with a reference model. These are
the decisions themselves, small enough to read as examples.
"""

import math
import operator
import pickle
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from traces import UNKNOWN, EventSeries, Histogram, TimeSeries

# a and b have the same value at all times, but different measurements
A = TimeSeries({0: 1, 10: 2})
B = TimeSeries({0: 1, 5: 1, 10: 2})


def test_1_a_record_and_a_function():
    # about the function: the same answers
    assert A[7] == B[7] == 1
    assert A.mean(0, 20) == B.mean(0, 20) == 1.5
    assert A.equals(B)
    # about the record: different answers
    assert (len(A), len(B)) == (2, 3)
    assert A != B
    # compact changes the record, never the function
    compacted = TimeSeries(B.items())
    compacted.compact()
    assert compacted == A


def test_2_what_python_does_on_its_own_describes_the_record():
    assert len(A) == 2
    assert 5 not in A
    assert 5 in B
    assert list(A) == [(0, 1), (10, 2)]
    assert [A, B].index(B) == 1
    with pytest.raises(TypeError):
        hash(A)
    assert pickle.loads(pickle.dumps(B)) == B  # noqa: S301
    assert (
        repr(TimeSeries({0: 1}, default=0)) == "TimeSeries({0: 1}, default=0)"
    )
    assert repr(A) == "TimeSeries({0: 1, 10: 2})"


def test_2_three_kinds_of_equality():
    a = TimeSeries({0: 1, 5: 2}, default=0)
    b = TimeSeries({0: 1, 3: 1, 5: 2})
    assert a != b
    assert not a.equals(b)
    assert a.equals(b, start=0)
    assert a.eq(b).items() == [(0, True), (3, True), (5, True)]
    assert a.eq(b).default is UNKNOWN
    assert TimeSeries({0: 1.0}).equals(TimeSeries({0: 1.05}), tolerance=0.1)
    assert TimeSeries({0: 1.0}).eq(1.05, tolerance=0.1)[0] is True
    assert a.ne(b, tolerance=1)[0] is False
    with pytest.raises(TypeError):
        a.equals(1)


def test_3_operators_work_time_by_time():
    temp = TimeSeries({0: 20, 10: 25}, default=18)
    assert temp + 1 == TimeSeries({0: 21, 10: 26}, default=19)
    assert 1 + temp == temp + 1
    assert (temp > 22) == TimeSeries({0: False, 10: True}, default=False)
    assert (temp > 22) == (temp > 22) == temp.gt(22)
    assert (temp >= 25) == temp.ge(25)
    assert (temp <= 20) == temp.le(20)
    assert (temp < 20) == temp.lt(20)
    assert -temp == TimeSeries({0: -20, 10: -25}, default=-18)
    assert abs(-temp) == +temp == temp
    assert ~(temp > 22) == TimeSeries({0: True, 10: False}, default=True)


@pytest.mark.parametrize(
    "function",
    [
        operator.add,
        operator.sub,
        operator.mul,
        operator.truediv,
        operator.floordiv,
        operator.mod,
        operator.pow,
        operator.and_,
        operator.or_,
        operator.xor,
    ],
)
def test_3_a_constant_is_a_series_with_only_a_default(function):
    ts = TimeSeries({0: 2, 1: 3, 4: 5}, default=3)
    constant = TimeSeries(default=2)
    assert function(ts, 2) == function(ts, constant)
    assert function(2, ts) == function(constant, ts)
    assert [t for t, _ in function(ts, 2)] == [0, 1, 4]


def test_3_defaults_are_values_and_errors_are_errors():
    a, b = TimeSeries({0: 1}, default=0), TimeSeries({0: 2}, default=0)
    with pytest.raises(ZeroDivisionError):
        a / b
    with pytest.raises(TypeError):
        TimeSeries({0: "x"}) + 1
    assert a.operation(b, operator.truediv, default=None) == TimeSeries(
        {0: 0.5}, default=None
    )
    assert (TimeSeries({10: 0}, default=1) | TimeSeries(default=0))[1] == 1


def test_3_series_and_times_are_not_constants():
    ts = TimeSeries({0: 1})
    for other in ({0: 1}, [(0, 1), (5, 2)], EventSeries([1, 2])):
        with pytest.raises(TypeError, match="TimeSeries"):
            ts + other
    # operators never change times, `shift` does
    hour = timedelta(hours=1)
    when = TimeSeries({datetime(2020, 1, 1): datetime(2020, 1, 1, 9)})
    assert (when + hour).first_key() == datetime(2020, 1, 1)
    assert when.shift(hour).first_key() == datetime(2020, 1, 1, 1)
    assert TimeSeries({0: "a"}, default="z").shift(2) == TimeSeries(
        {2: "a"}, default="z"
    )


def test_4_reducing_takes_a_time_range():
    ts = TimeSeries({0: 1, 10: 2}, default=0)
    assert ts.mean(0, 20) == 1.5
    assert ts.all(0, 20)
    assert ts.any(0, 20)
    assert not ts.all()
    for no_answer in (ts.mean, ts.distribution, lambda: ts.sample(1)):
        with pytest.raises(ValueError, match="measured_span"):
            no_answer()
    # not the measured range: a measurement that repeats a value moves it
    assert ts.measured_span() == {"start": 0, "end": 10}
    assert ts.mean(**ts.measured_span()) == 1
    longer = TimeSeries({0: 1, 10: 2, 20: 2}, default=0)
    assert longer.mean(**longer.measured_span()) == 1.5
    # a mask that is truthy for a finite time makes it finite
    mask = TimeSeries({0: True, 20: False}, default=False)
    assert ts.mean(mask=mask) == 1.5
    with pytest.raises(ValueError):
        TimeSeries().measured_span()


def test_5_no_obvious_answer_raises():
    ts = TimeSeries({0: 1})
    for call in (
        lambda: bool(ts),
        lambda: not ts,
        lambda: ts and ts,
        lambda: int(ts),
        lambda: float(ts),
        lambda: bool(UNKNOWN),
    ):
        with pytest.raises(TypeError):
            call()
    with pytest.raises(TypeError, match="is_empty"):
        bool(ts)
    assert not ts.is_empty()
    assert TimeSeries(default=1).is_empty()
    # a time has to be something that can be put in order
    for time in (None, math.nan, 1j, frozenset({1})):
        for call in (
            lambda time=time: TimeSeries({time: 1}),
            lambda time=time: ts.set(time, 1),
            lambda time=time: ts[time],
            lambda time=time: time in ts,
            lambda time=time: EventSeries([time]),
        ):
            with pytest.raises((TypeError, ValueError), match="can't be"):
                call()
    with pytest.raises(TypeError, match="None means no limit"):
        TimeSeries({None: 1}, default=0)
    # and times in one series have to be comparable with each other
    with pytest.raises(TypeError, match="fromisoformat"):
        TimeSeries({0: 1, "a": 2})
    with pytest.raises(TypeError, match="can't both be times"):
        ts.set_many({7: 4, "a": 3})
    assert ts == TimeSeries({0: 1})  # and nothing changed
    with pytest.raises(TypeError, match="time zone"):
        TimeSeries(
            {
                datetime(2020, 1, 1): 1,
                datetime(2021, 1, 1, tzinfo=timezone.utc): 2,
            }
        )
    with pytest.raises(TypeError, match="can't both be times"):
        EventSeries([1, "a"])
    # but as a start or end, None means no limit
    assert ts.unknown_intervals(None, 1) == [(-float("inf"), 0)]


def test_6_unknown_is_the_only_special_value():
    office = TimeSeries({2020: "Main St", 2024: None})
    assert office[2018] is UNKNOWN
    assert office[2025] is None
    assert office.default is UNKNOWN
    # None is an ordinary value, and the error says how to mean unknown
    readings = TimeSeries({0: 1, 5: None, 8: 2})
    for call in (
        lambda: readings + 1,
        lambda: readings < 1,
        lambda: readings.mean(0, 10),
        lambda: TimeSeries.merge([readings, readings], operation=sum),
    ):
        with pytest.raises(TypeError, match=r"ts\.replace\(None, traces"):
            call()
    with pytest.raises(TypeError) as error:
        TimeSeries({0: "a"}) + 1
    assert "replace" not in str(error.value)
    unknown = readings.replace(None, UNKNOWN)
    assert unknown == TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
    assert unknown.mean(0, 10, unknown="exclude") == pytest.approx(9 / 7)
    assert unknown.replace(UNKNOWN, 0) == TimeSeries(
        {0: 1, 5: 0, 8: 2}, default=0
    )
    assert TimeSeries({0: None}).to_bool()[0] is False
    # so is NaN, and it's the same as NaN
    nan = TimeSeries({0: 1, 5: math.nan})
    assert math.isnan(nan.mean(0, 10))
    assert nan == TimeSeries({0: 1, 5: float("nan")})
    assert nan.replace(math.nan, UNKNOWN) == TimeSeries({0: 1, 5: UNKNOWN})
    assert TimeSeries({0: None, 1: 2}).is_not_none() == TimeSeries(
        {
            0: False,
            1: True,
        }
    )


def test_6_unknown_carries_through_time_by_time():
    on = TimeSeries({0: True, 5: UNKNOWN, 8: False})
    assert on.to_bool() == on
    assert on & True == on
    assert on & False == TimeSeries(
        {0: False, 5: False, 8: False}, default=False
    )
    assert on | True == TimeSeries({0: True, 5: True, 8: True}, default=True)
    assert False & on == on & False
    assert (on ^ True)[5] is UNKNOWN
    # a function never sees UNKNOWN
    seen = []
    on.operation(1, lambda x, y: seen.append(x))
    assert UNKNOWN not in seen


def test_6_reductions_over_unknown_time():
    ts = TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
    with pytest.raises(ValueError, match='unknown="exclude"'):
        ts.mean(0, 20)
    assert ts.mean(0, 20, unknown="exclude") == pytest.approx(29 / 17)
    assert ts.mean(0, 20, unknown="propagate") is UNKNOWN
    assert ts.mean(5, 8, unknown="exclude") is UNKNOWN
    assert ts.distribution(0, 10, unknown="propagate")[UNKNOWN] == 0.3
    assert ts.unknown_intervals() == [(-float("inf"), 0), (5, 8)]
    assert ts.unknown_intervals(0, 10) == [(5, 8)]
    assert ts.is_known() == TimeSeries(
        {0: True, 5: False, 8: True}, default=False
    )
    # whether all is true doesn't depend on the unknown if one is false
    flags = TimeSeries({0: True, 5: UNKNOWN, 8: False})
    assert flags.all(0, 10, unknown="propagate") is False
    assert flags.any(0, 10, unknown="propagate") is True
    assert flags.all(0, 8, unknown="propagate") is UNKNOWN
    # and so does a mask that isn't known
    mask = TimeSeries({0: True, 5: UNKNOWN, 8: False}, default=False)
    with pytest.raises(ValueError, match="mask"):
        TimeSeries(default=1).mean(mask=mask)
    assert TimeSeries(default=1).mean(mask=mask, unknown="exclude") == 1


def test_6_merge_with_unknown():
    a = TimeSeries({0: 1, 5: UNKNOWN})
    b = TimeSeries({0: 2, 3: 4})
    assert TimeSeries.merge([a, b], operation=sum) == TimeSeries(
        {
            0: 3,
            3: 5,
            5: UNKNOWN,
        }
    )
    assert TimeSeries.merge([a, b], operation=sum, unknown="exclude") == (
        TimeSeries({0: 3, 3: 5, 5: 4})
    )
    with pytest.raises(ValueError):
        TimeSeries.merge([a, b], operation=sum, unknown="raise")


def test_6_comparing_series_matches_unknown():
    a = TimeSeries({0: 1, 5: UNKNOWN})
    b = TimeSeries({0: 1, 5: UNKNOWN})
    assert a == b
    assert a.equals(b)
    assert a.eq(b) == TimeSeries({0: True, 5: UNKNOWN})


def test_6_the_unknown_object():
    assert UNKNOWN == UNKNOWN
    assert {UNKNOWN: 1}[UNKNOWN] == 1
    assert pickle.loads(pickle.dumps(UNKNOWN)) is UNKNOWN  # noqa: S301
    assert repr(UNKNOWN) == "UNKNOWN"
    for call in (
        lambda: UNKNOWN + 1,
        lambda: UNKNOWN < 1,
        lambda: bool(UNKNOWN),
    ):
        with pytest.raises(TypeError):
            call()
    assert Histogram([1, UNKNOWN]).mean() is UNKNOWN
    assert Histogram().mean() is UNKNOWN
    with pytest.raises(TypeError, match="value_transform"):
        TimeSeries({0: UNKNOWN}).to_json()


def test_7_one_option_one_name():
    ts = TimeSeries({0: 1, 5: 1, 10: 2})
    for call in (
        lambda unknown: ts.mean(0, 10, unknown=unknown),
        lambda unknown: TimeSeries.merge([ts], operation=sum, unknown=unknown),
    ):
        with pytest.raises(ValueError, match="unknown"):
            call("ignore")
    # unknown is only for the operation
    with pytest.raises(TypeError, match="only for the operation"):
        TimeSeries.merge([ts], unknown="raise")


def test_8_defaults_keep_information():
    a = TimeSeries({0: 1, 5: 1, 10: 2})
    b = TimeSeries({0: 0, 3: 0})
    assert [t for t, _ in a + b] == [0, 3, 5, 10]
    assert [t for t, _ in a.sum(b, compact=True)] == [0, 10]
    assert [t for t, _ in TimeSeries.merge([a, b])] == [0, 3, 5, 10]
    assert [t for t, _ in TimeSeries.merge([a, b], compact=True)] == [0, 10]
    assert list(a.iterperiods(0, 10)) == [(0, 5, 1), (5, 10, 1)]
    assert list(a.iterperiods(0, 10, compact=True)) == [(0, 10, 1)]
    # the right values with extra measurements
    assert (a + b) - b != a
    assert ((a + b) - b).equals(a)


def test_9_interpolation_is_previous_unless_asked_for():
    ts = TimeSeries({0: 0, 10: 10})
    assert ts[5] == 0
    assert ts.get(5, interpolate="linear") == 5
    assert ts.mean(0, 10, interpolate="linear") == 5
    assert (ts + 0)[5] == 0
    # compact only knows "previous", so it can change a linear answer
    ts = TimeSeries({0: 0, 1: 0, 2: 2})
    assert ts.get(0.5, interpolate="linear") == 0
    ts.compact()
    assert ts.get(0.5, interpolate="linear") == 0.5
    # next to UNKNOWN, a straight line isn't known
    assert TimeSeries({0: 0, 2: UNKNOWN}).get(1, "linear") is UNKNOWN


NEW_YORK = ZoneInfo("America/New_York")
SPRING = datetime(2020, 3, 8, tzinfo=NEW_YORK)
FALL = datetime(2020, 11, 1, tzinfo=NEW_YORK)
HOUR = timedelta(hours=1)


@pytest.mark.parametrize("day, hours", [(SPRING, 23), (FALL, 25)])
def test_durations_are_real_time(day, hours):
    """A day on which the clocks change has 23 or 25 hours."""
    next_day = day + timedelta(days=1)
    ts = TimeSeries({day: 0, day + 12 * HOUR: 1, next_day: 0})
    span = ts.measured_span()
    assert ts.distribution(**span, normalized=False).total() == hours * 3600
    assert ts.mean(**span) == 12 / hours
    in_utc = TimeSeries({t.astimezone(timezone.utc): v for t, v in ts})
    utc_span = in_utc.measured_span()
    assert ts.mean(**span, interpolate="linear") == in_utc.mean(
        **utc_span, interpolate="linear"
    )
    assert [h.total() for h in ts.bin("days", **span).values()] == [
        hours * 3600
    ]
    samples = ts.sample(HOUR, **span)
    assert len(samples) == hours + 1
    assert all(t.tzinfo is NEW_YORK for t, _ in samples)
    assert [(t.astimezone(timezone.utc), v) for t, v in samples] == (
        in_utc.sample(HOUR, **utc_span)
    )
    assert list(EventSeries([day, next_day]).iter_interevent_times()) == [
        hours * HOUR
    ]
