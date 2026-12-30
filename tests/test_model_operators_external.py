"""Property tests for operators and merging.

Each one compares traces with the simple model in ``reference_model.py``:
do the calculation with plain values at every time, and with the defaults.
Where a value is UNKNOWN the result is UNKNOWN, except for `&` and `|`,
which are only UNKNOWN if the answer depends on it.
"""

import copy
import datetime
import operator
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from traces import UNKNOWN, TimeSeries

from .reference_model import (
    Model,
    combine,
    constant,
    kleene_and,
    kleene_or,
    same_value,
    unless_unknown,
)
from .strategies_external import (
    NUMBER_AXES,
    any_values,
    axes,
    close,
    largest,
    numbers,
    other_values,
    pairs,
    same,
    same_items,
    ticks,
)

EVERYWHERE = range(-2, 15)
ANY_AXIS = axes()
ANY_VALUE = any_values()
NUMBER_OR_UNKNOWN = numbers(unknown=True, nan=True)
OTHER_VALUE = other_values()

# numpy warns about 1 / 0, and gives infinity
pytestmark = pytest.mark.filterwarnings("ignore::RuntimeWarning")


# -- the rules for plain values ---------------------------------------------

ARITHMETIC = {
    "+": (operator.add, unless_unknown(operator.add)),
    "-": (operator.sub, unless_unknown(operator.sub)),
    "*": (operator.mul, unless_unknown(operator.mul)),
    "/": (operator.truediv, unless_unknown(operator.truediv)),
    "//": (operator.floordiv, unless_unknown(operator.floordiv)),
    "%": (operator.mod, unless_unknown(operator.mod)),
    "**": (operator.pow, unless_unknown(operator.pow)),
}
LOGICAL = {
    "&": (operator.and_, kleene_and),
    "|": (operator.or_, kleene_or),
    "^": (operator.xor, unless_unknown(lambda x, y: bool(x) ^ bool(y))),
}
COMPARISON = {
    "<": (operator.lt, unless_unknown(operator.lt)),
    "<=": (operator.le, unless_unknown(operator.le)),
    ">": (operator.gt, unless_unknown(operator.gt)),
    ">=": (operator.ge, unless_unknown(operator.ge)),
}
NAMED = {
    "sum": (TimeSeries.sum, unless_unknown(operator.add)),
    "difference": (TimeSeries.difference, unless_unknown(operator.sub)),
    "multiply": (TimeSeries.multiply, unless_unknown(operator.mul)),
    "logical_and": (TimeSeries.logical_and, LOGICAL["&"][1]),
    "logical_or": (TimeSeries.logical_or, LOGICAL["|"][1]),
    "logical_xor": (TimeSeries.logical_xor, LOGICAL["^"][1]),
    "lt": (TimeSeries.lt, COMPARISON["<"][1]),
    "le": (TimeSeries.le, COMPARISON["<="][1]),
    "gt": (TimeSeries.gt, COMPARISON[">"][1]),
    "ge": (TimeSeries.ge, COMPARISON[">="][1]),
}


def is_bool(value):
    return isinstance(value, (bool, np.bool_))  # noqa: UP038


def exactly(got, expected):
    """The same value, and True isn't 1."""
    return is_bool(got) is is_bool(expected) and same(got, expected)


def errors_of(function, models):
    """The types of the errors at any time, because it isn't defined which
    time is first.
    """
    moments = [[m.default for m in models]]
    moments += [
        [m.at(t) for m in models] for model in models for t in model.times()
    ]
    errors = set()
    for values in moments:
        try:
            function(*values)
        except Exception as error:
            errors.add(type(error))
    return tuple(errors)


def assert_operation(calculate, function, models, axis, compact=False):
    """`calculate()` has at each time `function` of the values of the
    models, also before the first measurement, and a measurement at each
    time that one of them has, unless `compact`. If that's an error, then
    `calculate()` raises it too.
    """
    try:
        expected = combine(function, *models)
    except Exception:
        with pytest.raises(errors_of(function, models)):
            calculate()
        return None

    result = calculate()
    assert type(result) is TimeSeries
    assert exactly(result.default, expected.default)
    if compact:
        assert set(result._d.keys()) <= set(expected.times())
    else:
        assert set(result._d.keys()) == set(expected.times())
    for tick in EVERYWHERE:
        time = axis.time(tick)
        if compact:
            # True and 1 are the same, so compact can keep either one
            assert same(result[time], expected.at(time))
        else:
            assert exactly(result[time], expected.at(time))
    return result


