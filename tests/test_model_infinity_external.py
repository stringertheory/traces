"""Compare traces.inf with float("inf")."""

import datetime
import math
import operator
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from traces import inf
from traces.infinity import Infinity, is_infinite

from .strategies_external import NAN, any_values, axes, ticks

SIGNS = st.sampled_from([1, -1])
NUMBERS = st.one_of(
    st.sampled_from([0, 0.0, 1, -1, 1.0, -1.0, 0.5, -0.5, 2, -2, True, False]),
    st.integers(-(10**30), 10**30),
    st.floats(),
    st.fractions(-10, 10, max_denominator=9),
    st.floats(-100, 100).map(np.float64),
    st.integers(-100, 100).map(np.int64),
    st.just(inf),
    st.just(-inf),
)
ARITHMETIC = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "**": operator.pow,
}
COMPARISONS = [
    operator.eq,
    operator.ne,
    operator.lt,
    operator.le,
    operator.gt,
    operator.ge,
]


def infinities(sign):
    """The Infinity and the float with that sign."""
    return Infinity(sign > 0), sign * math.inf


def result_as_float(function, *arguments):
    """The result for floats, or None if it's an error or NaN."""
    try:
        result = function(*[float(x) for x in arguments])
    except (TypeError, ZeroDivisionError, OverflowError):
        return None
    return None if result != result else result


def check(function, *arguments):
    """The result is the same as that of floats. Where they have none
    there is an error.
    """
    expected = result_as_float(function, *arguments)
    if expected is None:
        with pytest.raises((TypeError, ZeroDivisionError)):
            function(*arguments)
    else:
        result = function(*arguments)
        assert float(result) == expected


@pytest.mark.parametrize("symbol", ARITHMETIC)
@given(sign=SIGNS, x=NUMBERS)
def test_arithmetic(symbol, sign, x):
    """Infinity plus, minus, times, divided by or to the power of a number
    is the same as with floats, on both sides of the operator.
    """
    infinity, _ = infinities(sign)
    check(ARITHMETIC[symbol], infinity, x)
    check(ARITHMETIC[symbol], x, infinity)


@given(SIGNS, NUMBERS)
def test_division_of_infinity_that_rounds_down(sign, x):
    """A number divided by infinity and rounded down is 0 or -1."""
    infinity, _ = infinities(sign)
    check(operator.floordiv, x, infinity)


@given(SIGNS, NUMBERS)
def test_infinity_divided_and_rounded_down(sign, x):
    """Infinity divided by a number is infinite, also rounded down. That's
    the one difference with floats, which give NaN.
    """
    infinity, as_float = infinities(sign)
    if x == 0 or is_infinite(x) or x != x:
        with pytest.raises((TypeError, ZeroDivisionError)):
            infinity // x
    else:
        assert infinity // x == as_float / float(x)


@given(SIGNS, NUMBERS)
def test_remainder(sign, x):
    """The remainder of dividing by infinity is the same as with floats."""
    infinity, _ = infinities(sign)
    check(operator.mod, infinity, x)
    check(operator.mod, x, infinity)


@given(SIGNS)
def test_signs_and_conversions(sign):
    """Minus, plus, abs, bool, float and text are those of a float."""
    infinity, as_float = infinities(sign)
    assert float(infinity) == as_float
    assert float(-infinity) == -as_float
    assert float(+infinity) == as_float
    assert float(abs(infinity)) == math.inf
    assert bool(infinity) is infinity.__nonzero__() is True
    assert str(infinity) == repr(infinity) == str(as_float)
    assert infinity.positive is (sign > 0)
    assert Infinity() == inf


@given(SIGNS, st.integers(-5, 5).filter(bool))
def test_old_names_of_division(sign, x):
    """The names for division of Python 2 do the same as the new ones."""
    infinity, _ = infinities(sign)
    assert infinity.__div__(x) == infinity / x
    assert infinity.__rdiv__(x) == x / infinity


