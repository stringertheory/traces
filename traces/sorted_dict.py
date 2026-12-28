"""Lightweight sorted dictionary using dict + sorted list + bisect.

This is a very lightweight alternative to sortedcontainers.SortedDict,
but is a little faster for read operations on TimeSeries.

"""

import bisect
import itertools
import operator

from .utils import _comparison_error, check_time


def _as_dict(data):
    """Turn a mapping or an iterable of pairs into a plain dict."""
    if getattr(data, "ndim", None) == 2 and hasattr(data, "columns"):
        msg = (
            "can't use a DataFrame as data, because it's not clear which "
            "column has the values; pass one column instead, e.g. df['value']"
        )
        raise TypeError(msg)
    if getattr(data, "ndim", None) == 1 and hasattr(data, "items"):
        # a pandas Series: looking up its keys one by one would return
        # another Series for a repeated index label
        return dict(data.items())
    return dict(data)


def _check_ordered(keys):
    """Refuse keys that can't be put in order: see `utils.check_time`."""
    first = next(iter(keys), None)
    if type(first) in (int, float):
        try:
            # NaN spreads to the sum, which is the fastest way to find it
            total = sum(keys)
            if total == total and not isinstance(total, complex):
                return
        except Exception:  # noqa: S110
            # not all numbers, or too large to add up
            pass

    if not isinstance(first, frozenset):
        try:
            if all(map(operator.le, keys, keys)):
                return
        except (TypeError, ValueError):
            pass
    for key in keys:
        check_time(key)


def _reraise(error, keys, new=()):
    """Raise `error`, or one that names two keys that can't be compared."""
    explained = _comparison_error(error, itertools.chain(new, keys))
    if explained is None:
        raise error
    raise explained from error


class SortedDict:
    """A dictionary that maintains keys in sorted order.

    Uses a plain dict for O(1) key-value access and a sorted list of
    keys for ordered iteration and bisect operations.
    """

    __slots__ = ("_dict", "_keys")

    def __init__(self, data=None):
        self._dict = {}
        self._keys = []
        if data is not None:
            self.update(data)

    def update(self, data):
        if isinstance(data, SortedDict):
            new = dict(data._dict)
        else:
            new = _as_dict(data)
            _check_ordered(new)

        # sort before changing anything, so that a key that can't be
        # compared leaves this object as it was
        try:
            if not self._dict:
                self._keys = sorted(new)
                self._dict = new
                return
            old = self._dict
            if old.keys().isdisjoint(new):
                added = list(new)
            else:
                added = [k for k in new if k not in old]
            added.sort()
            if added and self._keys[-1] < added[0]:
                self._keys.extend(added)
            elif added:
                # this is fast, because both parts are in order already
                self._keys = sorted(self._keys + added)
        except TypeError as error:
            _reraise(error, self._keys, new)
        old.update(new)

    def __getitem__(self, key):
        return self._dict[key]

    def __setitem__(self, key, value):
        if key not in self._dict:
            check_time(key)
            try:
                bisect.insort(self._keys, key)
            except TypeError as error:
                _reraise(error, self._keys, [key])
        self._dict[key] = value

    def __delitem__(self, key):
        del self._dict[key]
        idx = bisect.bisect_left(self._keys, key)
        self._keys.pop(idx)

    def __contains__(self, key):
        return key in self._dict

    def __len__(self):
        return len(self._dict)

    def __bool__(self):
        return bool(self._dict)

    def __iter__(self):
        return iter(self._keys)

    def __eq__(self, other):
        if isinstance(other, SortedDict):
            return self._dict == other._dict
        return NotImplemented

    def __repr__(self):
        items = ", ".join(f"{k!r}: {v!r}" for k, v in self.items())
        return f"SortedDict({{{items}}})"

    def keys(self):
        """Return the sorted keys list (supports indexing)."""
        return self._keys

    def values(self):
        return [self._dict[k] for k in self._keys]

    def items(self):
        """Return a list of (key, value) pairs in sorted order.

        The returned list supports slicing (e.g. items()[:10]).
        """
        return [(k, self._dict[k]) for k in self._keys]

    def peekitem(self, index=-1):
        """Return the (key, value) pair at the given index."""
        k = self._keys[index]
        return (k, self._dict[k])

    def bisect_left(self, key):
        try:
            return bisect.bisect_left(self._keys, key)
        except TypeError as error:
            _reraise(error, self._keys, [key])

    def bisect_right(self, key):
        try:
            return bisect.bisect_right(self._keys, key)
        except TypeError as error:
            _reraise(error, self._keys, [key])

    def islice(self, start=None, stop=None):
        """Iterate over keys from index start to stop."""
        return iter(self._keys[start:stop])

    def _range_indices(self, minimum, maximum, inclusive=(True, True)):
        """Return (lo, hi) slice indices for keys in the given range.

        A bound of None means there is no limit on that side.
        """
        inc_min, inc_max = inclusive
        if minimum is None:
            lo = 0
        elif inc_min:
            lo = self.bisect_left(minimum)
        else:
            lo = self.bisect_right(minimum)
        if maximum is None:
            hi = len(self._keys)
        elif inc_max:
            hi = self.bisect_right(maximum)
        else:
            hi = self.bisect_left(maximum)
        return lo, hi

    def delete_range(self, minimum, maximum, inclusive=(True, True)):
        """Delete all keys in the range [minimum, maximum].

        Uses a single list slice deletion instead of per-key deletion,
        avoiding O(n) list shifts for each key.

        Args:
            minimum: Lower bound.
            maximum: Upper bound.
            inclusive: Tuple of (include_min, include_max).
        """
        lo, hi = self._range_indices(minimum, maximum, inclusive)
        if lo >= hi:
            return
        for k in self._keys[lo:hi]:
            del self._dict[k]
        del self._keys[lo:hi]

    def irange(self, minimum, maximum, inclusive=(True, True)):
        """Iterate over keys in the range [minimum, maximum].

        Args:
            minimum: Lower bound.
            maximum: Upper bound.
            inclusive: Tuple of (include_min, include_max).
        """
        lo, hi = self._range_indices(minimum, maximum, inclusive)
        return self.islice(lo, hi)
