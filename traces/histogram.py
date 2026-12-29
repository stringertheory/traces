import bisect
import functools
import itertools
import math
import numbers
from fractions import Fraction

from .sorted_dict import SortedDict
from .unknown import UNKNOWN
from .utils import _none_error, fine, pairwise, plain


class UnorderableElements(TypeError):
    pass


class UnhashableType(TypeError):
    pass


def _is_nan(key):
    try:
        return bool(key != key)
    except (TypeError, ValueError):
        # pandas.NA and arrays don't have a simple answer
        return False


def _one_nan(key):
    """NaN isn't equal to itself, so use one object for all of them."""
    if isinstance(key, numbers.Real) and _is_nan(key):
        return math.nan
    return key


def _unhashable(key):
    return UnhashableType(
        f"Can't make histogram of unhashable type ({type(key)})"
    )


def _add_up(weighted):
    """A dict of the total count of each value in (value, count) pairs."""
    counts = {}
    for value, count in weighted:
        key = _one_nan(value)
        try:
            known = key in counts
        except TypeError as error:
            raise _unhashable(key) from error
        counts[key] = counts[key] + count if known else count
    return counts


def _explain_none(method):
    """The same method, with a note on None if it fails because None is
    one of the values.

    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except TypeError as error:
            explained = _none_error(error, self.keys())
            if explained is None:
                raise
            raise explained from error

    return wrapper


def _is_finite(*values):
    return all(isinstance(v, int) or math.isfinite(v) for v in values)


def _middle(v0, v1):
    if not isinstance(v0, numbers.Number):
        # can't add up datetimes, only durations
        return v0 + fine(v1 - v0) / 2
    middle = (v0 + v1) / 2
    if isinstance(middle, float) and math.isinf(middle):
        # the sum can be too large if the middle isn't
        return v0 / 2 + v1 / 2
    return middle


def _between(v0, v1, share):
    if isinstance(v0, float | int) and isinstance(v1, float | int):
        if not _is_finite(v0):
            return v0
        if not _is_finite(v1):
            return v1
        if math.isinf(float(v1 - v0)):
            return v0 * (1 - share) + v1 * share
    return (v1 - v0) * share + v0


class Histogram:
    @classmethod
    def from_dict(cls, in_dict):
        self = cls()
        self._fill(in_dict)
        return self

    @classmethod
    def _of_weights(cls, weighted):
        """A Histogram of (value, count) pairs, adding up the counts of
        each value.
        """
        return cls.from_dict(_add_up(weighted))

    def __init__(self, data=()):
        self._d = SortedDict()
        self._fill(_add_up((datum, 1) for datum in data))

    def _fill(self, counts):
        try:
            # sorting once is much faster than one key at a time
            self._d = SortedDict(counts)
        except (TypeError, ValueError):
            # NaN, sets, or keys that can't be compared with each other
            for key, value in counts.items():
                self[key] = value

    def _use_unsorted(self):
        """Switch to a plain dict when keys are unorderable."""
        if isinstance(self._d, dict):
            return
        self._d = dict(self._d.items())

    def __setstate__(self, state):
        self.__dict__.update(state)
        if isinstance(self._d, dict):
            # NaN is another object after pickling
            self._d = {_one_nan(key): n for key, n in self._d.items()}

    def __repr__(self):
        items = ", ".join(f"{k!r}: {v!r}" for k, v in self.items())
        return f"{type(self).__name__}({{{items}}})"

    def __getitem__(self, key):
        key = _one_nan(key)
        try:
            result = self._d[key]
        except KeyError:
            result = 0
        except TypeError as error:
            if "unhashable" in str(error):
                raise _unhashable(key) from error

            raise
        return result

    def __setitem__(self, key, value):
        if _is_nan(key):
            # NaN has no place in a sorted list
            key = _one_nan(key)
            self._use_unsorted()
        elif isinstance(key, frozenset):
            # neither has a set: of two sets, both can be not smaller
            self._use_unsorted()

        try:
            self._d[key] = value
        except TypeError:
            try:
                hash(key)
            except TypeError as error:
                raise _unhashable(key) from error
            # hashable, so there is no order between this and the others
            self._use_unsorted()
            self._d[key] = value

    def __contains__(self, key):
        return _one_nan(key) in self._d

    def __len__(self):
        return len(self._d)

    def __bool__(self):
        return bool(self._d)

    def __iter__(self):
        return iter(self._d)

    def __eq__(self, other):
        if isinstance(other, Histogram):
            return dict(self.items()) == dict(other.items())
        return NotImplemented

    def __ne__(self, other):
        result = self.__eq__(other)
        if result is NotImplemented:
            return result
        return not result

    def keys(self):
        if isinstance(self._d, dict):
            return list(self._d.keys())
        return self._d.keys()

    def values(self):
        if isinstance(self._d, dict):
            return list(self._d.values())
        return self._d.values()

    def items(self):
        if isinstance(self._d, dict):
            return list(self._d.items())
        return self._d.items()

    def total(self):
        """Sum of values."""
        return sum(self.values())

    def _has_unknown(self):
        """Whether UNKNOWN is one of the values, with a count that isn't
        zero. Then every statistic is UNKNOWN, as it is if there are no
        values at all.

        """
        return self[UNKNOWN] != 0 or not any(
            count != 0 for count in self.values()
        )

    def _prepare_for_stats(self):
        """List of (value, count) without zero counts, and the total."""
        clean = [
            (plain(value), plain(count))
            for value, count in self.items()
            if count != 0
        ]
        return clean, sum(count for _, count in clean)

    @_explain_none
    def mean(self):
        """Mean of the distribution."""
        if self._has_unknown():
            return UNKNOWN
        clean, total = self._prepare_for_stats()

        weighted_sum = sum(value * count for value, count in clean)
        mean = weighted_sum / total
        if (
            isinstance(mean, float)
            and not math.isfinite(mean)
            and _is_finite(*(value for value, _ in clean))
        ):
            # the sum is too large for a float, but the mean never is
            exact = sum(Fraction(v) * Fraction(count) for v, count in clean)
            return float(exact / Fraction(total))
        if isinstance(mean, float) and all(count > 0 for _, count in clean):
            # rounding can put it just outside the values, where it never is
            lowest = min(value for value, _ in clean)
            highest = max(value for value, _ in clean)
            if mean < lowest:
                return float(lowest)
            if mean > highest:
                return float(highest)
        return mean

    @_explain_none
    def variance(self):
        """Variance of the distribution."""
        if self._has_unknown():
            return UNKNOWN
        clean, total = self._prepare_for_stats()

        # Use the difference with one of the values near the mean, because
        # the mean of large integers is rounded.
        mean = self.mean()
        center = min((value for value, _ in clean), key=lambda v: abs(v - mean))
        clean = [(value - center, count) for value, count in clean]
        mean = sum(value * count for value, count in clean) / total
        weighted_central_moment = sum(
            count * (value - mean) ** 2 for value, count in clean
        )
        return weighted_central_moment / total

    def standard_deviation(self):
        """Standard deviation of the distribution."""
        variance = self.variance()
        return UNKNOWN if variance is UNKNOWN else math.sqrt(variance)

    def normalized(self):
        """Return a normalized version of the histogram where the values sum
        to one.

        """
        total = self.total()
        return Histogram.from_dict(
            {value: count / total for value, count in self.items()}
        )

    def _observed(self, include_zero=False):
        """List of (value, count) pairs in order of value, without values
        that have a count of zero.

        If NaN is one of the values, return only that, because there is
        no order for it.
        """
        items = [
            (key, plain(count))
            for key, count in self.items()
            if count > 0 or (include_zero and key is not UNKNOWN)
        ]
        for key, count in items:
            if _is_nan(key):
                return [(key, count)]
        if isinstance(self._d, dict):
            try:
                items.sort(key=lambda item: item[0])
            except TypeError as error:
                msg = f"can't put the values in order: {error}"
                raise UnorderableElements(msg) from error
            if any(not low <= high for (low, _), (high, _) in pairwise(items)):
                msg = "can't put the values in order"
                raise UnorderableElements(msg)
        return items

    @_explain_none
    def max(self, include_zero=False):
        """Maximum observed value with non-zero count."""
        if self[UNKNOWN] != 0:
            return UNKNOWN
        items = self._observed(include_zero)
        return items[-1][0] if items else UNKNOWN

    @_explain_none
    def min(self, include_zero=False):
        """Minimum observed value with non-zero count."""
        if self[UNKNOWN] != 0:
            return UNKNOWN
        items = self._observed(include_zero)
        return items[0][0] if items else UNKNOWN

    def _quantile_function(self, alpha=0.5, smallest_count=None):  # noqa: C901
        """Return a function that returns the quantile values for this
        histogram.

        """
        if not 0 <= alpha <= 0.5:
            msg = f"invalid alpha {alpha}, need `0 <= alpha <= 0.5`"
            raise ValueError(msg)

        if self._has_unknown():
            return lambda q: UNKNOWN
        observed = [(plain(v), n) for v, n in self._observed()]

        values = [value for value, _ in observed]
        counts = [count for _, count in observed]
        smallest_observed_count = min(counts)
        if smallest_count is None:
            smallest_count = smallest_observed_count
        else:
            smallest_count = min(smallest_count, smallest_observed_count)

        beta = alpha * smallest_count

        # The value at each index is the quantile from q = first[index]
        # up to last[index]. These are lists and not a dictionary, because
        # they can round to the same number if one count is tiny.
        cumulative = [0, *itertools.accumulate(counts)]
        total = cumulative[-1]
        first = [(c + beta) / total for c in cumulative[:-1]]
        last = [(c - beta) / total for c in cumulative[1:]]

        # A sum of floats is a bit off, so 0.5 might not be exactly in the
        # middle of the counts of a normalized histogram.
        is_exact = all(isinstance(c, numbers.Rational) for c in counts)
        tolerance = 0 if is_exact else len(counts) * 2.0**-52

        def function(q):
            if not 0 <= q <= 1:
                msg = f"invalid quantile {q}, need `0 <= q <= 1`"
                raise ValueError(msg)
            if q <= first[0]:
                return values[0]
            if q >= last[-1]:
                return values[-1]

            index = bisect.bisect_right(first, q) - 1
            if beta == 0:
                # exactly between two values
                if index > 0 and q - first[index] <= tolerance:
                    return _middle(values[index - 1], values[index])
                if last[index] - q <= tolerance and index + 1 < len(values):
                    return _middle(values[index], values[index + 1])
            if q <= last[index]:
                return values[index]

            q0, q1 = last[index], first[index + 1]
            share = (q - q0) / (q1 - q0)
            return _between(values[index], values[index + 1], share)

        return function

    def median(self, alpha=0.5, smallest_count=None):
        return self.quantile(0.5, alpha=alpha, smallest_count=smallest_count)

    @_explain_none
    def quantiles(self, q_list, alpha=0.5, smallest_count=None):
        f = self._quantile_function(alpha=alpha, smallest_count=smallest_count)
        return [f(q) for q in q_list]

    def quantile(self, q, alpha=0.5, smallest_count=None):
        return self.quantiles(
            [q],
            alpha=alpha,
            smallest_count=smallest_count,
        )[0]

    def add(self, other):
        return Histogram._of_weights([*self.items(), *other.items()])

    __add__ = add
