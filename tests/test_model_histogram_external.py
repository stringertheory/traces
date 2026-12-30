"""Compare Histogram with a plain list of (value, count)."""

import copy
import datetime
import math
import pickle
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from traces import UNKNOWN, Histogram
from traces.histogram import UnhashableType, UnorderableElements

from .reference_model import (
    add_up,
    is_nan,
    number,
    observed,
    quantile,
    weighted_mean,
    weighted_variance,
)
from .strategies_external import (
    NAN,
    any_values,
    close,
    largest,
    numbers,
    other_values,
    same,
    same_histogram,
)

COUNTS = st.one_of(
    st.integers(0, 4),
    st.integers(1, 10**6),
    st.sampled_from([0.0, 0.1, 0.5, 2.5]),
    st.floats(0.01, 1000),
    st.fractions(0, 5, max_denominator=6),
)
ALPHAS = st.sampled_from([0, 0.5, 0.25, 0.1, Fraction(1, 3)])
SMALLEST_COUNTS = st.sampled_from([None, None, 1, 0.5, 0.01, 100])
STATISTICS = {
    "mean": lambda h: h.mean(),
    "variance": lambda h: h.variance(),
    "standard_deviation": lambda h: h.standard_deviation(),
    "min": lambda h: h.min(),
    "max": lambda h: h.max(),
    "median": lambda h: h.median(),
    "quantile": lambda h: h.quantile(0.3, alpha=0),
}


@st.composite
def histograms(draw, values, counts=COUNTS, min_size=0):
    """A Histogram and the rows it's made from."""
    data = draw(st.dictionaries(values, counts, min_size=min_size, max_size=6))
    return Histogram.from_dict(data), list(data.items())


def as_dict(items):
    """A dict of counts, where NaN is the same value every time."""
    return {NAN if is_nan(value) else value: n for value, n in items}


def positive(rows):
    return [(v, n) for v, n in rows if n > 0]


def expected_mean(rows):
    return weighted_mean(positive(rows))


def scale_of(rows):
    return largest([v for v, _ in rows])


# -- the container ----------------------------------------------------------


@given(st.lists(any_values(), max_size=10))
def test_constructor_counts_each_value(data):
    """Histogram(data) counts how often each value is in the data."""
    histogram = Histogram(iter(data))
    rows = add_up([(value, 1) for value in data])
    assert same_histogram(histogram, rows)
    assert histogram.total() == len(data)


@given(st.dictionaries(any_values(), COUNTS, max_size=8), any_values())
def test_container_is_like_a_dict(data, other):
    """Everything you can look up is the same as in a plain dict, except
    that the count of an unknown value is 0.
    """
    histogram = Histogram.from_dict(data)
    assert len(histogram) == len(data)
    assert bool(histogram) == bool(data)
    assert as_dict(histogram.items()) == data
    assert list(histogram.keys()) == list(histogram)
    assert [k for k, _ in histogram.items()] == list(histogram)
    assert [n for _, n in histogram.items()] == list(histogram.values())
    for key in [*data, other]:
        assert (key in histogram) == (key in data)
        assert histogram[key] == data.get(key, 0)
    assert len(histogram) == len(data)  # looking up doesn't add anything


@given(st.lists(st.tuples(any_values(), COUNTS), max_size=10))
def test_setting_counts(assignments):
    """The last count that is set for a value is the one that is kept."""
    histogram, expected = Histogram(), {}
    for key, count in assignments:
        histogram[key] = count
        expected[key] = count
        assert as_dict(histogram.items()) == expected


@given(st.lists(st.sampled_from(["nan", "1", "2"]), max_size=8))
def test_all_nan_are_the_same_value(names):
    """Every NaN counts as the same value, whatever object it is."""
    histogram = Histogram(float(name) for name in names)
    assert histogram[float("nan")] == names.count("nan")
    assert (float("nan") in histogram) == ("nan" in names)
    assert len(histogram) == len(set(names))