# not too large to use as an exponent
SMALL_NUMBER = st.sampled_from([
    UNKNOWN, 0, 1, 2, 3, -1, -2, 0.0, 0.5, -1.5, 2.0, Fraction(1, 2),
    Fraction(-3), True, False,
])  # fmt: skip
NUMPY_NUMBER = st.sampled_from([
    np.float64(0), np.float64(2.5), np.float64(-1), np.int64(0),
    np.int64(3), np.int64(-2), np.float32(0.5), np.int8(2),
])  # fmt: skip
NUMPY_BOOL = st.sampled_from([np.True_, np.False_])

# the values of a series for each operator, and constants to combine it with
VALUES = {
    **dict.fromkeys(ARITHMETIC, SMALL_NUMBER | NUMBER_OR_UNKNOWN),
    **dict.fromkeys(LOGICAL, ANY_VALUE),
    **dict.fromkeys(COMPARISON, NUMBER_OR_UNKNOWN | st.sampled_from("ab")),
    "**": SMALL_NUMBER,
}
CONSTANTS = {
    **dict.fromkeys(ARITHMETIC, VALUES["-"] | NUMPY_NUMBER),
    **dict.fromkeys(LOGICAL, ANY_VALUE | NUMPY_NUMBER | NUMPY_BOOL),
    **dict.fromkeys(COMPARISON, VALUES["<"] | NUMPY_NUMBER),
    "**": SMALL_NUMBER | NUMPY_NUMBER,
}


# -- operators --------------------------------------------------------------


@pytest.mark.parametrize("symbol", [*ARITHMETIC, *LOGICAL, *COMPARISON])
@given(data=st.data())
def test_operator(symbol, data):
    """`a + b` is the sum of the values at *every* time, also before the
    first measurement, and `a < b` is whether a is smaller at that time.
    A constant, left or right, is like a series that always has that
    value. The operands don't change.
    """
    apply, function = {**ARITHMETIC, **LOGICAL, **COMPARISON}[symbol]
    axis = data.draw(ANY_AXIS)
    a, model_a = data.draw(pairs(axis, VALUES[symbol], max_size=5))
    b, model_b = data.draw(pairs(axis, VALUES[symbol], max_size=5))
    x = data.draw(CONSTANTS[symbol])
    model_x = constant(x)
    combinations = [
        (a, b, model_a, model_b),
        (a, a, model_a, model_a),
        (a, x, model_a, model_x),
        (x, a, model_x, model_a),
    ]
    if symbol == "**" and isinstance(x, Fraction):
        # Python before 3.13 does `float(x) ** a` for this
        combinations.pop()
    for left, right, *models in combinations:
        assert_operation(
            lambda left=left, right=right: apply(left, right),
            function,
            models,
            axis,
        )
    for ts, model in ((a, model_a), (b, model_b)):
        assert same_items(ts.items(), model.points)
        assert same(ts.default, model.default)


@given(st.data(), st.integers(0, 4), st.booleans())
def test_builtin_sum(data, n, use_iterator):
    """The builtin `sum` of a list of series has the sum of the values,
    or UNKNOWN if any of them is UNKNOWN.
    """
    axis = data.draw(ANY_AXIS)
    values = numbers(unknown=True)
    both = [data.draw(pairs(axis, values, max_size=4)) for _ in range(n)]
    series = [ts for ts, _ in both]
    result = sum(iter(series) if use_iterator else series)
    if not n:
        assert result == 0
        return

    def add(*values):
        return UNKNOWN if any(v is UNKNOWN for v in values) else sum(values)

    # 0 and 0.0 are the same measurement, but adding a fraction to only one
    # of them is exact
    moments = [[m.at(axis.time(tick)) for _, m in both] for tick in EVERYWHERE]
    for tick, values in zip(EVERYWHERE, moments, strict=True):
        got = result[axis.time(tick)]
        assert close(got, add(*values), largest(values))
    defaults = [m.default for _, m in both]
    assert close(result.default, add(*defaults), largest(defaults))
    # the sum is a new series, also of only one
    result[axis.time(20)] = 1
    for ts, model in both:
        assert same_items(ts.items(), model.points)


