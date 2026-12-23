"""Property tests for operators, merging and the small functions they use.

Each one compares traces with the simple model in ``reference_model.py``:
do the calculation with plain values at every time, and with the defaults.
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

import traces
from traces import TimeSeries, decorators, operations

from .reference_model import combine, constant, unless_none
from .strategies_external import (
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
NUMBER_OR_NONE = numbers(none=True, nan=True)
OTHER_VALUE = other_values()

# numpy warns about 1 / 0, and gives infinity
pytestmark = pytest.mark.filterwarnings("ignore::RuntimeWarning")


# -- the rules for plain values ---------------------------------------------

ARITHMETIC = {
    "+": (operator.add, unless_none(operator.add)),
    "-": (operator.sub, unless_none(operator.sub)),
    "*": (operator.mul, unless_none(operator.mul)),
    "/": (operator.truediv, unless_none(operator.truediv)),
    "//": (operator.floordiv, unless_none(operator.floordiv)),
    "%": (operator.mod, unless_none(operator.mod)),
    "**": (operator.pow, unless_none(operator.pow)),
}
LOGICAL = {
    "&": (operator.and_, lambda x, y: x and y),
    "|": (operator.or_, lambda x, y: x or y),
    "^": (operator.xor, unless_none(lambda x, y: bool(x) ^ bool(y))),
}
NAMED = {
    "sum": (TimeSeries.sum, unless_none(operator.add)),
    "difference": (TimeSeries.difference, unless_none(operator.sub)),
    "multiply": (TimeSeries.multiply, unless_none(operator.mul)),
    "logical_and": (TimeSeries.logical_and, LOGICAL["&"][1]),
    "logical_or": (TimeSeries.logical_or, LOGICAL["|"][1]),
    "logical_xor": (TimeSeries.logical_xor, LOGICAL["^"][1]),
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


def assert_operation(calculate, function, models, axis):
    """`calculate()` has at each time `function` of the values of the
    models, also before the first measurement. If that's an error, then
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
    assert set(result._d.keys()) <= set(expected.times())
    for tick in EVERYWHERE:
        time = axis.time(tick)
        assert exactly(result[time], expected.at(time))
    return result


# not too large to use as an exponent
SMALL_NUMBER = st.sampled_from([
    None, 0, 1, 2, 3, -1, -2, 0.0, 0.5, -1.5, 2.0, Fraction(1, 2),
    Fraction(-3), True, False,
])  # fmt: skip
NUMPY_NUMBER = st.sampled_from([
    np.float64(0), np.float64(2.5), np.float64(-1), np.int64(0),
    np.int64(3), np.int64(-2), np.float32(0.5), np.int8(2),
])  # fmt: skip
NUMPY_BOOL = st.sampled_from([np.True_, np.False_])

# the values of a series for each operator, and constants to combine it with
VALUES = {
    **dict.fromkeys(ARITHMETIC, SMALL_NUMBER | NUMBER_OR_NONE),
    **dict.fromkeys(LOGICAL, ANY_VALUE),
    "**": SMALL_NUMBER,
}
CONSTANTS = {
    **dict.fromkeys(ARITHMETIC, VALUES["-"] | NUMPY_NUMBER),
    **dict.fromkeys(LOGICAL, ANY_VALUE | NUMPY_NUMBER | NUMPY_BOOL),
    "**": SMALL_NUMBER | NUMPY_NUMBER,
}


# -- operators --------------------------------------------------------------