@given(histograms(any_values()))
def test_repr(pair):
    """The repr shows every value with its count."""
    histogram, rows = pair
    names = {
        "Histogram": Histogram.from_dict,
        "Fraction": Fraction,
        "UNKNOWN": UNKNOWN,
    }
    result = eval(repr(histogram), {**names, "nan": NAN})  # noqa: PGH001, S307
    assert as_dict(result.items()) == dict(rows)


@given(histograms(numbers()))
def test_keys_are_in_order(pair):
    """Iterating over numbers goes from the smallest to the largest."""
    histogram, rows = pair
    assert list(histogram) == sorted(value for value, _ in rows)


@given(
    histograms(any_values()),
    histograms(any_values()),
    st.booleans(),
)
def test_equality(pair_a, pair_b, copy):
    """Histograms are equal when they have the same counts."""
    a, rows_a = pair_a
    b, rows_b = pair_b
    if copy:
        rows_b = rows_a[::-1]
        b = Histogram.from_dict(dict(rows_b))
    equal = dict(rows_a) == dict(rows_b)
    assert (a == b) is equal
    assert (a != b) is (not equal)
    assert a != dict(rows_a)


WIDTHS = st.sampled_from([1, 2, 10, 1000, 0.1, 0.5, 2.5, Fraction(1, 3)])


def start_of_bin(value, width):
    """The k * width with k * width <= value < (k + 1) * width, in the
    arithmetic of value and width.
    """
    k = math.floor(Fraction(value) / Fraction(width))
    while k * width > value:
        k -= 1
    while (k + 1) * width <= value:
        k += 1
    return k * width


@given(histograms(numbers(unknown=True, nan=True)), WIDTHS)
def test_bin(pair, width):
    """Each value moves to the start of its bin, at whole multiples of the
    width, and the counts in each bin add up. NaN and UNKNOWN stay.
    """
    histogram, rows = pair
    expected = add_up(
        [
            (v if v is UNKNOWN or is_nan(v) else start_of_bin(v, width), n)
            for v, n in rows
        ]
    )
    assert same_histogram(histogram.bin(width), expected)
    assert as_dict(histogram.items()) == as_dict(rows)


@given(
    st.lists(
        st.fractions(-50, 50, max_denominator=4),
        min_size=2,
        max_size=6,
        unique=True,
    ),
    st.data(),
)
def test_bin_with_edges(edges, data):
    """Each value moves to the edge that starts its bin; a value outside
    of the edges raises.
    """
    edges = sorted(edges)
    values = st.one_of(numbers(), st.sampled_from(edges))
    histogram, rows = data.draw(histograms(values))
    if any(not edges[0] <= v < edges[-1] for v, _ in rows):
        with pytest.raises(ValueError, match="isn't in a bin"):
            histogram.bin(edges)
        return
    expected = add_up([(max(e for e in edges if e <= v), n) for v, n in rows])
    assert same_histogram(histogram.bin(edges), expected)


@given(histograms(any_values()), histograms(any_values()))
def test_add(pair_a, pair_b):
    """Adding two histograms adds the counts of each value, and doesn't
    change the originals.
    """
    a, rows_a = pair_a
    b, rows_b = pair_b
    expected = add_up(rows_a + rows_b)
    assert same_histogram(a + b, expected)
    assert same_histogram(a.add(b), expected)
    assert as_dict(a.items()) == dict(rows_a)
    assert as_dict(b.items()) == dict(rows_b)


@given(histograms(any_values()))
def test_total_and_normalized(pair):
    """The total is the sum of the counts, also those of None and NaN, and
    normalized divides every count by it.
    """
    histogram, rows = pair
    total = sum(number(n) for _, n in rows)
    assert close(histogram.total(), total)
    assume(total or not rows)
    result = histogram.normalized()
    assert len(result) == len(rows)
    assert same_histogram(result, rows, normalized=True)
    assert as_dict(histogram.items()) == dict(rows)