@pytest.mark.parametrize(
    "x, y",
    [
        (datetime.timedelta(1), datetime.timedelta(2)),
        (datetime.datetime(2020, 1, 1), datetime.timedelta(2)),
        ("a", "b"),
        ([1], [2]),
    ],
    ids=["timedelta", "datetime", "str", "list"],
)
def test_add_other_values(x, y):
    """`(a + b)[t]` is `a[t] + b[t]` for anything that can be added."""
    a, b = TimeSeries({0: x}), TimeSeries({0: y})
    assert (a + b)[0] == x + y
    assert (a + y)[0] == x + y


@given(st.data(), st.sampled_from(sorted(NAMED)))
def test_named_methods(data, name):
    """`a.sum(b)`, `a.multiply(3)` and so on follow the same rules as the
    operators.
    """
    method, function = NAMED[name]
    values = ANY_VALUE if "logical" in name else NUMBER_OR_UNKNOWN
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, values))
    b, model_b = data.draw(pairs(axis, values))
    x = data.draw(values)
    compact = data.draw(st.booleans())
    for other, models in ((b, [model, model_b]), (x, [model, constant(x)])):
        assert_operation(
            lambda other=other: method(a, other, compact=compact),
            function,
            models,
            axis,
            compact,
        )


@given(st.data(), st.sampled_from([None, 0, 0.5, 2]), st.booleans())
def test_eq_and_ne(data, tolerance, compact):
    """`a.eq(b)` is whether the values are the same at each time, where
    NaN is the same as NaN and numbers at most `tolerance` apart are too.
    UNKNOWN where either is UNKNOWN; `ne` is the opposite.
    """
    axis = data.draw(ANY_AXIS)
    values = NUMBER_OR_UNKNOWN | ANY_VALUE
    a, model = data.draw(pairs(axis, values))
    b, model_b = data.draw(pairs(axis, values))
    x = data.draw(values)

    def eq(x, y):
        return same_value(x, y, tolerance)

    for other, models in ((b, [model, model_b]), (x, [model, constant(x)])):
        for method, function in (
            (a.eq, eq),
            (a.ne, lambda x, y: not eq(x, y)),
        ):
            assert_operation(
                lambda method=method, other=other: method(
                    other, tolerance=tolerance, compact=compact
                ),
                unless_unknown(function),
                models,
                axis,
                compact,
            )


