import math

from .sorted_dict import SortedDict


class UnorderableElements(TypeError):
    pass


class UnhashableType(TypeError):
    pass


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

    def __getitem__(self, key):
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
        return key in self._d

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
        """Removes None values and calculates total."""
        clean = self._discard_value(None)
        total = clean.total()
        return clean, total

    def mean(self):
        """Mean of the distribution."""
        clean, total = self._prepare_for_stats()
        if not total:
            return None

        weighted_sum = sum(key * value for key, value in clean.items())
        return weighted_sum / total

    def variance(self):
        """Variance of the distribution."""
        clean, total = self._prepare_for_stats()
        if not total:
            return None

        mean = self.mean()
        weighted_central_moment = sum(
            count * (value - mean) ** 2 for value, count in clean.items()
        )
        return weighted_central_moment / total

    def standard_deviation(self):
        """Standard deviation of the distribution."""
        clean, total = self._prepare_for_stats()
        if not total:
            return None

        return math.sqrt(clean.variance())

    def normalized(self):
        """Return a normalized version of the histogram where the values sum
        to one.

        """
        total = self.total()
        result = Histogram()
        for value, count in self.items():
            result[value] = count / total
        return result

    def _discard_value(self, value):
        if value not in self:
            return self
        else:
            return self.__class__.from_dict(
                {k: v for k, v in self.items() if k is not value}
            )

    def _observed(self, include_zero=False):
        """List of (value, count) pairs in order of value, without None
        and without values that have a count of zero.

        If NaN is one of the values, return only that, because there is
        no order for it.
        """
        clean = self._discard_value(None)
        items = [(k, n) for k, n in clean.items() if n > 0 or include_zero]
        for key, count in items:
            if key != key:
                return [(key, count)]
        if isinstance(clean._d, dict):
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

        observed = self._observed()
        if not observed:
            return lambda q: None
        total = sum(count for _, count in observed)

        smallest_observed_count = min(count for _, count in observed)
        if smallest_count is None:
            smallest_count = smallest_observed_count
        else:
            smallest_count = min(smallest_count, smallest_observed_count)

        beta = alpha * smallest_count

        cumulative_sum = 0
        inverse = SortedDict()
        for value, count in observed:
            inverse[(cumulative_sum + beta) / total] = value
            cumulative_sum += count
            inverse[(cumulative_sum - beta) / total] = value

        # get maximum and minimum q values
        q_min = inverse.keys()[0]
        q_max = inverse.keys()[-1]

        def function(q):
            if q < 0.0 or q > 1.0:
                msg = f"invalid quantile {q}, need `0 <= q <= 1`"
                raise ValueError(msg)
            elif q < q_min:
                q = q_min
            elif q > q_max:
                q = q_max

            # there is nothing below the minimum to average with
            if q == q_min:
                return inverse[q]

            if beta > 0:
                if q in inverse:
                    result = inverse[q]
                else:
                    previous_index = inverse.bisect_left(q) - 1
                    x1 = inverse.keys()[previous_index]
                    x2 = inverse.keys()[previous_index + 1]
                    y1 = inverse[x1]
                    y2 = inverse[x2]
                    result = (y2 - y1) * (q - x1) / (x2 - x1) + y1

            else:
                if q in inverse:
                    previous_index = inverse.bisect_left(q) - 1
                    x1 = inverse.keys()[previous_index]
                    x2 = inverse.keys()[previous_index + 1]
                    y1 = inverse[x1]
                    y2 = inverse[x2]
                    result = 0.5 * (y1 + y2)
                else:
                    previous_index = inverse.bisect_left(q) - 1
                    x1 = inverse.keys()[previous_index]
                    result = inverse[x1]

            return result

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