@given(
    st.lists(any_values(), max_size=3),
    st.recursive(
        st.builds(list),
        lambda inner: st.one_of(
            st.lists(inner, max_size=2), st.tuples(inner), st.builds(set)
        ),
    ),
)
def test_unhashable_values_are_refused(data, bad):
    """A list or set can't be counted, and trying to leaves the histogram
    as it was.
    """
    histogram = Histogram(data)
    before = list(histogram.items())
    with pytest.raises(UnhashableType):
        Histogram([*data, bad])
    with pytest.raises(UnhashableType):
        histogram[bad]
    with pytest.raises(UnhashableType):
        histogram[bad] = 1
    assert list(histogram.items()) == before


@pytest.mark.parametrize("kind", [datetime.datetime, pd.Timestamp])
@given(order=st.permutations([0, 1]))
def test_naive_and_aware_datetimes_can_be_counted(kind, order):
    """Values without an order can be counted, whatever their type."""
    values = [
        kind(2020, 1, 1),
        kind(2020, 1, 1, tzinfo=datetime.timezone.utc),
    ]
    histogram = Histogram([values[i] for i in order])
    assert histogram.total() == 2


@given(st.lists(st.sampled_from([pd.NA, None, 1]), max_size=5))
def test_pandas_na_can_be_counted(data):
    """pd.NA is counted like any other value."""
    histogram = Histogram(data)
    assert histogram.total() == len(data)


# -- statistics -------------------------------------------------------------


@given(histograms(numbers(unknown=True)))
def test_mean(pair):
    """The mean is the sum of value times count, over the sum of counts.
    It is UNKNOWN if UNKNOWN is counted, or if nothing is.
    """
    histogram, rows = pair
    assert close(histogram.mean(), expected_mean(rows), scale_of(rows))


@given(histograms(numbers(unknown=True)))
def test_variance_and_standard_deviation(pair):
    """The variance is the mean squared distance to the mean, and the
    standard deviation is its square root.
    """
    histogram, rows = pair
    expected = weighted_variance(rows)
    # the square of a tiny number is rounded to 0
    scale = number(scale_of(rows)) ** 2 + Fraction(1, 10**280)
    assert close(histogram.variance(), expected, scale)
    deviation = histogram.standard_deviation()
    if expected is UNKNOWN:
        assert deviation is UNKNOWN
    else:
        assert deviation >= 0
        assert close(deviation**2, expected, scale)


@given(
    st.dictionaries(
        st.integers(-1000, 1000), st.integers(1, 5), min_size=1, max_size=6
    ),
    st.sampled_from([0, 10**9]),
)
def test_variance_does_not_depend_on_an_offset(data, offset):
    """Adding the same number to every value doesn't change the variance."""
    moved = Histogram.from_dict({v + offset: n for v, n in data.items()})
    expected = weighted_variance(list(data.items()))
    assert close(moved.variance(), expected, 1e-3)


@given(
    st.dictionaries(
        st.integers(-1000, 1000), st.integers(1, 5), min_size=1, max_size=6
    )
)
def test_variance_of_large_integers(data):
    """The variance of e.g. nanosecond timestamps is the same as that of
    the same numbers around zero.
    """
    offset = 1700000000000000000
    moved = Histogram.from_dict({v + offset: n for v, n in data.items()})
    expected = weighted_variance(list(data.items()))
    assert close(moved.variance(), expected)


@given(histograms(numbers(unknown=True)), st.booleans())
def test_min_and_max(pair, include_zero):
    """The smallest and largest value, only counting those with a zero
    count if include_zero, or UNKNOWN if UNKNOWN is counted.
    """
    histogram, rows = pair
    values = [
        v for v, n in rows if v is not UNKNOWN and (n > 0 or include_zero)
    ]
    unknown = histogram[UNKNOWN] != 0 or not values
    smallest = UNKNOWN if unknown else min(values)
    largest = UNKNOWN if unknown else max(values)
    assert histogram.min(include_zero=include_zero) == smallest
    assert histogram.max(include_zero=include_zero) == largest
    if not include_zero:
        assert histogram.min() == smallest
        assert histogram.max() == largest