@pytest.mark.parametrize("symbol", [*ARITHMETIC, *LOGICAL])
@given(data=st.data())
def test_operator(symbol, data):
    """`a + b` is the sum of the values at *every* time, also before the
    first measurement. A constant, left or right, is like a series that
    always has that value. The operands don't change.
    """
    apply, function = {**ARITHMETIC, **LOGICAL}[symbol]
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
    or None if any of them is None.
    """
    axis = data.draw(ANY_AXIS)
    values = numbers(none=True)
    both = [data.draw(pairs(axis, values, max_size=4)) for _ in range(n)]
    series = [ts for ts, _ in both]
    result = sum(iter(series) if use_iterator else series)
    if not n:
        assert result == 0
        return

    def add(*values):
        return None if None in values else sum(values)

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
    values = ANY_VALUE if "logical" in name else NUMBER_OR_NONE
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, values))
    b, model_b = data.draw(pairs(axis, values))
    x = data.draw(values)
    assert_operation(lambda: method(a, b), function, [model, model_b], axis)
    models = [model, constant(x)]
    assert_operation(lambda: method(a, x), function, models, axis)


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
    None stays None.
    """
    axis = data.draw(ANY_AXIS)
    values = VALUES["-"]
    a, model = data.draw(pairs(axis, values))
    assert_operation(
        lambda: function(a),
        unless_none(function),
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


# -- operation, to_bool and threshold ---------------------------------------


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
    for other, other_model in ((b, model_b), (x, constant(x))):
        models = [model, other_model]
        result = assert_operation(
            lambda other=other: a.operation(other, function),
            function,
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
    error, but not if it's because a default is None.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from([None, 1, 2, "a"])
    a, model = data.draw(pairs(axis, values, max_size=3))
    b, model_b = data.draw(pairs(axis, values, max_size=3))
    x = data.draw(st.sampled_from([1, 2, "a"]))
    for other, other_model in ((b, model_b), (x, constant(x))):
        assert_operation(
            lambda other=other: a.operation(other, operator.add),
            operator.add,
            [model, other_model],
            axis,
        )


def test_operation_that_fails_for_a_constant_none():
    """A constant is a series with only a default, also if it's None."""
    ts = TimeSeries(default=1)
    unknown = TimeSeries(default=None)
    assert ts.operation(unknown, operator.add).default is None
    assert ts.operation(None, operator.add).default is None


@given(st.data(), st.booleans())
def test_to_bool(data, invert):
    """`to_bool` and `~` give the truth value or the opposite, and None
    stays None. `default` replaces only the default.
    """
    axis = data.draw(ANY_AXIS)
    a, model = data.draw(pairs(axis, ANY_VALUE))
    function = unless_none(lambda v: not v if invert else bool(v))
    expected = combine(function, model)
    results = [a.to_bool(invert=invert)]
    results += [~a] if invert else [a.to_bool()]
    for result in results:
        assert same_items(result.items(), expected.points)
        assert all(v is None or type(v) is bool for _, v in result)  # noqa: E721
        assert exactly(result.default, expected.default)

    default = data.draw(ANY_VALUE)
    result = a.to_bool(invert=invert, default=default)
    assert same_items(result.items(), expected.points)
    assert exactly(result.default, default)


@given(st.data(), st.booleans())
def test_threshold(data, inclusive):
    """`threshold` is whether the value is larger (or equal), and None
    if that's not known. The limit can be another series.
    """
    axis = data.draw(ANY_AXIS)
    values = NUMBER_OR_NONE
    a, model = data.draw(pairs(axis, values))
    b, model_b = data.draw(pairs(axis, values))
    x = data.draw(values)

    def function(v, limit):
        if v is None or limit is None:
            return None
        return v >= limit if inclusive else v > limit

    for limit, limit_model in ((x, constant(x)), (b, model_b)):
        assert_operation(
            lambda limit=limit: a.threshold(limit, inclusive=inclusive),
            function,
            [model, limit_model],
            axis,
        )
    if not inclusive:
        models = [model, constant(x)]
        assert_operation(lambda: a.threshold(x), function, models, axis)


# -- merging ----------------------------------------------------------------


@st.composite
def many_pairs(draw, axis, values, max_size=4):
    n = draw(st.integers(0, max_size))
    both = [draw(pairs(axis, values, max_size=4)) for _ in range(n)]
    return [ts for ts, _ in both], [model for _, model in both]


def as_input(series, use_iterator):
    return iter(series) if use_iterator else series


def known(values):
    return [v for v in values if v is not None]


OPERATIONS = {
    "list": (None, list),
    "length": (len, len),
    "tuple": (tuple, tuple),
    "strict_sum": (
        operations.strict_sum,
        lambda v: None if None in v else sum(v),
    ),
    "ignorant_sum": (operations.ignorant_sum, lambda v: sum(known(v))),
    "ignorant max": (
        decorators.ignorant(lambda v: max(v, default=None)),
        lambda v: max(known(v), default=None),
    ),
    "never known": (lambda v: None, lambda v: None),
}


@given(st.data(), st.sampled_from(sorted(OPERATIONS)), st.booleans())
def test_merge(data, name, use_iterator):
    """`merge` has at each time the list of all values, or the operation
    of that list, and so does the default.
    """
    operation, function = OPERATIONS[name]
    axis = data.draw(ANY_AXIS)
    needs_numbers = "sum" in name or "max" in name
    values = numbers(none=True) if needs_numbers else ANY_VALUE
    series, models = data.draw(many_pairs(axis, values))
    expected = combine(lambda *values: function(list(values)), *models)

    full = TimeSeries.merge(
        as_input(series, use_iterator), compact=False, operation=operation
    )
    assert same_items(full.items(), expected.points)
    assert same(full.default, expected.default)

    result = TimeSeries.merge(
        as_input(series, use_iterator), operation=operation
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
    but not if it's because a default is None.
    """
    axis = data.draw(ANY_AXIS)
    values = st.sampled_from([0, 1, 2, 3, None, "a"])
    series, models = data.draw(many_pairs(axis, values, max_size=3))
    assert_operation(
        lambda: TimeSeries.merge(series, compact=compact, operation=sum),
        lambda *values: sum(values),
        models,
        axis,
    )


@given(st.data(), st.booleans())
def test_iter_merge(data, use_iterator):
    """`iter_merge` gives each time that anything is measured once, with
    a new list of the values of all series.
    """
    axis = data.draw(ANY_AXIS)
    series, models = data.draw(many_pairs(axis, ANY_VALUE))
    all_times = sorted({t for model in models for t in model.times()})
    expected = [(t, [m.at(t) for m in models]) for t in all_times]
    got = []
    for time, values in TimeSeries.iter_merge(as_input(series, use_iterator)):
        got.append((time, copy.copy(values)))
        values.clear()
    assert same_items(got, expected)


@given(st.data(), st.booleans())
def test_iter_merge_transitions(data, use_iterator):
    """`iter_merge_transitions` gives each measurement, in order of time
    and then of the list, with the value of that series before it.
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
    got = TimeSeries.iter_merge_transitions(as_input(series, use_iterator))
    assert same_items(got, expected)


@given(st.data(), st.booleans())
def test_count_by_value(data, use_iterator):
    """`count_by_value` has for each value how many of the series have it
    at every time. All of them together are the number of series.
    """
    axis = data.draw(ANY_AXIS)
    series, models = data.draw(many_pairs(axis, OTHER_VALUE))
    result = TimeSeries.count_by_value(as_input(series, use_iterator))
    values = {v for model in models for _, v in model.points}
    values |= {model.default for model in models}
    assert set(result) == values
    for value, counts in result.items():
        assert counts.default == [m.default for m in models].count(value)
        for tick in EVERYWHERE:
            time = axis.time(tick)
            assert counts[time] == [m.at(time) for m in models].count(value)


# -- decorators and operations ----------------------------------------------


@given(
    st.lists(numbers(none=True), max_size=6),
    st.sampled_from([list, tuple, iter]),
    st.integers(-3, 3),
)
def test_decorators(values, kind, start):
    """`ignorant` leaves out None, and `strict` gives None if there is
    any. Other arguments go to the function.
    """

    def total(numbers, start=0):
        """Docs."""
        return sum(numbers, start)

    known_values = [v for v in values if v is not None]
    complete = len(known_values) == len(values)
    for ignorant, strict in (
        (decorators.ignorant(total), decorators.strict(total)),
        (traces.operations.ignorant_sum, traces.operations.strict_sum),
    ):
        assert ignorant(kind(values)) == sum(known_values)
        assert ignorant(kind(values), start) == sum(known_values, start)
        assert ignorant(kind(values), start=start) == sum(known_values, start)
        if complete:
            assert strict(kind(values)) == sum(values)
            assert strict(kind(values), start) == sum(values, start)
            assert strict(kind(values), start=start) == sum(values, start)
        else:
            assert strict(kind(values)) is None
            assert strict(kind(values), start) is None
    assert decorators.ignorant(total).__doc__ == "Docs."
    assert decorators.strict(total).__name__ == "total"


@given(numbers(none=True), numbers(none=True))
def test_unknown_if_none(x, y):
    """`unknown_if_none` gives None if either of two values is None."""
    function = operations.unknown_if_none(operator.sub)
    expected = None if x is None or y is None else x - y
    assert exactly(function(x, y), expected)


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