@given(st.data(), st.booleans())
def test_replace(data, compact):
    """`a.replace(old, new)` has `new` at each time the value is the same
    as `old`, the default included, where NaN is the same as NaN. It can
    replace UNKNOWN, and replace a value with UNKNOWN.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from([None, 0, 1, float("nan")]) | NUMBER_OR_UNKNOWN
    a, model = data.draw(pairs(axis, values))
    old, new = data.draw(values), data.draw(values)

    def replace(value):
        return new if same_value(value, old) else value

    assert_operation(
        lambda: a.replace(old, new, compact=compact),
        replace,
        [model],
        axis,
        compact,
    )


@given(st.data())
def test_exact_values(data):
    """Decimals, timedeltas and complex numbers work like in Python."""
    axis = data.draw(ANY_AXIS)
    a_values, b_values, symbols = data.draw(
        st.sampled_from(
            [
                ([Decimal("0.1"), Decimal(3), None], [Decimal(2), 5], "+-*/%"),
                ([datetime.timedelta(1), None], [datetime.timedelta(3)], "-/%"),
                ([datetime.timedelta(1), None], [2, 3], "*/"),
                ([1j, 2 + 1j, None], [1, 2.5], "+-*/"),
            ]
        )
    )
    a, model_a = data.draw(pairs(axis, st.sampled_from(a_values)))
    b, model_b = data.draw(pairs(axis, st.sampled_from(b_values)))
    x = data.draw(st.sampled_from(b_values))
    apply, function = ARITHMETIC[data.draw(st.sampled_from(symbols))]
    for other, model in ((b, model_b), (x, constant(x))):
        assert_operation(
            lambda other=other: apply(a, other),
            function,
            [model_a, model],
            axis,
        )
        assert_operation(
            lambda other=other: apply(other, a),
            function,
            [model, model_a],
            axis,
        )


@given(st.data(), st.sampled_from([operator.neg, operator.pos, abs]))
def test_unary(data, function):
    """`-a`, `+a` and `abs(a)` change each value and the default, and
    UNKNOWN stays UNKNOWN.
    """
    axis = data.draw(ANY_AXIS)
    values = VALUES["-"]
    a, model = data.draw(pairs(axis, values))
    assert_operation(
        lambda: function(a),
        unless_unknown(function),
        [model],
        axis,
    )


@given(st.data())
def test_unary_with_other_default(data):
    """If the default isn't a number that's an error, like it is for a
    measurement.
    """
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, numbers(), st.just("unknown")))
    for function in (operator.neg, operator.pos, abs):
        assert_operation(
            lambda f=function: f(a), lambda v, f=function: f(v), [model], axis
        )


@given(st.data(), st.booleans())
def test_map(data, compact):
    """`map` applies a function to each value and the default, and UNKNOWN
    stays UNKNOWN without calling it. An error for any value is an error.
    """
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, ANY_VALUE))
    function = data.draw(
        st.sampled_from([str, bool, repr, lambda v: v * 2, lambda v: -v])
    )
    result = assert_operation(
        lambda: a.map(function, compact=compact),
        unless_unknown(function),
        [model],
        axis,
        compact=compact,
    )
    if result is None or compact:
        return
    # an explicit default replaces only the default
    default = data.draw(ANY_VALUE)
    replaced = a.map(function, default=default)
    assert same_items(replaced.items(), result.items())
    assert same(replaced.default, default)


# -- operation and to_bool ---------------------------------------------------


@given(st.data())
def test_operation(data):
    """`operation` applies any function to two series, or to a series and
    a constant, in that order. `default` replaces only the default.
    """
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, ANY_VALUE))
    b, model_b = data.draw(pairs(axis, ANY_VALUE))
    x = data.draw(ANY_VALUE)
    function = data.draw(
        st.sampled_from(
            [
                lambda x, y: (x, y),
                lambda x, y: x if x is not None else y,
                lambda x, y: x == y,
                lambda x, y: y,
            ]
        )
    )

    def never_sees_unknown(x, y):
        assert x is not UNKNOWN
        assert y is not UNKNOWN
        return function(x, y)

    for other, other_model in ((b, model_b), (x, constant(x))):
        models = [model, other_model]
        result = assert_operation(
            lambda other=other: a.operation(other, never_sees_unknown),
            unless_unknown(function),
            models,
            axis,
        )
        default = data.draw(ANY_VALUE)
        replaced = a.operation(other, function, default=default)
        assert same_items(replaced.items(), result.items())
        assert same(replaced.default, default)


@given(st.data())
def test_operation_that_fails(data):
    """If the function doesn't work for the values at any time that's an
    error, also if it's for the defaults. None is an ordinary value.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from([None, 1, 2, "a", UNKNOWN])
    a, model = data.draw(pairs(axis, values, max_size=3))
    b, model_b = data.draw(pairs(axis, values, max_size=3))
    x = data.draw(st.sampled_from([1, 2, "a"]))
    for other, other_model in ((b, model_b), (x, constant(x))):
        assert_operation(
            lambda other=other: a.operation(other, operator.add),
            unless_unknown(operator.add),
            [model, other_model],
            axis,
        )


@given(st.data(), st.booleans())
def test_to_bool(data, invert):
    """`to_bool` and `~` give the truth value or the opposite, and UNKNOWN
    stays UNKNOWN. `default` replaces only the default.
    """
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, ANY_VALUE))
    function = unless_unknown(lambda v: not v if invert else bool(v))
    expected = combine(function, model)
    results = [~a, ~a.to_bool()] if invert else [a.to_bool()]
    for result in results:
        assert same_items(result.items(), expected.points)
        assert all(v is UNKNOWN or type(v) is bool for _, v in result)  # noqa: E721
        assert exactly(result.default, expected.default)

    default = data.draw(ANY_VALUE)
    result = a.to_bool(default=default)
    if invert:
        result = ~result
        default = UNKNOWN if default is UNKNOWN else not default
    assert same_items(result.items(), expected.points)
    assert exactly(result.default, default)