@pytest.mark.parametrize("name", STATISTICS)
@given(pair=histograms(numbers(unknown=True)))
def test_nan_spreads(name, pair):
    """If NaN was observed, every statistic is NaN, unless UNKNOWN was
    observed too: then it is UNKNOWN.
    """
    histogram, _ = pair
    histogram[NAN] = 1
    result = STATISTICS[name](histogram)
    if histogram[UNKNOWN]:
        assert result is UNKNOWN
    else:
        assert math.isnan(result)


@pytest.mark.parametrize(
    "name",
    STATISTICS,
)
@given(
    pair=histograms(numbers(unknown=True)),
    value=st.sampled_from([NAN, math.inf, -math.inf]),
)
def test_unobserved_nan_and_infinity_do_nothing(name, pair, value):
    """A NaN or infinity with a zero count doesn't change a statistic."""
    histogram, _ = pair
    before = STATISTICS[name](histogram)
    histogram[value] = 0
    assert same(STATISTICS[name](histogram), before)


@given(
    st.dictionaries(
        st.sampled_from([-math.inf, math.inf, -1, 0, 2.5, 7]),
        st.integers(1, 3),
        min_size=1,
    ),
    st.integers(0, 16).map(lambda k: k / 16),
)
def test_infinite_values(data, q):
    """Infinite values follow the rules of floats: the statistic is
    infinite, or NaN when plus and minus infinity meet.
    """
    histogram, rows = Histogram.from_dict(data), list(data.items())
    assert histogram.min() == min(data)
    assert histogram.max() == max(data)
    assert close(histogram.mean(), weighted_mean(rows), 10)
    assert close(histogram.variance(), weighted_variance(rows), 100)
    check_quantile(histogram, rows, q, 0, None)


@given(
    st.dictionaries(
        st.sampled_from([-math.inf, math.inf, 1]),
        st.integers(1, 3),
        min_size=1,
    ),
    st.integers(0, 16).map(lambda k: k / 16),
    st.sampled_from([0.1, 0.25]),
)
def test_infinite_quantiles(data, q, alpha):
    """A quantile in the part that belongs to an infinite value is that
    value.
    """
    histogram, rows = Histogram.from_dict(data), list(data.items())
    check_quantile(histogram, rows, q, alpha, None)


@given(
    st.dictionaries(
        st.sampled_from([0, 1, 2.5, "a", "b", None, 1j]), COUNTS, max_size=5
    )
)
def test_values_without_order(data):
    """Order statistics fail if observed values can't be put in order,
    and work if they can.
    """
    histogram = Histogram.from_dict(data)
    try:
        expected = observed(list(data.items()))
    except TypeError:
        for function in (
            histogram.min,
            histogram.max,
            histogram.median,
            lambda: histogram.quantiles([0.1], alpha=0),
        ):
            with pytest.raises(UnorderableElements):
                function()
    else:
        assert histogram.min() == (expected[0][0] if expected else UNKNOWN)
        assert histogram.max() == (expected[-1][0] if expected else UNKNOWN)


# -- quantiles --------------------------------------------------------------


def check_quantile(histogram, rows, q, alpha, smallest_count):
    """The quantile is what the model says, or what it says a rounding
    error away from q, or anything between those.
    """
    got = histogram.quantile(q, alpha=alpha, smallest_count=smallest_count)
    around = [
        quantile(rows, number(q) + step, alpha, smallest_count)
        for step in (-Fraction(1, 10**12), 0, Fraction(1, 10**12))
    ]
    if UNKNOWN in around or not all(map(math.isfinite, around)):
        assert any(same(got, value) for value in around)
        return
    low, _, high = around
    margin = 1e-9 * float(
        scale_of(
            [r for r in rows if r[0] is not UNKNOWN and math.isfinite(r[0])]
        )
    )
    assert low - margin <= got <= high + margin