@given(SIGNS, st.one_of(NUMBERS, st.just(NAN)))
def test_comparisons_with_numbers(sign, x):
    """Every comparison with a number, also with NaN and with infinity
    itself, is the same as with floats.
    """
    infinity, as_float = infinities(sign)
    for compare in COMPARISONS:
        assert compare(infinity, x) == compare(as_float, float(x))
        assert compare(x, infinity) == compare(float(x), as_float)


MOMENTS = st.one_of(
    axes().flatmap(lambda axis: ticks().map(axis.time)),
    axes().flatmap(lambda axis: ticks().map(axis.duration)),
    st.dates(),
    st.just(np.datetime64("2020-01-01T00:00:00", "s")),
    st.just(np.timedelta64(5, "s")),
    st.decimals(allow_nan=False, allow_infinity=False),
)


@given(SIGNS, MOMENTS)
def test_comparisons_with_times(sign, x):
    """Every datetime, date, Timestamp and duration is before infinity and
    after minus infinity.
    """
    infinity, _ = infinities(sign)
    for compare in COMPARISONS:
        assert compare(infinity, x) == compare(sign, 0)
        assert compare(x, infinity) == compare(0, sign)


@given(SIGNS)
def test_not_a_time_has_no_order(sign):
    """NaT is like NaN: not before, after or equal to infinity."""
    infinity, _ = infinities(sign)
    for compare in COMPARISONS:
        expected = compare is operator.ne
        assert compare(infinity, pd.NaT) == expected
        assert compare(pd.NaT, infinity) == expected


@given(st.data())
def test_sorting(data):
    """Infinities go to both ends when you sort times or numbers."""
    axis = data.draw(axes())
    some_times = [axis.time(t) for t in data.draw(st.lists(ticks()))]
    result = data.draw(st.permutations([inf, *some_times, -inf]))
    assert sorted(result) == [-inf, *sorted(some_times), inf]
    assert min(result) == -inf
    assert max(result) == inf


@given(NUMBERS, SIGNS)
def test_equal_things_have_equal_hashes(x, sign):
    """Something equal to infinity finds the same entry of a dict."""
    infinity, as_float = infinities(sign)
    assert hash(infinity) == hash(as_float) == hash(Infinity(sign > 0))
    assert (x in {infinity: 1}) == (float(x) == as_float)
    assert (infinity in {x: 1}) == (float(x) == as_float)


@given(st.one_of(NUMBERS, any_values(), MOMENTS, st.just(pd.NaT)))
def test_is_infinite(x):
    """Only plus and minus infinity are infinite, of any type."""
    infinite = (
        isinstance(x, Infinity)
        or (isinstance(x, float) and math.isinf(x))
        or (isinstance(x, Decimal) and x.is_infinite())
    )
    assert is_infinite(x) == infinite


@given(SIGNS)
def test_timetuple(sign):
    """Python lets an object with a timetuple decide how it compares with
    a datetime. There is no time in it.
    """
    infinity, _ = infinities(sign)
    assert infinity.timetuple() == ()
    assert infinity != datetime.datetime(2020, 1, 1)


@pytest.mark.parametrize("symbol", [s for s in ARITHMETIC if s != "*"])
@given(sign=SIGNS, x=st.sampled_from([None, "", "5", (1,)]))
def test_arithmetic_with_other_things_is_refused(symbol, sign, x):
    """There is no sum, ratio or power of infinity and something that isn't
    a number: a float raises TypeError too.
    """
    infinity, _ = infinities(sign)
    with pytest.raises(TypeError):
        ARITHMETIC[symbol](infinity, x)
    with pytest.raises(TypeError):
        ARITHMETIC[symbol](x, infinity)


@given(SIGNS, st.sampled_from([None, "", "5", (1,)]))
def test_multiplication_with_other_things_is_refused(sign, x):
    """There is no product of infinity and something that isn't a number."""
    infinity, _ = infinities(sign)
    with pytest.raises(TypeError):
        infinity * x
    with pytest.raises(TypeError):
        x * infinity