# -- merging ----------------------------------------------------------------


@st.composite
def many_pairs(draw, axis, values, max_size=4):
    n = draw(st.integers(0, max_size))
    both = [draw(pairs(axis, values, max_size=4)) for _ in range(n)]
    return [ts for ts, _ in both], [model for _, model in both]


def as_input(series, use_iterator):
    return iter(series) if use_iterator else series


class Refused(Exception):
    """What the model does where merge(unknown="raise") raises."""


def merged_value(operation, unknown):
    """What `merge` has for a list of values."""

    def function(values):
        if operation is None:
            return list(values)
        known = [v for v in values if v is not UNKNOWN]
        if len(known) == len(values):
            return operation(values)
        if unknown == "raise":
            raise Refused
        if unknown == "propagate" or not known:
            return UNKNOWN
        return operation(known)

    return function


OPERATIONS = {
    "list": None,
    "length": len,
    "tuple": tuple,
    "sum": sum,
    "max": max,
    "never known": lambda v: UNKNOWN,
}


@given(
    st.data(),
    st.sampled_from(sorted(OPERATIONS)),
    st.sampled_from(["raise", "exclude", "propagate"]),
    st.booleans(),
)
def test_merge(data, name, unknown, use_iterator):
    """`merge` has at each time the list of all values, or the operation
    of that list, and so does the default. Where one is UNKNOWN, the
    operation gets the known ones with unknown="exclude", the result is
    UNKNOWN with "propagate", and it's an error with "raise".
    """
    operation = OPERATIONS[name]
    function = merged_value(operation, unknown)
    axis = data.draw(ANY_AXIS)
    values = numbers(unknown=True) if name in ("sum", "max") else ANY_VALUE
    series, models = data.draw(many_pairs(axis, values))
    # unknown is only for the operation
    options = {"operation": operation, "unknown": unknown}
    if operation is None:
        with pytest.raises(TypeError, match="only for the operation"):
            TimeSeries.merge(series, **options)
        options = {}
    try:
        expected = combine(lambda *values: function(list(values)), *models)
    except Refused:
        with pytest.raises(ValueError, match="UNKNOWN"):
            TimeSeries.merge(series, **options)
        return
    except ValueError:  # max of nothing
        return

    full = TimeSeries.merge(as_input(series, use_iterator), **options)
    assert same_items(full.items(), expected.points)
    assert same(full.default, expected.default)

    result = TimeSeries.merge(
        as_input(series, use_iterator),
        compact=True,
        **options,
    )
    assert set(result._d.keys()) <= set(expected.times())
    assert same(result.default, expected.default)
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert same(result[time], expected.at(time))
    # nothing is repeated
    for (_, v0), (_, v1) in result.iterintervals():
        assert v0 != v1