@given(
    histograms(numbers(unknown=True)),
    st.floats(0, 1),
    ALPHAS,
    SMALLEST_COUNTS,
)
def test_quantile(pair, q, alpha, smallest_count):
    """A quantile is what you read off the cumulative distribution."""
    histogram, rows = pair
    check_quantile(histogram, rows, q, alpha, smallest_count)


@given(
    st.lists(numbers(), min_size=1, max_size=8),
    st.integers(0, 32).map(lambda k: k / 32),
    ALPHAS,
    st.sampled_from([None, 1, 0.5]),
    st.booleans(),
)
def test_quantile_on_the_edges(values, q, alpha, smallest_count, normalized):
    """A quantile exactly on the edge between two values is what the rule
    says. All shares here can be written exactly as a float.
    """
    values = (values * 8)[: 2 ** len(values).bit_length()]
    histogram = Histogram(values)
    rows = add_up([(value, 1) for value in values])
    if normalized:
        histogram = histogram.normalized()
        rows = [(v, Fraction(n, len(values))) for v, n in rows]
        smallest_count = None
    got = histogram.quantile(q, alpha=alpha, smallest_count=smallest_count)
    expected = quantile(rows, q, alpha, smallest_count)
    assert close(got, expected, scale_of(rows))


@given(
    st.dictionaries(
        st.integers(-5, 50), st.integers(1, 9), min_size=2, max_size=6
    ),
    st.data(),
)
def test_quantile_between_two_values(data, draw):
    """With alpha=0, a share of exactly k of the n observations is halfway
    between two values, also if k / n has to be rounded.
    """
    k = draw.draw(st.integers(1, len(data) - 1))
    values = sorted(data)
    q = sum(data[v] for v in values[:k]) / sum(data.values())
    got = Histogram.from_dict(data).quantile(q, alpha=0)
    assert got == (values[k - 1] + values[k]) / 2


@given(
    st.dictionaries(
        st.integers(-5, 50), st.integers(1, 9), min_size=2, max_size=6
    ),
    st.data(),
)
def test_quantile_of_a_fraction(data, draw):
    """An exact fraction as q gives the exact answer."""
    k = draw.draw(st.integers(1, len(data) - 1))
    values = sorted(data)
    q = Fraction(sum(data[v] for v in values[:k]), sum(data.values()))
    got = Histogram.from_dict(data).quantile(q, alpha=0)
    assert got == (values[k - 1] + values[k]) / 2


@given(
    histograms(numbers(unknown=True)),
    st.lists(st.floats(0, 1), max_size=8),
    ALPHAS,
    SMALLEST_COUNTS,
)
def test_quantiles_and_median(pair, q_list, alpha, smallest_count):
    """quantiles is quantile for each q, and the median is that of 0.5."""
    histogram, _ = pair
    options = {"alpha": alpha, "smallest_count": smallest_count}
    assert histogram.quantiles(q_list, **options) == [
        histogram.quantile(q, **options) for q in q_list
    ]
    assert histogram.median(**options) == histogram.quantile(0.5, **options)
    assert histogram.median() == histogram.quantile(
        0.5, alpha=0.5, smallest_count=None
    )


