import bisect
import itertools
import math
import numbers

from .sorted_dict import SortedDict
from .utils import plain


class UnorderableElements(TypeError):
    pass


class UnhashableType(TypeError):
    pass


def _one_nan(key):
    """NaN isn't equal to itself, so use one object for all of them."""
    if key != key and isinstance(key, numbers.Real):
        return math.nan
    return key


class Histogram:
    @classmethod
    def from_dict(cls, in_dict):
        self = cls()
        for key, value in in_dict.items():
            self[key] = value
        return self

    def __init__(self, data=()):
        self._d = SortedDict()

        for datum in data:
            self[datum] += 1

    def _use_unsorted(self):
        """Switch to a plain dict when keys are unorderable."""
        if isinstance(self._d, dict):
            return
        self._d = dict(self._d.items())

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
                msg = f"Can't make histogram of unhashable type ({type(key)})"
                raise UnhashableType(msg) from error

            raise
        return result

    def __setitem__(self, key, value):
        if key != key:
            # NaN has no place in a sorted list
            key = _one_nan(key)
            self._use_unsorted()

        try:
            self._d[key] = value
        except TypeError as error:
            if "unorderable" in str(
                error
            ) or "not supported between instances of" in str(error):
                self._use_unsorted()
                self._d[key] = value
                return

            if "unhashable" in str(error):
                msg = f"Can't make histogram of unhashable type ({type(key)})"
                raise UnhashableType(msg) from error

            raise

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

    def _prepare_for_stats(self):
        """List of (value, count) without None and without zero counts,
        and the total.

        """
        clean = [
            (plain(value), plain(count))
            for value, count in self.items()
            if value is not None and count != 0
        ]
        return clean, sum(count for _, count in clean)

    def mean(self):
        """Mean of the distribution."""
        clean, total = self._prepare_for_stats()
        if not total:
            return None

        weighted_sum = sum(value * count for value, count in clean)
        return weighted_sum / total

    def variance(self):
        """Variance of the distribution."""
        clean, total = self._prepare_for_stats()
        if not total:
            return None

        mean = self.mean()
        weighted_central_moment = sum(
            count * (value - mean) ** 2 for value, count in clean
        )
        return weighted_central_moment / total

    def standard_deviation(self):
        """Standard deviation of the distribution."""
        variance = self.variance()
        return None if variance is None else math.sqrt(variance)

    def normalized(self):
        """Return a normalized version of the histogram where the values sum
        to one.

        """
        total = self.total()
        result = Histogram()
        for value, count in self.items():
            result[value] = count / total
        return result

    def _observed(self, include_zero=False):
        """List of (value, count) pairs in order of value, without None
        and without values that have a count of zero.

        If NaN is one of the values, return only that, because there is
        no order for it.
        """
        items = [
            (key, plain(count))
            for key, count in self.items()
            if key is not None and (count > 0 or include_zero)
        ]
        for key, count in items:
            if key != key:
                return [(key, count)]
        if isinstance(self._d, dict):
            try:
                items.sort(key=lambda item: item[0])
            except TypeError as error:
                msg = f"can't put the values in order: {error}"
                raise UnorderableElements(msg) from error
        return items

    def max(self, include_zero=False):
        """Maximum observed value with non-zero count."""
        items = self._observed(include_zero)
        return items[-1][0] if items else None

    def min(self, include_zero=False):
        """Minimum observed value with non-zero count."""
        items = self._observed(include_zero)
        return items[0][0] if items else None

    def _quantile_function(self, alpha=0.5, smallest_count=None):
        """Return a function that returns the quantile values for this
        histogram.

        """
        if not 0 <= alpha <= 0.5:
            msg = f"invalid alpha {alpha}, need `0 <= alpha <= 0.5`"
            raise ValueError(msg)

        observed = [(plain(v), n) for v, n in self._observed()]
        if not observed:
            return lambda q: None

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
                    return 0.5 * (values[index - 1] + values[index])
                if last[index] - q <= tolerance and index + 1 < len(values):
                    return 0.5 * (values[index] + values[index + 1])
            if q <= last[index]:
                return values[index]

            q0, q1 = last[index], first[index + 1]
            v0, v1 = values[index], values[index + 1]
            return (v1 - v0) * (q - q0) / (q1 - q0) + v0

        return function

    def median(self, alpha=0.5, smallest_count=None):
        return self.quantile(0.5, alpha=alpha, smallest_count=smallest_count)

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
        result = Histogram()
        for key, value in self.items():
            result[key] += value
        for key, value in other.items():
            result[key] += value
        return result

    __add__ = add