@given(st.data(), st.booleans())
def test_merge_that_fails(data, compact):
    """An operation that fails for the values at any time is an error,
    also if it's for the defaults.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from([0, 1, 2, 3, None, "a", UNKNOWN])
    series, models = data.draw(many_pairs(axis, values, max_size=3))
    assert_operation(
        lambda: TimeSeries.merge(series, compact=compact, operation=sum),
        lambda *values: merged_value(sum, "propagate")(values),
        models,
        axis,
        compact,
    )


def same_lists(a, b):
    return all(same(x, y) for x, y in zip(a, b, strict=True))


@given(st.data(), st.booleans(), st.booleans())
def test_iter_merge(data, use_iterator, compact):
    """`iter_merge` gives each time that anything is measured once, with
    a new list of the values of all series. With `compact`, only the times
    at which the list changes, starting from the list of the defaults.
    """
    axis = data.draw(ANY_AXIS)
    series, models = data.draw(many_pairs(axis, ANY_VALUE))
    all_times = sorted({t for model in models for t in model.times()})
    expected = [(t, [m.at(t) for m in models]) for t in all_times]
    if compact:
        previous, changes = [m.default for m in models], []
        for t, values in expected:
            if not same_lists(previous, values):
                changes.append((t, values))
            previous = values
        expected = changes
    got = []
    merged = TimeSeries.iter_merge(
        as_input(series, use_iterator), compact=compact
    )
    for time, values in merged:
        got.append((time, copy.copy(values)))
        values.clear()
    assert same_items(got, expected)


@given(st.data(), st.booleans(), st.booleans())
def test_iter_merge_transitions(data, use_iterator, compact):
    """`iter_merge_transitions` gives each measurement with
    `compact=False`, in order of time and then of the list, with the value
    of that series before it; by default only the changes. For one series,
    that's `iter_transitions` with the index.
    """
    axis = data.draw(ANY_AXIS)
    series, models = data.draw(many_pairs(axis, ANY_VALUE))
    expected = []
    for time in sorted({t for model in models for t in model.times()}):
        for index, model in enumerate(models):
            if time in model.times():
                before = [v for t, v in model.points if t < time]
                previous = before[-1] if before else model.default
                expected.append((time, index, previous, model.at(time)))
    if compact:
        expected = [row for row in expected if not same(row[2], row[3])]
    got = list(
        TimeSeries.iter_merge_transitions(
            as_input(series, use_iterator), compact=compact
        )
    )
    assert same_items(got, expected)
    if len(series) == 1:
        single = series[0].iter_transitions(compact=compact)
        assert same_items([(t, p, v) for t, _, p, v in got], list(single))


@given(st.data(), st.booleans(), st.booleans())
def test_count_by_value(data, use_iterator, compact):
    """`count_by_value` has for each value how many of the series have it
    at every time. All of them together are the number of series. With
    `compact`, no count repeats the one before it.
    """
    axis = data.draw(ANY_AXIS)
    series, models = data.draw(many_pairs(axis, OTHER_VALUE))
    result = TimeSeries.count_by_value(
        as_input(series, use_iterator), compact=compact
    )
    values = {v for model in models for _, v in model.points}
    values |= {model.default for model in models}
    assert set(result) == values
    for value, counts in result.items():
        assert counts.default == [m.default for m in models].count(value)
        for tick in EVERYWHERE:
            time = axis.time(tick)
            assert counts[time] == [m.at(time) for m in models].count(value)
        if compact:
            previous = counts.default
            for _, n in counts:
                assert n != previous
                previous = n


# -- shift and the rules together ------------------------------------------


@given(st.data(), st.integers(-3, 3))
def test_shift(data, n):
    """`shift` moves every measurement by the same time, and keeps the
    values and the default.
    """
    axis = data.draw(axes([*NUMBER_AXES, "naive datetime", "utc datetime"]))
    a, model = data.draw(pairs(axis, ANY_VALUE))
    delta = n * axis.unit
    expected = Model([(t + delta, v) for t, v in model.points], model.default)
    result = a.shift(delta)
    assert same_items(result.items(), expected.points)
    assert same(result.default, model.default)
    assert same_items(a.items(), model.points)


@given(st.data())
def test_operators_together(data):
    """The usual rules of algebra hold at every time."""
    axis = data.draw(ANY_AXIS)
    values = st.integers(-5, 5)
    a, _ = data.draw(pairs(axis, values))
    b, _ = data.draw(pairs(axis, values))
    time = axis.time(data.draw(ticks(-1, 13)))
    assert (a - b)[time] == (a + -b)[time] == (-(b - a))[time]
    assert (a * (b + 2))[time] == (a * b + 2 * a)[time]
    assert ((a // 3) * 3 + a % 3)[time] == a[time]
    assert (~(a & b))[time] == (~a | ~b)[time]
    assert (a ^ b)[time] == ((a | b) & ~(a & b))[time]
    assert (a < b)[time] == (~(a >= b))[time] == (b > a)[time]
    assert (a <= b)[time] == (a.lt(b) | a.eq(b))[time]
    # and the same for UNKNOWN, as far as the answer doesn't depend on it
    flags = st.sampled_from([True, False, UNKNOWN])
    p, _ = data.draw(pairs(axis, flags))
    q, _ = data.draw(pairs(axis, flags))
    assert (~(p & q))[time] is (~p | ~q)[time]
    assert (~(p | q))[time] is (~p & ~q)[time]
    assert (p & ~p | True)[time] is True