@given(st.lists(numbers(), min_size=1, max_size=12))
def test_median_of_different_values(values):
    """The median of different values is the middle one, or the average of
    the two in the middle.
    """
    values = sorted(set(values))
    n = len(values)
    expected = (number(values[(n - 1) // 2]) + number(values[n // 2])) / 2
    for alpha in (0, 0.5):
        got = Histogram(values).median(alpha=alpha)
        assert close(got, expected, largest(values))


def is_float(value):
    return float(value) == value


@given(
    histograms(numbers().filter(is_float)),
    st.lists(st.floats(0, 1), min_size=2, max_size=12),
    ALPHAS,
    SMALLEST_COUNTS,
)
def test_quantile_never_decreases(pair, q_list, alpha, smallest_count):
    """A larger q never has a smaller quantile, not even by a rounding
    error, and all of them are from the minimum to the maximum.
    """
    histogram, rows = pair
    known = observed(rows)
    assume(known)
    result = histogram.quantiles(
        [0, *sorted(q_list), 1], alpha=alpha, smallest_count=smallest_count
    )
    result = [number(value) for value in result]
    assert result == sorted(result)
    assert result[0] == known[0][0]
    assert result[-1] == known[-1][0]


@given(
    st.sampled_from([1, 2**53 + 1, 1700000000000000001, Fraction(1, 3)]),
    st.sampled_from([0, 0.01, 0.5, 0.99, 1]),
    st.sampled_from([0, 0.1, 0.25, 0.5]),
)
def test_quantile_of_a_single_value(value, q, alpha):
    """Every quantile of a single value is that value, exactly."""
    assert Histogram([value, value]).quantile(q, alpha=alpha) == value


@given(
    st.dictionaries(
        st.integers(-10, 10),
        st.sampled_from([1, 1, 10**17, 1e17, 1e-3]),
        min_size=2,
        max_size=6,
    ),
    ALPHAS,
)
def test_quantiles_of_very_different_counts(data, alpha):
    """Quantile 0 is the minimum and 1 the maximum, however rare."""
    histogram = Histogram.from_dict(data)
    assert histogram.quantile(0, alpha=alpha) == min(data)
    assert histogram.quantile(1, alpha=alpha) == max(data)


@given(
    histograms(numbers()),
    st.one_of(
        st.floats(max_value=0, exclude_max=True),
        st.floats(min_value=0.5, exclude_min=True),
        st.just(NAN),
    ),
)
def test_invalid_alpha(pair, alpha):
    """An alpha that isn't from 0 to 0.5 is refused."""
    histogram, _ = pair
    with pytest.raises(ValueError):
        histogram.quantile(0.5, alpha=alpha)
    with pytest.raises(ValueError):
        histogram.median(alpha=alpha)


@given(
    histograms(numbers(), min_size=1, counts=st.integers(1, 5)),
    st.one_of(
        st.floats(max_value=0, exclude_max=True),
        st.floats(min_value=1, exclude_min=True),
    ),
    ALPHAS,
)
def test_invalid_q(pair, q, alpha):
    """A quantile that isn't from 0 to 1 is refused."""
    histogram, _ = pair
    with pytest.raises(ValueError):
        histogram.quantiles([0.5, q], alpha=alpha)


# -- other types of values --------------------------------------------------

DAY = datetime.timedelta(days=1)
BASES = st.sampled_from(
    [
        datetime.datetime(2020, 1, 1),
        datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc),
        pd.Timestamp(2020, 1, 1),
        datetime.timedelta(0),
    ]
)
DAYS = st.dictionaries(
    st.integers(-10, 10), st.integers(1, 3), min_size=1, max_size=6
)


def check_moments(base, data, k, alpha):
    q = k / 32
    histogram = Histogram.from_dict(
        {base + v * DAY: n for v, n in data.items()}
    )
    assert histogram.min() == base + min(data) * DAY
    assert histogram.max() == base + max(data) * DAY
    rows = list(data.items())
    low, high = (
        float(quantile(rows, q + step, alpha)) for step in (-1e-12, 1e-12)
    )
    second = datetime.timedelta(seconds=1)
    got = histogram.quantile(q, alpha=alpha)
    assert base + low * DAY - second <= got <= base + high * DAY + second


@given(BASES, DAYS, st.integers(0, 32), st.sampled_from([0.1, 0.25, 0.5]))
def test_quantiles_of_datetimes(base, data, k, alpha):
    """Datetimes and durations have the same quantiles as numbers."""
    check_moments(base, data, k, alpha)


@given(BASES, DAYS, st.sampled_from([0, 3, 8, 16, 24, 32]))
def test_quantiles_of_datetimes_without_interpolation(base, data, k):
    """The same with alpha=0, also for the maximum and exactly between two
    of them.
    """
    check_moments(base, data, k, alpha=0)


NUMPY_TYPES = ["int8", "uint8", "int16", "int64", "uint64", "float32"]


@pytest.mark.filterwarnings("ignore:overflow encountered:RuntimeWarning")
@pytest.mark.parametrize("name", ["mean", "variance", "median", "median 0"])
@given(data=st.data())
def test_numpy_values(name, data):
    """The statistics of a numpy array are those of the same Python
    numbers.
    """
    dtype = data.draw(st.sampled_from(NUMPY_TYPES))
    if dtype == "float32":
        low, high = -(2**20), 2**20
    else:
        low, high = np.iinfo(dtype).min, np.iinfo(dtype).max
    integers = st.one_of(
        st.integers(low, high),
        st.integers(high - 9, high),
        st.integers(low, low + 9),
    )
    values = data.draw(st.lists(integers, min_size=1, max_size=5))
    function = {
        "mean": lambda h: h.mean(),
        "variance": lambda h: h.variance(),
        "median": lambda h: h.median(),
        "median 0": lambda h: h.median(alpha=0),
    }[name]
    got = function(Histogram(np.array(values, dtype=dtype)))
    expected = function(Histogram([Fraction(v) for v in values]))
    scale = largest(values) ** (2 if name == "variance" else 1)
    assert abs(float(got) - float(expected)) <= 1e-6 * scale


@pytest.mark.parametrize("name", ["mean", "median", "median 0"])
@given(
    values=st.lists(
        st.one_of(st.floats(1e307, 1.7e308), st.floats(-1.7e308, -1e307)),
        min_size=1,
        max_size=4,
    )
)
def test_very_large_floats(name, values):
    """The average of finite numbers is finite."""
    function = {
        "mean": lambda h: h.mean(),
        "median": lambda h: h.median(),
        "median 0": lambda h: h.median(alpha=0),
    }[name]
    assert min(values) <= function(Histogram(values)) <= max(values)


@given(
    st.dictionaries(
        st.floats(allow_nan=False, allow_infinity=False),
        st.one_of(
            st.integers(1, 10),
            st.floats(1e-6, 1e6),
        ),
        min_size=1,
        max_size=4,
    )
)
def test_mean_is_between_the_values(counts):
    """Rounding never puts the mean outside the values, so the mean of
    one value is that value.
    """
    histogram = Histogram()
    for value, count in counts.items():
        histogram[value] = count
    assert min(counts) <= histogram.mean() <= max(counts)


@given(st.lists(other_values(), max_size=8))
def test_only_numbers_have_a_mean(values):
    """With anything that isn't a number there is an error, and never a
    number. None is a value like any other, so it has no mean either.
    """
    histogram = Histogram(values)
    if any(isinstance(v, str | frozenset) or v is None for v in values):
        with pytest.raises(TypeError):
            histogram.mean()
    else:
        rows = [(v, 1) for v in values]
        assert close(histogram.mean(), weighted_mean(rows), 1)


@given(histograms(numbers(unknown=True)))
def test_pickle(pair):
    """A copy has the same counts, also for NaN."""
    histogram, _ = pair
    for copied in (
        pickle.loads(pickle.dumps(histogram)),  # noqa: S301
        copy.deepcopy(histogram),
    ):
        assert len(copied) == len(histogram)
        assert all(copied[key] == n for key, n in histogram.items())
