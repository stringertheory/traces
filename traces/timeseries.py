"""A class for manipulating time series based on measurements at
unevenly-spaced times, see:

http://en.wikipedia.org/wiki/Unevenly_spaced_time_series

"""

import csv
import datetime
import decimal
import itertools
import numbers
import operator
import re
import warnings
from fractions import Fraction

from . import histogram, infinity, plot, utils
from .sorted_dict import SortedDict
from .unknown import UNKNOWN

NotGiven = object()

# types whose values can always be put in order, so a lookup needn't check
_ORDERED_TIMES = frozenset({int, datetime.datetime})

UNKNOWN_OPTIONS = ("raise", "exclude", "propagate")


def _check_unknown_option(unknown):
    if unknown not in UNKNOWN_OPTIONS:
        msg = (
            f"unknown must be one of {', '.join(map(repr, UNKNOWN_OPTIONS))}, "
            f"got {unknown!r}"
        )
        raise ValueError(msg)


def _carry_unknown(function):
    """The same function, except that it gives UNKNOWN without being
    called when one of the values is UNKNOWN.

    """

    def wrapper(*values):
        for value in values:
            if value is UNKNOWN:
                return UNKNOWN
        return _call(function, values, *values)

    return wrapper


def _call(function, values, *args):
    """`function(*args)`, with a note on None in the error if it raises a
    TypeError and one of `values` is None.

    """
    try:
        return function(*args)
    except TypeError as error:
        explained = utils._none_error(error, values)
        if explained is None:
            raise
        raise explained from error


def _and(x, y):
    """`x and y`, where UNKNOWN only matters if the answer depends on it."""
    if x is UNKNOWN:
        return y if y is not UNKNOWN and not y else UNKNOWN
    return x and y


def _or(x, y):
    """`x or y`, where UNKNOWN only matters if the answer depends on it."""
    if x is UNKNOWN:
        return y if y is not UNKNOWN and y else UNKNOWN
    return x or y


def _is_nan(value):
    return isinstance(value, numbers.Real) and value != value


def _same_value(x, y, tolerance=None):
    """Whether two values say the same thing: NaN is the same as NaN."""
    if utils.is_same(x, y) or (_is_nan(x) and _is_nan(y)):
        return True
    if tolerance is None or x is UNKNOWN or y is UNKNOWN:
        return False
    try:
        return bool(abs(x - y) <= tolerance)
    except TypeError:
        return False


def _merge_unknown_option(operation, unknown, default):
    """The `unknown` option of `merge`, which like `default` is only for
    the operation.
    """
    if operation is None and default is not NotGiven:
        msg = "merge(default=...) is only for the operation"
        raise TypeError(msg)
    if unknown is NotGiven:
        return "propagate"
    if operation is None:
        msg = (
            "merge(unknown=...) is only for the operation; without one, "
            "each list has UNKNOWN where the value of a series is unknown"
        )
        raise TypeError(msg)
    _check_unknown_option(unknown)
    return unknown


def _without_ends(times, start, end, include_start, include_end):
    """The times, without exactly `start` or `end` unless included."""
    return [
        time
        for time in times
        if (include_start or time != start) and (include_end or time != end)
    ]


def _same_values(a, b):
    """Whether two lists of values say the same thing, value by value."""
    return all(_same_value(x, y) for x, y in zip(a, b, strict=True))


def _all_merge_transitions(timeseries_list):
    """(time, index, previous_value, new_value) for every measurement of
    every series, in order of time.
    """
    timeseries_list = list(timeseries_list)

    # Flat-sort strategy: extract all transitions and sort once.
    # Faster than a heap for in-memory data due to timsort's
    # cache-friendliness and lower per-element overhead. See
    # docs/merge_strategies.rst for alternatives and tradeoffs.
    triples = []
    for index, ts in enumerate(timeseries_list):
        for t, v in ts:
            triples.append((t, index, v))
    triples.sort()

    state = [ts.default for ts in timeseries_list]
    for t, index, next_value in triples:
        previous_value = state[index]
        state[index] = next_value
        yield t, index, previous_value, next_value


def _looks_like_series(value):
    """Whether a value has times of its own, so that using it as one value
    at all times would be a mistake.

    """
    from .eventseries import EventSeries

    if isinstance(value, dict | EventSeries):
        return True
    if hasattr(value, "index") and hasattr(value, "iloc"):
        # pandas Series and DataFrame
        return True
    return (
        isinstance(value, list | tuple)
        and len(value) > 0
        and all(
            isinstance(item, list | tuple) and len(item) == 2 for item in value
        )
    )


def _check_constant(other):
    if not isinstance(other, TimeSeries) and _looks_like_series(other):
        msg = (
            f"can't use a {type(other).__name__} as a constant, because it "
            "has times of its own. Make a TimeSeries of it first: "
            "TimeSeries(data)"
        )
        raise TypeError(msg)


def _describe_span(start, end):
    first = "the beginning of time" if start == -infinity.inf else str(start)
    last = "the end of time" if end == infinity.inf else str(end)
    return f"from {first} to {last}"


def _total_duration(periods):
    total = None
    for t0, t1, *_ in periods:
        duration = _minus(t1, t0)
        total = duration if total is None else total + duration
    return total


def _no_answer_error(name, start, end, call):
    msg = (
        f"{name}() has no answer for an infinite time, here "
        f"{_describe_span(start, end)}.\n"
        "  To use the time from the first to the last measurement:  "
        f"{call.format('**ts.measured_span()')}\n"
        "  To use another range:  "
        f"{call.format('start, end')}"
    )
    return ValueError(msg)


def _unknown_error(name, start, end, unknown_periods, call, mask=False):
    what = "the value or the mask" if mask else "the value"
    t0, t1, *_ = unknown_periods[0]
    total = _total_duration(unknown_periods)
    finite = not infinity.is_infinite(start) and not infinity.is_infinite(end)
    if "..." in call:
        given = ""
    elif finite:
        given = f"{start!r}, {end!r}, "
    else:
        given = "..., "
    exclude = call.format(given + 'unknown="exclude"')
    propagate = call.format(given + 'unknown="propagate"')
    span = f"{start!r}, {end!r}" if finite else "start, end"
    msg = (
        f"{name}() {_describe_span(start, end)}: {what} is UNKNOWN for "
        f"a total of {total}, the first time {_describe_span(t0, t1)}.\n"
        f"  To leave the unknown time out:      {exclude}\n"
        f"  To get UNKNOWN back instead:        {propagate}\n"
        f"  To see where the value is unknown:  ts.unknown_intervals({span})"
    )
    return ValueError(msg)


def _unknown_mask_error(name, t0, t1):
    msg = (
        f"{name}(): the mask is UNKNOWN {_describe_span(t0, t1)}, so it "
        "isn't known whether that time counts. Give the mask a default, "
        "for example TimeSeries(data, default=False), or choose start and "
        "end where the mask is known."
    )
    return ValueError(msg)


def _compact_periods(periods):
    """Join neighbouring periods with the same value."""
    previous = None
    for t0, t1, value in periods:
        if previous is not None and _same_value(previous[2], value):
            previous = (previous[0], t1, value)
            continue
        if previous is not None:
            yield previous
        previous = (t0, t1, value)
    if previous is not None:
        yield previous


def _as_duration(value, time):
    """Convert a number of seconds or a timedelta to a duration that can
    be added to `time`.

    """
    if isinstance(time, datetime.date):
        if not isinstance(value, datetime.timedelta):
            return datetime.timedelta(seconds=float(value))
        return utils.fine(value)
    if utils.is_numpy_datetime(time):
        return _as_numpy_duration(value, time)
    if isinstance(time, decimal.Decimal) and isinstance(value, decimal.Decimal):
        return value

    value = utils.duration_to_number(value)
    if isinstance(time, decimal.Decimal):
        if isinstance(value, Fraction):
            return decimal.Decimal(value.numerator) / value.denominator
        # repr, because Decimal(0.1) is 0.1000000000000000055511151231257827
        return decimal.Decimal(repr(value))
    if isinstance(time, numbers.Integral) and isinstance(value, float):
        # adding a float to a large integer loses the last digits
        if value.is_integer():
            return int(value)
        if abs(time) >= 2**50:
            return Fraction(value)
    return value


def _half(window, start):
    """Half of a window, to be added to times like `start`."""
    if utils.is_numpy_datetime(start):
        # numpy rounds half a timedelta64 to its unit
        return utils.numpy_duration(utils.numpy_seconds(window) / 2, start)
    if isinstance(window, numbers.Real):
        # stay exact when the times are too large for a float
        half = Fraction(utils.plain(window)) / 2
        is_float = isinstance(start, float) and abs(start) >= 2**50
        if half.denominator == 1 and not is_float:
            # faster, and exact unless a float is this large
            return int(half)
        return half
    return window / 2


def _is_calendar_time(time):
    return isinstance(time, datetime.date) or utils.is_numpy_datetime(time)


def _given_edges(bins):
    """The edges of the bins, or None if `bins` is a size."""
    if isinstance(bins, str | numbers.Number | datetime.timedelta):
        return None
    if utils.is_numpy_timedelta(bins):
        return None
    try:
        edges = list(bins)
    except TypeError:
        msg = f"{bins!r} isn't a size of bins or a list of their edges"
        raise TypeError(msg) from None
    for before, after in utils.pairwise(edges):
        if not utils.real_time(before) < utils.real_time(after):
            msg = (
                "the edges of the bins have to increase, but "
                f"{before!r} is followed by {after!r}"
            )
            raise ValueError(msg)
    # the starts are the keys of the result
    by_clock = {}
    for edge in edges[:-1]:
        if edge in by_clock:
            msg = (
                f"{by_clock[edge]!r} and {edge!r} are the same time by the "
                "clock, so they can't both start a bin"
            )
            raise ValueError(msg)
        by_clock[edge] = edge
    return edges


def _edges_of_size(size, start, end):
    """The edges of bins of `size`, from the one that `start` is in to the
    one that `end` is in.

    """
    calendar = _is_calendar_time(start)
    if isinstance(size, str):
        if not calendar:
            msg = (
                f"a size like {size!r} is for dates and datetimes; for "
                "number times, use a number as the size of the bins"
            )
            raise TypeError(msg)
        unit, n_units = utils.parse_bin_size(size)
        first = utils.floor_same_type(start, unit=unit, n_units=n_units)
        return utils.bin_edges(first, end, unit, n_units)
    if isinstance(size, bool) or not isinstance(size, numbers.Number):
        msg = (
            f"{size!r} isn't a size of bins; use a unit like '6 hours' for "
            "dates and datetimes, or a number for number times"
        )
        raise TypeError(msg)
    if calendar or utils.is_numpy_timedelta(size):
        msg = (
            "for dates and datetimes, the size of the bins is a unit like "
            f"'6 hours', not {size!r}"
        )
        raise TypeError(msg)
    width = _as_duration(size, start)
    utils.check_bin_width(width)
    k = utils.multiple_below(start, width)
    edges = [k * width]
    while edges[-1] < end:
        k += 1
        edges.append(k * width)
    return edges


def _as_numpy_duration(value, time):
    """numpy adds a number to a datetime64 in the datetime64's own unit,
    which could be days or nanoseconds, so make it a timedelta64.

    """
    if utils.is_numpy_timedelta(value):
        return value
    return utils.numpy_duration(utils.duration_to_number(value), time)


def _iso_format(time):
    """A datetime as text, and any other time as it is."""
    if utils.is_numpy_datetime(time):
        return str(time)  # also ISO 8601
    if hasattr(time, "isoformat"):
        return time.isoformat()
    return time


def _minus(a, b):
    """The difference, without turning a Fraction into a float."""
    if isinstance(a, Fraction) and isinstance(b, float):
        return a - Fraction(b)
    if isinstance(a, float) and isinstance(b, Fraction):
        return Fraction(a) - b
    return a - b


def _check_whole_days(time, *durations):
    """If the times are dates, then less than a day can't be added."""
    if type(time) is datetime.date and any(
        duration % datetime.timedelta(days=1) for duration in durations
    ):
        msg = "durations must be whole days if the times are dates"
        raise ValueError(msg)


def _as_number(text):
    """Convert text that JSON uses for a number, leave any other."""
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    if re.fullmatch(r"-?([0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?|Infinity)", text):
        return float(text)
    return text


def _parse_time(text):
    """Convert ISO format to a datetime, or to a pandas Timestamp if it has
    nanoseconds and pandas is installed.

    """
    text = text.replace("Z", "+00:00")
    if re.search(r"\.\d{6}\d*[1-9]", text):
        try:
            import pandas as pd
        except ImportError:
            pass
        else:
            return pd.Timestamp(text)
    return datetime.datetime.fromisoformat(text)


def _nan_or(function, weighted):
    values = [value for value, _ in weighted]
    # NaN has no order, so max and min would depend on where it is
    return next((v for v in values if v != v), None) or function(values)


def _weighted_max(weighted):
    return _nan_or(max, weighted)


def _weighted_min(weighted):
    return _nan_or(min, weighted)


def _weighted_mean(weighted):
    total = weighted_sum = 0
    for value, duration in weighted:
        if type(value) is not float and type(value) is not int:  # noqa: E721
            value = utils.plain(value)
        weighted_sum += value * duration
        total += duration
    return weighted_sum / total


class TimeSeries:
    """A class to help manipulate and analyze time series that are the
    result of taking measurements at irregular points in time. For
    example, here would be a simple time series that starts at 8am and
    goes to 9:59am:

    >>> ts = TimeSeries()
    >>> ts['8:00am'] = 0
    >>> ts['8:47am'] = 1
    >>> ts['8:51am'] = 0
    >>> ts['9:15am'] = 1
    >>> ts['9:59am'] = 0

    The value of the time series is the last recorded measurement: for
    example, at 8:05am the value is 0 and at 8:48am the value is 1. So:

    >>> ts['8:05am']
    0

    >>> ts['8:48am']
    1

    There are also a bunch of things for operating on another time
    series: sums, difference, logical operators and such.

    """

    # Let `numpy.float64(2) * ts` use the operators of this class. Without
    # this, numpy would treat the series as an array of (time, value) rows.
    __array_ufunc__ = None

    def __init__(self, data=None, default=UNKNOWN):
        self._d = SortedDict(data)
        self.default = default

    def __getstate__(self):
        return {
            "data": self.items(),
            "default": self.default,
        }

    def __setstate__(self, state):
        self.__init__(**state)

    def __iter__(self):
        """Iterate over sorted (time, value) pairs."""
        return iter(self.items())

    def __contains__(self, time):
        """`time in ts`: whether there is a measurement at `time`."""
        if type(time) not in _ORDERED_TIMES:
            utils.check_time(time)
        return time in self._d

    def __bool__(self):
        msg = (
            "a TimeSeries has no single True or False value.\n"
            "  To check for measurements:             not ts.is_empty()\n"
            "  To check that it's true at all times:  ts.all(start, end)\n"
            "  To check that it's ever true:          ts.any(start, end)"
        )
        raise TypeError(msg)

    def _no_number(self, *args):
        msg = (
            "a TimeSeries has no single number.\n"
            "  To get the value at a time:    ts[time]\n"
            "  To get the mean over a range:  ts.mean(start, end)"
        )
        raise TypeError(msg)

    __int__ = __float__ = _no_number

    def is_empty(self):
        """Whether there are no measurements. The default isn't one."""
        return len(self) == 0

    def measured_span(self):
        """The time from the first to the last measurement, as the
        `start` and `end` that every method with a time range accepts:

            >>> ts = TimeSeries({0: 1, 10: 2})
            >>> ts.measured_span()
            {'start': 0, 'end': 10}
            >>> ts.mean(**ts.measured_span())
            1.0

        The value of the last measurement doesn't count in that range,
        because the range ends where it starts.

        """
        if self.is_empty():
            msg = "measured_span() needs at least one measurement"
            raise ValueError(msg)
        first, last = self.first_key(), self.last_key()
        if self._in_real_time()._d is not self._d:
            # with a ZoneInfo the order is by the clock, which isn't the
            # order in time if the clocks went back
            first = min(self._d, key=utils.real_time)
            last = max(self._d, key=utils.real_time)
        return {"start": first, "end": last}

    @staticmethod
    def linear_interpolate(v0, v1, t):
        if v0 is UNKNOWN or v1 is UNKNOWN:
            return UNKNOWN
        if type(v0) not in (int, float) or type(v1) not in (int, float):
            v0, v1 = utils.plain(v0), utils.plain(v1)
        if isinstance(t, decimal.Decimal):
            # from Decimal times; exact, and it can be mixed with floats
            t = Fraction(t)
        return v0 + t * (v1 - v0)

    # Whether arithmetic with the times is known to be in real time.
    _is_real_time = False

    def _in_real_time(self):
        """The same series, with times that can be subtracted.

        Python subtracts datetimes with the same ZoneInfo by what the
        clock says, which is wrong if the clocks changed in between. It
        also puts them in that order. So those are converted to UTC.
        """
        if self._is_real_time:
            return self
        first = next(iter(self._d), None)
        if first is not None and getattr(first, "tzinfo", None) is None:
            return self

        result = object.__new__(type(self))
        result.__dict__.update(self.__dict__)
        result._is_real_time = True
        if any(utils.real_time(time) is not time for time in self._d):
            result._d = SortedDict(
                (utils.real_time(time), value) for time, value in self.items()
            )
        return result

    @staticmethod
    def scaled_time(t0, t1, time):
        if isinstance(time, datetime.datetime):
            t0, t1, time = map(utils.real_time, (t0, t1, time))
        return (time - t0) / (t1 - t0)

    def _get_linear_interpolate(self, time):
        right_index = self._d.bisect_right(time)
        left_index = right_index - 1
        if left_index < 0:  # before first measurement
            return self.default
        elif right_index == len(self._d):  # after last measurement
            return self.last_value()
        else:
            left_time, left_value = self._d.peekitem(left_index)
            if time == left_time:
                # exactly at a measurement, so the next value has no say
                return left_value
            right_time, right_value = self._d.peekitem(right_index)
            t = self.scaled_time(left_time, right_time, time)
            return self.linear_interpolate(left_value, right_value, t)

    def _get_previous(self, time):
        """Get the value at the latest measurement time before 'time'.

        Args:
            time: The time at which to get the value

        Returns:
            The value at the most recent measurement time before 'time',
            or the default value if there are no measurements before 'time'
        """
        right_index = self._d.bisect_right(time)
        left_index = right_index - 1

        if right_index > 0:
            # There is at least one measurement at or before 'time'
            _, left_value = self._d.peekitem(left_index)
            return left_value
        else:
            # No measurements at or before 'time'
            return self.default

    def get(self, time, interpolate="previous"):
        """Get the value of the time series at any time point.

        This method retrieves the value at any time point, even between actual
        measurement times. The interpolation method determines how values between
        measurements are calculated.

        Args:
            time: The time at which to get the value
            interpolate (str): "previous" (default) for the value of the
                latest measurement at or before `time`, or "linear" for the
                straight line between the measurements around it.

        Returns:
            The interpolated value at the specified time

        Raises:
            ValueError: If an invalid interpolation method is specified

        Examples:
            >>> ts = TimeSeries({0: 0, 10: 10})
            >>> ts.get(5)  # the previous value
            0
            >>> ts.get(5, interpolate="linear")
            5.0
            >>> ts.get(-1)  # before the first measurement: the default
            UNKNOWN
        """
        if type(time) not in _ORDERED_TIMES:
            utils.check_time(time)
        if interpolate == "previous":
            return self._get_previous(time)
        elif interpolate == "linear":
            return self._get_linear_interpolate(time)
        else:
            msg = (
                f"unknown value '{interpolate}' for interpolate, "
                f"valid values are in [previous, linear]"
            )
            raise ValueError(msg)

    def get_item_by_index(self, index):
        """Get the (t, value) pair of the time series by index."""
        return self._d.peekitem(index)

    def last_item(self):
        """Returns the last (time, value) pair of the time series."""
        return self.get_item_by_index(-1)

    def last_key(self):
        """Returns the last time recorded in the time series"""
        return self.last_item()[0]

    def last_value(self):
        """Returns the last recorded value in the time series"""
        return self.last_item()[1]

    def first_item(self):
        """Returns the first (time, value) pair of the time series."""
        return self.get_item_by_index(0)

    def first_key(self):
        """Returns the first time recorded in the time series"""
        return self.first_item()[0]

    def first_value(self):
        """Returns the first recorded value in the time series"""
        return self.first_item()[1]

    def set(self, time, value, compact=False):
        """Set the value for the time series. If compact is True, only set the
        value if it's different from what it would be anyway, which is the
        default if there are no measurements before it.

        """
        if not compact or not _same_value(self.get(time), value):
            self._d[time] = value

    def set_many(self, data, compact=False):
        """Set many values at once from an iterable of (time, value) pairs
        or a dictionary mapping times to values.

        This is more efficient than calling set() in a loop because it
        avoids per-element bisect.insort calls.

        Args:
            data: An iterable of (time, value) pairs or a dictionary.
            compact: If True, leave out new entries that only repeat
                the value the time series already has just before that
                time. The value at any time is the same as with
                compact=False.

        """
        if not compact:
            self._d.update(data)
            return

        new = SortedDict(data)
        value = self.default
        if not self._d:
            kept = {}
            for t, new_value in new.items():
                if new_value is value:
                    continue
                if not _same_value(new_value, value):
                    kept[t] = new_value
                value = new_value
            new._dict, new._keys = kept, list(kept)
            self._d = new
            return

        times = self._d.keys()
        index = 0
        filtered = []
        for t, new_value in new.items():
            # find the value just before t, unless it's another new one
            while index < len(times) and times[index] < t:
                previous = times[index]
                if previous not in new:
                    value = self._d[previous]
                index += 1
            if t in self._d or not _same_value(new_value, value):
                filtered.append((t, new_value))
            value = new_value
        self._d.update(filtered)

    def set_interval(self, start, end, value, compact=False):
        """Sets the value for the time series within a specified time
        interval.

        Args:

            start: The start time of the interval, inclusive
            end: The end time of the interval, exclusive.
            value: The value to set within the interval.
            compact (optional): If compact is True, only set the value
                if it's different from what it would be anyway. Defaults
                to False.

        Raises:

            ValueError: If the start time is equal or after the end
            time, indicating an invalid interval.

        Example:

            >>> ts = TimeSeries(data=[(1, 5), (3, 2), (5, 4), (6, 1)])
            >>> ts.set_interval(2, 6, 3)
            >>> ts
            TimeSeries({1: 5, 2: 3, 6: 1})

        Note:

            The method sets the value over the interval by removing
            measurements points from the time series between start and
            end (exclusive), rather than changing the value of any
            intermediate points to equal the value.

        """
        utils.check_ordered(start, end)
        if start >= end:
            msg = f"start must be less than end, got start={start!r} and end={end!r}"
            raise ValueError(msg)

        end_value = self[end]

        # delete all intermediate items between start and end
        self._delete_range(start, end, inclusive=(False, False))

        self.set(start, value, compact)
        self.set(end, end_value, compact)

    def _delete_range(self, start, end, inclusive):
        if hasattr(self._d, "delete_range"):
            self._d.delete_range(start, end, inclusive=inclusive)
        else:
            for t in list(self._d.irange(start, end, inclusive=inclusive)):
                del self._d[t]

    def compact(self):
        """Convert this instance to a "compact" version: the value
        will be the same at all times, but repeated measurements are
        discarded.

        Compacting the time series can significantly reduce the length
        and memory usage for data with many repeated values.

        No arguments are required for this method, and it modifies the
        time series in place.

        Example:
          >>> ts = TimeSeries(data=[(1, 5), (2, 5), (5, 5), (6, 1)])
          >>> ts.compact()
          >>> ts
          TimeSeries({1: 5, 6: 1})

        """
        previous_value = self.default
        redundant = []
        for time, value in self:
            if _same_value(value, previous_value):
                redundant.append(time)
            previous_value = value
        for time in redundant:
            del self[time]

    def items(self):
        """ts.items() -> list of the (key, value) pairs in ts, as 2-tuples"""
        return self._d.items()

    def exists(self):
        """Deprecated: use `is_not_none()`, which has a clearer name."""
        warnings.warn(
            "The 'exists' method is deprecated. Use 'is_not_none' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.is_not_none()

    def is_not_none(self, compact=False):
        """A TimeSeries that is True where the value isn't None, and False
        where it is. `None` is an ordinary value, so where the value is
        UNKNOWN, so is the result.

            >>> ts = TimeSeries({0: "data", 1: None, 2: UNKNOWN})
            >>> ts.is_not_none()
            TimeSeries({0: True, 1: False, 2: UNKNOWN})

        """
        return self.operation(
            None, lambda value, _: value is not None, compact=compact
        )

    def is_known(self, compact=False):
        """A TimeSeries that is True where the value isn't UNKNOWN, and
        False where it is, also before the first measurement. It's never
        UNKNOWN itself.

            >>> ts = TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
            >>> ts.is_known()
            TimeSeries({0: True, 5: False, 8: True}, default=False)

        """
        result = TimeSeries(
            ((time, value is not UNKNOWN) for time, value in self.items()),
            default=self.default is not UNKNOWN,
        )
        if compact:
            result.compact()
        return result

    def unknown_intervals(self, start=None, end=None, *, mask=None):
        """List of the (start, end) of each longest stretch of time in
        which the value is UNKNOWN. Leaving out `start` or `end` means
        from the beginning or to the end of time. With `mask`, only the
        time at which the mask is truthy counts; a mask that is UNKNOWN
        raises.

            >>> ts = TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
            >>> ts.unknown_intervals()
            [(-inf, 0), (5, 8)]
            >>> ts.unknown_intervals(0, 10)
            [(5, 8)]

        """
        spans = [(start, end)]
        if mask is not None:
            spans = self._masked_periods(
                "unknown_intervals",
                -infinity.inf if start is None else start,
                infinity.inf if end is None else end,
                mask,
            )
        result = []
        for s0, s1 in spans:
            for t0, t1, value in self.iterperiods(s0, s1):
                if value is not UNKNOWN:
                    continue
                if result and result[-1][1] == t0:
                    result[-1] = (result[-1][0], t1)
                else:
                    result.append((t0, t1))
        return result

    def shift(self, delta):
        """A new TimeSeries with every measurement `delta` later (or
        earlier, if it's negative). The default stays the same.

        Operators never change times: `ts + 1` adds 1 to the values,
        `ts.shift(1)` moves them.

            >>> TimeSeries({0: "a", 5: "b"}).shift(2)
            TimeSeries({2: 'a', 7: 'b'})

        """
        if self.is_empty():
            return TimeSeries(default=self.default)
        delta = _as_duration(delta, self.first_key())
        return TimeSeries(
            ((time + delta, value) for time, value in self.items()),
            default=self.default,
        )

    def replace(self, old, new, compact=False):
        """A new TimeSeries with `new` wherever the value is `old`, the
        default included. The times stay the same.

        Use it where data says "not known" in its own way, such as None,
        NaN or -999, to turn that into UNKNOWN, or the other way around to
        fill unknown time with a value:

            >>> ts = TimeSeries({0: 1, 5: None, 8: 2})
            >>> ts.replace(None, UNKNOWN)
            TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
            >>> ts.replace(None, UNKNOWN).replace(UNKNOWN, 0)
            TimeSeries({0: 1, 5: 0, 8: 2}, default=0)

        Values match as they do when comparing series: NaN matches NaN,
        and UNKNOWN matches only UNKNOWN.

        Args:

            compact (bool): If True, leave out measurements that only
                repeat the value before them.

        """
        return self._operation(
            None,
            lambda value, _: new if _same_value(value, old) else value,
            compact=compact,
        )

    def remove(self, time):
        """Allow removal of measurements from the time series. This throws an
        error if the given time is not actually a measurement point.

        """
        try:
            del self._d[time]
        except KeyError as error:
            msg = f"no measurement at {time}"
            raise KeyError(msg) from error

    def remove_points_from_interval(
        self, start, end, *, include_start=True, include_end=False
    ):
        """Remove all measurement points within a specified time interval.

        This method removes all measurement points that fall within the interval
        [start, end), not including the end point. Unlike `remove()`, this method
        won't raise KeyError if there are no points in the interval.

        Args:
            start: The start time of the interval (inclusive). If None,
                there is no lower limit.
            end: The end time of the interval (exclusive). If None,
                there is no upper limit.
            include_start, include_end (bool): Whether to remove a
                measurement at exactly `start` (by default) and `end` (not
                by default).

        Raises:
            ValueError: If start is equal to or after end

        Examples:
            >>> ts = TimeSeries()
            >>> ts[0] = 0
            >>> ts[5] = 5
            >>> ts[10] = 10
            >>> ts.remove_points_from_interval(4, 7)
            >>> # Now ts contains only points at t=0 and t=10
        """
        utils.check_ordered(start, end)
        if start is not None and end is not None and start >= end:
            msg = f"start can't be >= end ({start} >= {end})"
            raise ValueError(msg)
        self._delete_range(start, end, inclusive=(include_start, include_end))

    def n_measurements(self):
        """Return the number of measurements in the time series."""
        return len(self._d)

    def __len__(self):
        """Number of points in the TimeSeries."""
        return self.n_measurements()

    def _default_text(self, format_value):
        if self.default is UNKNOWN:
            return ""
        return f", default={format_value(self.default)}"

    def __repr__(self):
        """Like the call that makes this series, which leaves out the
        default if it's UNKNOWN:

            >>> TimeSeries({0: 1}, default=0)
            TimeSeries({0: 1}, default=0)

        """
        items = dict(self._d.items())
        return f"{type(self).__name__}({items!r}{self._default_text(repr)})"

    def __str__(self):
        """Like `repr`, but the middle is left out if it's long."""

        def format_item(item):
            return "{!s}: {!s}".format(*item)

        MAX_LENGTH = 20
        half = MAX_LENGTH // 2

        # If we have too many items, truncate the middle section
        if len(self) > MAX_LENGTH:
            first_part = ", ".join(
                format_item(_) for _ in self._d.items()[:half]
            )
            middle_part = ", ".join(
                format_item(_) for _ in self._d.items()[half:-half]
            )
            last_part = ", ".join(
                format_item(_) for _ in self._d.items()[-half:]
            )

            truncate_string = f"<...{len(self) - MAX_LENGTH} items...>"
            if len(truncate_string) < len(middle_part):
                middle_part = truncate_string

            items = ", ".join([first_part, middle_part, last_part])
        else:
            items = ", ".join(format_item(_) for _ in self._d.items())

        default = self._default_text(repr)
        return f"{type(self).__name__}({{{items}}}{default})"

    def iterintervals(self, n=2):
        """Iterate over groups of `n` consecutive measurement points in the
        time series.

        """
        # tee the original iterator into n identical iterators
        streams = itertools.tee(iter(self), n)

        # advance the "cursor" on each iterator by an increasing
        # offset, e.g. if n=3:
        #
        #                   [a, b, c, d, e, f, ..., w, x, y, z]
        #  first cursor -->  *
        # second cursor -->     *
        #  third cursor -->        *
        for stream_index, stream in enumerate(streams):
            for _ in range(stream_index):
                next(stream, None)

        # now, zip the offset streams back together to yield tuples,
        # in the n=3 example it would yield:
        # (a, b, c), (b, c, d), ..., (w, x, y), (x, y, z)
        yield from zip(*streams, strict=False)

    @staticmethod
    def _value_function(value):
        # NotGiven: don't filter
        if value is NotGiven:

            def value_function(t0_, t1_, value_):
                return True

        # if value is a function, use the function to filter
        elif callable(value):
            value_function = value

        # otherwise, only the periods where the value is this one, which
        # can be None or UNKNOWN too
        else:

            def value_function(t0_, t1_, value_):
                return _same_value(value_, value)

        return value_function

    def iterperiods(self, start=None, end=None, value=NotGiven, compact=False):
        """Yield (start, end, value) for each period between measurements,
        cut at `start` and `end`. Leaving out `start` or `end` means from
        the beginning or to the end of time, so then the first or last
        period is infinite.

        Args:

            value (optional): Only yield the periods with this value, or
                for which `value(start, end, value)` is truthy.

            compact (bool): If True, a measurement that repeats the value
                before it doesn't start a new period.

            >>> ts = TimeSeries({0: "a", 5: "a", 8: "b"})
            >>> list(ts.iterperiods(0, 10))
            [(0, 5, 'a'), (5, 8, 'a'), (8, 10, 'b')]
            >>> list(ts.iterperiods(0, 10, compact=True))
            [(0, 8, 'a'), (8, 10, 'b')]

        """
        start, end = self._check_span(start, end)
        value_function = self._value_function(value)
        periods = self._iterperiods(start, end)
        if compact:
            periods = _compact_periods(periods)
        for t0, t1, period_value in periods:
            if value_function(t0, t1, period_value):
                yield t0, t1, period_value

    def _iterperiods(self, start, end):
        # get start index and value
        start_index = self._d.bisect_right(start)
        if start_index:
            _, start_value = self._d.peekitem(start_index - 1)
        else:
            start_value = self.default

        # get last index before end of time span
        end_index = self._d.bisect_right(end)

        interval_t0, interval_value = start, start_value

        for interval_t1 in self._d.islice(start_index, end_index):
            yield interval_t0, interval_t1, interval_value

            # set start point to the end of this interval for next
            # iteration
            interval_t0 = interval_t1
            try:
                interval_value = self._d[interval_t0]
            except KeyError:
                # deleted by whoever is iterating over this
                interval_value = self[interval_t0]

        # yield the time, duration, and value of the final period
        if interval_t0 < end:
            yield interval_t0, end, interval_value

    def iter_transitions(
        self,
        start=None,
        end=None,
        compact=True,
        *,
        include_start=True,
        include_end=False,
    ):
        """Yield (time, previous value, value) for each measurement from
        `start` to `end` where the value changes. The previous value of
        the first measurement is the default.

        Args:

            compact (bool): If False, also yield the measurements that
                repeat the value before them.

            include_start, include_end (bool): Whether a measurement at
                exactly `start` (by default) or `end` (not by default)
                counts. The previous value is the one before it, also if
                that's outside of the range.

            >>> ts = TimeSeries({0: 1, 5: 1, 10: 2})
            >>> list(ts.iter_transitions())
            [(0, UNKNOWN, 1), (10, 1, 2)]
            >>> list(ts.iter_transitions(compact=False))
            [(0, UNKNOWN, 1), (5, 1, 1), (10, 1, 2)]

        """
        start, end = self._check_span(start, end)
        index = (
            self._d.bisect_left(start)
            if include_start
            else self._d.bisect_right(start)
        )
        stop = (
            self._d.bisect_right(end)
            if include_end
            else self._d.bisect_left(end)
        )
        previous = self._d.peekitem(index - 1)[1] if index else self.default
        for time in self._d.islice(index, stop):
            value = self._d[time]
            if not (compact and _same_value(previous, value)):
                yield time, previous, value
            previous = value

    def rising_edges(
        self, start=None, end=None, *, include_start=True, include_end=False
    ):
        """Yield (time, previous value, value) for each transition from
        `start` to `end` where the value goes up. A transition to or from
        UNKNOWN isn't known to go up, so it isn't one.

            >>> ts = TimeSeries({0: 0, 1: 5, 3: 3, 9: 0})
            >>> list(ts.rising_edges())
            [(1, 0, 5)]

        """
        return self._edges(
            "rising_edges", start, end, operator.lt, include_start, include_end
        )

    def falling_edges(
        self, start=None, end=None, *, include_start=True, include_end=False
    ):
        """Yield (time, previous value, value) for each transition from
        `start` to `end` where the value goes down. A transition to or
        from UNKNOWN isn't known to go down, so it isn't one.

            >>> ts = TimeSeries({0: 0, 1: 5, 3: 3, 9: 0})
            >>> list(ts.falling_edges())
            [(3, 5, 3), (9, 3, 0)]

        """
        return self._edges(
            "falling_edges", start, end, operator.gt, include_start, include_end
        )

    def _edges(self, name, start, end, compare, include_start, include_end):
        transitions = self.iter_transitions(
            start, end, include_start=include_start, include_end=include_end
        )
        for time, previous, value in transitions:
            if previous is UNKNOWN or value is UNKNOWN:
                continue
            try:
                edge = compare(previous, value)
            except TypeError as error:
                new = TypeError(f"{name}() at time {time!r}: {error}")
                raise (
                    utils._none_error(new, (previous, value)) or new
                ) from error
            if edge:
                yield time, previous, value

    def slice(self, start=None, end=None):
        """Return an equivalent TimeSeries that only has points between
        `start` and `end` (always starting at `start`, and ending at `end`
        if it's finite).

        """
        start, end = self._check_span(start, end)

        result = TimeSeries(default=self.default)
        for t0, t1, value in self._iterperiods(start, end):  # noqa: B007
            if not infinity.is_infinite(t0):
                result[t0] = value

        if not infinity.is_infinite(t1):
            result[t1] = self[t1]

        return result

    def _stretches(self, start, end, mask):
        """Yield (t0, t1, counts) for the longest stretches of [start, end)
        in which `mask` is truthy (counts is True) or UNKNOWN (counts is
        UNKNOWN). Without a mask, that's all of it.

        """
        if mask is None:
            yield start, end, True
            return

        stretch = None
        for t0, t1, value in mask._iterperiods(start, end):
            counts = UNKNOWN if value is UNKNOWN else bool(value)
            if (
                stretch is not None
                and stretch[1] == t0
                and stretch[2] is counts
            ):
                stretch = (stretch[0], t1, counts)
                continue
            if stretch is not None and stretch[2] is not False:
                yield stretch
            stretch = (t0, t1, counts)
        if stretch is not None and stretch[2] is not False:
            yield stretch

    def _masked_periods(self, name, start, end, mask):
        """Yield (t0, t1) of each stretch in which the mask is truthy,
        and raise if it's UNKNOWN.

        """
        for t0, t1, counts in self._stretches(start, end, mask):
            if counts is UNKNOWN:
                raise _unknown_mask_error(name, t0, t1)
            yield t0, t1

    def _finite_masked_periods(self, name, start, end, mask, call):
        """The same, but raise if any of them is infinite."""
        result = list(self._masked_periods(name, start, end, mask))
        for t0, t1 in result:
            if infinity.is_infinite(t0) or infinity.is_infinite(t1):
                raise _no_answer_error(name, start, end, call)
        return result

    def _weighted_periods(  # noqa: C901
        self,
        name,
        call,
        start=None,
        end=None,
        mask=None,
        unknown="raise",
        interpolate="previous",
        finite=True,
    ):
        """List of (t0, t1, value) for each period that counts, with
        `unknown` applied: UNKNOWN is left out if "exclude", and can only
        be one of the values if "propagate".

        """
        _check_unknown_option(unknown)
        if interpolate not in ("previous", "linear"):
            # raises the error for an unknown method
            self.get(0, interpolate=interpolate)

        ts = self._in_real_time()
        if mask is not None:
            mask = mask._in_real_time()
        start, end = ts._check_span(
            utils.real_time(start), utils.real_time(end)
        )

        periods = []
        for s0, s1, counts in ts._stretches(start, end, mask):
            if counts is UNKNOWN:
                periods.append((s0, s1, UNKNOWN))
                continue
            for t0, t1, value in ts._iterperiods(s0, s1):
                if interpolate == "linear":
                    value = ts._average_linear(t0, t1)
                periods.append((t0, t1, value))

        if unknown == "exclude":
            periods = [p for p in periods if p[2] is not UNKNOWN]

        if finite and any(
            infinity.is_infinite(t0) or infinity.is_infinite(t1)
            for t0, t1, _ in periods
        ):
            raise _no_answer_error(name, start, end, call)

        if unknown == "raise":
            unknown_periods = [p for p in periods if p[2] is UNKNOWN]
            if unknown_periods:
                raise _unknown_error(
                    name, start, end, unknown_periods, call, mask is not None
                )

        return periods

    def _check_regularization(self, start, end, sampling_period=None):
        # only do these checks if sampling period is given
        if sampling_period is None:
            return None

        sampling_period = _as_duration(sampling_period, start)

        if utils.duration_to_number(sampling_period) <= 0:
            msg = "sampling_period must be > 0"
            raise ValueError(msg)

        duration = end - start
        if duration in (infinity.inf, -infinity.inf):
            msg = "start and end must be finite"
            raise ValueError(msg)

        # as in _regular_times, allow for rounding
        if sampling_period > duration and not (
            isinstance(duration, float)
            and sampling_period - duration < 1e-9 * sampling_period
        ):
            msg = (
                "sampling_period "
                "is greater than the duration between "
                "start and end."
            )
            raise ValueError(msg)

        _check_whole_days(start, sampling_period)
        return sampling_period

    @staticmethod
    def _regular_times(start, end, sampling_period):
        """Yield start, start + sampling_period, ... up to and including
        end.

        """
        step = _as_duration(sampling_period, start)
        is_date = isinstance(start, datetime.date)
        is_numpy = utils.is_numpy_datetime(start)
        is_number = not isinstance(
            sampling_period, datetime.timedelta
        ) and not utils.is_numpy_timedelta(sampling_period)
        is_rounded = is_number and (
            (is_date and step.total_seconds() != sampling_period)
            or (
                is_numpy
                and utils.numpy_seconds(step)
                != Fraction(utils.plain(sampling_period))
            )
        )
        if (
            not isinstance(step, float)
            and not isinstance(start, float)
            and not is_rounded
        ):
            # these can be added up without rounding errors
            time = start
            while time <= end:
                yield time
                time += step
            return

        # multiply instead of adding up, because rounding errors would add
        # up too: ten steps of 0.1 have to get to 1.0
        if is_date or is_numpy:
            # round to microseconds (nanoseconds for a datetime64) only
            # after multiplying
            times = (
                start + _as_duration(n * sampling_period, start)
                for n in itertools.count()
            )
        else:
            times = (start + n * step for n in itertools.count())

        for time in times:
            # 3 * 0.1 is a bit more than 0.3, but it's meant to be the end
            if (
                isinstance(time, float)
                and abs(time - end) < 1e-9 * sampling_period
            ):
                yield end
                break
            if time > end:
                break
            yield time

    def sample(
        self,
        sampling_period,
        start=None,
        end=None,
        interpolate="previous",
        mask=None,
        *,
        include_start=True,
        include_end=True,
    ):
        """Sampling at regular time periods.

        Args:

            sampling_period: The time between samples, in seconds if
                the times are datetimes and this is a number.

            start, end: The time of the first sample, and the time after
                which there are no samples (there can be one at exactly
                `end`). Both are needed, unless a mask is truthy for only
                a finite time. To sample from the first to the last
                measurement: `ts.sample(period, **ts.measured_span())`.

            interpolate (str, optional): "previous" (default) or
                "linear", see `get`.

            mask (:obj:`TimeSeries`, optional): Only sample while the
                mask is truthy. Sampling starts again at the start of
                each period in which it is.

            include_start, include_end (bool): Whether to keep a sample
                at exactly `start` and `end` (both by default). With
                `include_end=False`, a next call from `end` doesn't repeat
                that sample. The other samples stay where they are.

        Returns:

            A list of (time, value) pairs.

            >>> ts = TimeSeries({0: 1, 5: 2})
            >>> ts.sample(2, 0, 6)
            [(0, 1), (2, 1), (4, 1), (6, 2)]

        """
        call = "ts.sample(period, {})"
        ts = self._in_real_time()
        zone = self._time_zone(start, mask, end)
        if mask is None:
            self._check_finite_span("sample", start, end, call)
        else:
            mask = mask._in_real_time()
        start, end = ts._check_span(
            utils.real_time(start), utils.real_time(end)
        )
        stretches = ts._finite_masked_periods("sample", start, end, mask, call)
        if stretches:
            self._check_regularization(
                stretches[0][0], stretches[-1][1], sampling_period
            )

        times = _without_ends(
            [
                time
                for t0, t1 in stretches
                for time in self._regular_times(t0, t1, sampling_period)
            ],
            start,
            end,
            include_start,
            include_end,
        )
        if interpolate == "previous":
            values = ts._get_sorted(times)
        elif interpolate == "linear":
            values = ts._get_sorted_linear(times)
        else:
            # raises the error for an unknown method
            values = [ts.get(time, interpolate=interpolate) for time in times]
        samples = zip(times, values, strict=True)
        if zone is None:
            return list(samples)
        return [(utils.to_zone(time, zone), value) for time, value in samples]

    def _get_sorted(self, times):
        """Yield the value at each of the times, which have to be in order.
        That's faster than looking up each one.

        """
        measurements = iter(self.items())
        value = self.default
        next_time, next_value = next(measurements, (infinity.inf, None))
        for time in times:
            while next_time <= time:
                value = next_value
                next_time, next_value = next(measurements, (infinity.inf, None))
            yield value

    def _get_sorted_linear(self, times):
        """The same as _get_sorted, with linear interpolation."""
        measurements = iter(self.items())
        left_time, left_value = None, self.default
        right = next(measurements, None)
        for time in times:
            while right is not None and right[0] <= time:
                left_time, left_value = right
                right = next(measurements, None)
            if left_time is None or right is None or time == left_time:
                yield left_value
            else:
                share = (time - left_time) / (right[0] - left_time)
                yield self.linear_interpolate(left_value, right[1], share)

    def _time_zone(self, start, mask=None, end=None):
        """The time zone of the time where a calculation starts."""
        if start is None:
            series = self if mask is None or end is not None else mask
            start = next(iter(series._d), None)
        return getattr(start, "tzinfo", None)

    def sample_interval(  # noqa: C901
        self,
        sampling_period=None,
        start=None,
        end=None,
        idx=None,
        operation="mean",
        unknown="raise",
    ):
        """The time-weighted mean, the largest or the smallest value in
        each of a series of intervals, as a pandas Series.

        Give either `sampling_period`, `start` and `end`, or `idx`, a
        pandas DatetimeIndex with the times between the intervals.

        Args:

            sampling_period: The length of each interval.

            start, end: The start of the first interval and the end of
                the last. To use the time from the first to the last
                measurement: `**ts.measured_span()`.

            idx: A pandas DatetimeIndex with the start of each interval,
                and the end of the last one.

            operation: "mean", "max" or "min".

            unknown: What to do with time in an interval at which the
                value is UNKNOWN: "raise" (default), "exclude" it, or
                "propagate", so that the result for that interval is
                UNKNOWN.

        Returns:

            A pandas Series, indexed by the start of each interval.

        """
        _check_unknown_option(unknown)

        try:
            import pandas as pd
        except ImportError as error:
            msg = "sample_interval need pandas to be installed"
            raise ImportError(msg) from error

        if idx is not None and type(next(iter(self._d), None)) is datetime.date:
            # pandas can't compare those with the times in its index
            midnight = datetime.time()
            by_midnight = TimeSeries(
                (
                    (datetime.datetime.combine(time, midnight), value)
                    for time, value in self.items()
                ),
                default=self.default,
            )
            return by_midnight.sample_interval(
                idx=idx, operation=operation, unknown=unknown
            )

        if idx is None:
            self._check_finite_span(
                "sample_interval", start, end, "ts.sample_interval(period, {})"
            )
            zone = self._time_zone(start)
            start, end = self._in_real_time()._check_span(
                utils.real_time(start), utils.real_time(end)
            )
            sampling_period = self._check_regularization(
                start, end, sampling_period
            )
            # create index on [start, end)
            first, last = pd.Timestamp(start), pd.Timestamp(end)
            if zone is not None:
                # so that every period has the same length, also when the
                # clocks change, and the offsets can be different
                first, last = first.tz_convert("UTC"), last.tz_convert("UTC")
            idx = pd.date_range(
                first,
                last,
                freq=pd.Timedelta(sampling_period),  # also a timedelta64
                inclusive="both",
            )
            if zone is not None:
                idx = idx.tz_convert(zone)
        else:
            start, end = self._check_span(idx[0], idx[-1])
            if not idx.is_monotonic_increasing:
                msg = "idx must be in increasing order"
                raise ValueError(msg)

        # Convert all times to integers, which makes arithmetic faster.
        # Both need the same unit: it's not always nanoseconds.
        t0s, _, values = zip(
            *self._in_real_time().iterperiods(
                utils.real_time(start), utils.real_time(end)
            ),
            strict=True,
        )
        aware = getattr(idx, "tz", None) is not None
        times = pd.to_datetime(list(t0s), utc=aware)
        try:
            edges, times = idx.as_unit("ns"), times.as_unit("ns")
        except pd.errors.OutOfBoundsDatetime:
            edges, times = idx.as_unit("us"), times.as_unit("us")
        edges = edges.asi8.tolist()
        times = [*times.asi8.tolist(), edges[-1]]

        function = {
            "mean": _weighted_mean,
            "max": _weighted_max,
            "min": _weighted_min,
        }[operation]

        result = []
        index = 0
        for edge0, edge1 in utils.pairwise(edges):
            # go through the periods in this interval, and stay at the last
            # one if it goes on in the next interval
            weighted = []
            is_unknown = False
            time = edge0
            while time < edge1:
                value = values[index]
                next_time = times[index + 1]
                if next_time <= edge1:
                    index += 1
                else:
                    next_time = edge1
                if next_time > time:
                    if value is not UNKNOWN:
                        weighted.append((value, next_time - time))
                    elif unknown == "raise":
                        msg = (
                            "sample_interval(): the value is UNKNOWN in the "
                            f"interval that starts at {idx[len(result)]}.\n"
                            '  To leave the unknown time out:  unknown="exclude"\n'
                            '  To get UNKNOWN for that interval:  unknown="propagate"'
                        )
                        raise ValueError(msg)
                    else:
                        is_unknown = unknown == "propagate"
                time = max(time, next_time)
            if is_unknown or not weighted:
                result.append(UNKNOWN)
            else:
                result.append(function(weighted))

        return pd.Series(result, index=idx[:-1], name=1)

    def moving_average(
        self,
        sampling_period,
        window_size=None,
        start=None,
        end=None,
        placement="center",
        interpolate="previous",
        unknown="raise",
        *,
        include_start=True,
        include_end=True,
    ):
        """Averaging over regular intervals.

        The result is a list of (time, mean) pairs, at the same times as
        `sample`; `pandas.Series(dict(result))` makes it a pandas Series. Each is the mean over a window that is in the middle of
        the window ("center"), at the start ("left") or at the end
        ("right"), depending on `placement`.

        `start` and `end` are needed: to use the time from the first to
        the last measurement, `**ts.measured_span()`. A window can go
        outside of them. `interpolate` and `unknown` are as for `mean`:
        each result is `ts.mean(window_start, window_end, ...)` with the
        same options. `include_start` and `include_end` are as for
        `sample`: whether to keep the result at exactly `start` and `end`.

        """
        if placement not in ("center", "left", "right"):
            msg = f'unknown placement "{placement}"'
            raise ValueError(msg)
        _check_unknown_option(unknown)
        self._check_finite_span(
            "moving_average", start, end, "ts.moving_average(period, {})"
        )

        ts = self._in_real_time()
        zone = self._time_zone(start)
        start, end = utils.real_time(start), utils.real_time(end)
        start, end = ts._check_span(start, end)

        # default to sampling_period if not given
        if window_size is None:
            window_size = sampling_period

        self._check_regularization(start, end, sampling_period)

        window = _as_duration(window_size, start)
        if placement == "center":
            before = _half(window, start)
        else:
            before = 0 * window if placement == "left" else window
        _check_whole_days(start, window, before)

        result = []
        times = _without_ends(
            self._regular_times(start, end, sampling_period),
            start,
            end,
            include_start,
            include_end,
        )
        for current_time in times:
            window_start = _minus(current_time, before)
            window_end = _minus(current_time, _minus(before, window))

            # calculate mean over window and add (t, v) tuple to list
            mean = ts._distribution(
                "moving_average",
                "ts.moving_average(period, ..., {})",
                window_start,
                window_end,
                interpolate=interpolate,
                unknown=unknown,
            ).mean()
            if isinstance(mean, Fraction):
                mean = float(mean)
            result.append((utils.to_zone(current_time, zone), mean))

        return result

    def bin(
        self,
        bins,
        start=None,
        end=None,
        mask=None,
        unknown="raise",
    ):
        """The distribution of the value in each bin of time, from `start`
        to `end`: how long the value was each value.

        Args:

            bins: The size of the bins, or a list of their edges.

                - For dates and datetimes, a size is a unit of the
                  calendar, with a count if it's more than one, like
                  "day", "15min", "6 hours", "3mo" or "year". Units are
                  seconds, minutes, hours, days, weeks, months, quarters
                  and years, and they can be written in full or as "s",
                  "min", "h", "d", "w", "mo", "q" and "y". The count has
                  to divide the next larger unit evenly, like 15 minutes
                  or 6 hours, so that the bins don't depend on where they
                  start.
                - For number times, a size is a number: bins of that
                  width, at whole multiples of it.
                - A list of edges, like `[0, 10, 50]`, gives the bins from
                  each edge to the next. Then `start` and `end` aren't
                  needed: they're the first and last edge.

            start, end: Time before `start` and from `end` on isn't
                counted, so that the first and last bins can be partial
                ones. The first bin is the one that `start` is in. Both are
                needed, unless the mask gives them: to use the time from
                the first to the last measurement, `**ts.measured_span()`.

            mask (:obj:`TimeSeries`, optional): Only count the time when
                the mask is truthy. Without `start` or `end`, the bins go
                from where the mask first counts to where it last does.

            unknown: What to do with time at which the value is UNKNOWN,
                as for `distribution`.

        Returns:

            A dict from the start of each bin to its distribution, a
            :obj:`Histogram` of the time at each value, in time order. For
            the mean or another statistic of each bin, use the Histogram:
            `{start: h.mean() for start, h in ts.bin("day", s, e).items()}`.

        """
        edges = _given_edges(bins)
        if edges is not None:
            if start is not None or end is not None:
                msg = "bin takes the edges of the bins, or start and end"
                raise TypeError(msg)
            if len(edges) < 2:
                return {}
            start, end = edges[0], edges[-1]
        elif mask is not None and (start is None or end is None):
            # the bins go from where the mask first counts to where it last
            # does, which is finite or there's no answer
            counted = list(self._stretches(-infinity.inf, infinity.inf, mask))
            if not counted:
                return {}
            start = counted[0][0] if start is None else start
            end = counted[-1][1] if end is None else end
        self._check_finite_span("bin", start, end, "ts.bin(size, {})")
        if utils.real_time(start) == utils.real_time(end):
            return {}

        ts = self._in_real_time()
        zone = self._time_zone(start)
        start, end = ts._check_span(
            utils.real_time(start), utils.real_time(end)
        )
        # the first and last bin can be partly outside of start and end
        span = TimeSeries({start: True, end: False}, default=False)
        mask = span if mask is None else mask._in_real_time() & span

        if edges is None:
            edges = _edges_of_size(bins, utils.to_zone(start, zone), end)

        return {
            bin_start: ts.distribution(
                utils.real_time(bin_start),
                utils.real_time(bin_end),
                mask=mask,
                unknown=unknown,
            )
            for bin_start, bin_end in utils.pairwise(edges)
        }

    def mean(
        self,
        start=None,
        end=None,
        mask=None,
        interpolate="previous",
        unknown="raise",
    ):
        """The time-weighted average of the value from `start` to `end`,
        where `mask` is truthy.

        A mean over an infinite time has no answer, so give `start` and
        `end`, or a mask that is truthy for a finite time. For the time
        from the first to the last measurement, use
        `ts.mean(**ts.measured_span())`.

        Args:

            unknown: What to do if the value is UNKNOWN for some of the
                time: "raise" (default), "exclude" that time, or
                "propagate", so that the mean is UNKNOWN. Time at which
                the mask is UNKNOWN counts as unknown time too.

            >>> ts = TimeSeries({0: 1, 10: 2})
            >>> ts.mean(0, 20)
            1.5
            >>> ts.mean(-10, 20, unknown="exclude")
            1.5

        If there's no known time left, the mean is UNKNOWN.

        """
        return self._distribution(
            "mean",
            "ts.mean({})",
            start,
            end,
            mask=mask,
            interpolate=interpolate,
            unknown=unknown,
        ).mean()

    def distribution(
        self,
        start=None,
        end=None,
        mask=None,
        unknown="raise",
    ):
        """How long the value was each value, from `start` to `end`.

            >>> ts = TimeSeries({0: "off", 3: "on"})
            >>> ts.distribution(0, 10)
            Histogram({'off': 3, 'on': 7})
            >>> ts.distribution(0, 10).normalized()
            Histogram({'off': 0.3, 'on': 0.7})

        Args:

            start, end: The time range, `start` included and `end` not.
                It has to be finite, unless a mask is truthy for only a
                finite time. For the time from the first to the last
                measurement, use `ts.distribution(**ts.measured_span())`.

            mask (:obj:`TimeSeries`, optional): Only count the time at
                which the mask is truthy.

            unknown: What to do if the value (or the mask) is UNKNOWN for
                some of the time: "raise" (default), "exclude" that time,
                or "propagate", so that UNKNOWN is one of the values.

        Returns:

            :obj:`Histogram` of the duration at each value: seconds for
            datetimes and dates, and the same units as the times for
            numbers. `.normalized()` gives the fraction of the time
            instead.

        """
        return self._distribution(
            "distribution",
            "ts.distribution({})",
            start,
            end,
            mask=mask,
            unknown=unknown,
        )

    def _distribution(
        self,
        name,
        call,
        start,
        end,
        mask=None,
        interpolate="previous",
        unknown="raise",
    ):
        # with "linear", each period counts at its average value: that
        # gives the exact mean, but not a histogram of the values, so only
        # mean uses it
        periods = self._weighted_periods(
            name,
            call,
            start,
            end,
            mask=mask,
            unknown=unknown,
            interpolate=interpolate,
        )
        return histogram.Histogram._of_weights(
            (value, utils.duration_to_number(_minus(t1, t0), units="seconds"))
            for t0, t1, value in periods
        )

    def all(
        self,
        start=None,
        end=None,
        unknown="raise",
        *,
        mask=None,
        include_end=False,
    ):
        """Whether the value is truthy at all times from `start` to `end`.
        Leaving them out means all time, so the default counts too.

        Args:

            mask (:obj:`TimeSeries`, optional): Only count the time at
                which the mask is truthy, as for `mean`. If no time
                counts, the answer is True, like `all([])`.

            include_end (bool): Also count the value at exactly `end`,
                and at the end of each stretch in which the mask is
                truthy, like `n_points(include_end=True)`. An end that is
                the end of time adds nothing.

            unknown: What to do if the value is UNKNOWN for some of the
                time: "raise" (default), "exclude" that time, or
                "propagate". Then the answer is False if the value is
                falsy at some time, and otherwise UNKNOWN.

            >>> ts = TimeSeries({0: True, 5: False, 8: True})
            >>> ts.all(0, 5)
            True
            >>> ts.all(0, 10)
            False

        """
        return self._all_or_any("all", start, end, mask, unknown, include_end)

    def any(
        self,
        start=None,
        end=None,
        unknown="raise",
        *,
        mask=None,
        include_end=False,
    ):
        """Whether the value is truthy at some time from `start` to `end`.
        Leaving them out means all time, so the default counts too.

        Args:

            mask (:obj:`TimeSeries`, optional): Only count the time at
                which the mask is truthy, as for `mean`. If no time
                counts, the answer is False, like `any([])`.

            include_end (bool): Also count the value at exactly `end`, as
                for `all`.

            unknown: What to do if the value is UNKNOWN for some of the
                time: "raise" (default), "exclude" that time, or
                "propagate". Then the answer is True if the value is
                truthy at some time, and otherwise UNKNOWN.

            >>> ts = TimeSeries({0: False, 5: True, 8: False}, default=False)
            >>> ts.any()
            True
            >>> ts.any(0, 5)
            False

        """
        return self._all_or_any("any", start, end, mask, unknown, include_end)

    def _all_or_any(self, name, start, end, mask, unknown, include_end):
        periods = self._weighted_periods(
            name,
            f"ts.{name}({{}})",
            start,
            end,
            mask=mask,
            unknown=unknown,
            finite=False,
        )
        values = [value for _, _, value in periods]
        if include_end:
            values += self._values_at_ends(name, start, end, mask, unknown)
        # `all` stops at a falsy value, `any` at a truthy one
        stop = name == "any"
        has_unknown = False
        for value in values:
            if value is UNKNOWN:
                has_unknown = True
            elif bool(value) is stop:
                return stop
        return UNKNOWN if has_unknown else not stop

    def _values_at_ends(self, name, start, end, mask, unknown):
        """The value at the end of each stretch of time that counts, with
        `unknown` applied. A mask that is UNKNOWN makes it UNKNOWN.

        """
        ts = self._in_real_time()
        if mask is not None:
            mask = mask._in_real_time()
        start, end = ts._check_span(
            utils.real_time(start), utils.real_time(end)
        )
        values = []
        for _, t1, counts in ts._stretches(start, end, mask):
            if infinity.is_infinite(t1):
                continue
            value = UNKNOWN if counts is UNKNOWN else ts[t1]
            if value is UNKNOWN and unknown == "raise":
                msg = (
                    f"{name}(): the value is UNKNOWN at {t1!r}, which "
                    "include_end counts.\n"
                    '  To leave it out:  unknown="exclude"\n'
                    '  To get UNKNOWN there:  unknown="propagate"'
                )
                raise ValueError(msg)
            if not (value is UNKNOWN and unknown == "exclude"):
                values.append(value)
        return values

    def _average_linear(self, t0, t1):
        """Average value from t0 to t1 with linear interpolation. There
        can't be a measurement in between.

        """
        right_index = self._d.bisect_right(t0)
        if right_index in (0, len(self._d)):
            # outside of the measurements the value is constant
            return self._get_previous(t0)
        left_time, left_value = self._d.peekitem(right_index - 1)
        right_time, right_value = self._d.peekitem(right_index)
        # only use differences between times, because a time by itself can
        # be too large for a float
        share = (_minus(t0, left_time) + _minus(t1, left_time)) / (
            2 * _minus(right_time, left_time)
        )
        return self.linear_interpolate(left_value, right_value, share)

    def n_points(
        self,
        start=None,
        end=None,
        mask=None,
        include_start=True,
        include_end=False,
    ):
        """The number of measurements from `start` to `end`, where `mask`
        is truthy. Leaving out `start` or `end` means from the beginning or
        to the end of time.

        Args:

            include_start, include_end (bool): Whether to count a
                measurement at exactly the start or the end of each
                stretch of time that counts.

        Returns:

             `int` with the result

        """
        ts = self._in_real_time()
        if mask is not None:
            mask = mask._in_real_time()
        start, end = ts._check_span(
            utils.real_time(start), utils.real_time(end)
        )

        count = 0
        for i_start, i_end in ts._masked_periods("n_points", start, end, mask):
            end_count = (
                ts._d.bisect_right(i_end)
                if include_end
                else ts._d.bisect_left(i_end)
            )

            start_count = (
                ts._d.bisect_left(i_start)
                if include_start
                else ts._d.bisect_right(i_start)
            )

            count += end_count - start_count

        return count

    @staticmethod
    def iter_merge_transitions(timeseries_list, compact=True):
        """Yield (time, index, previous_value, new_value) for each
        transition across all timeseries: each change of value, or each
        measurement if `compact=False`, like `iter_transitions`.

        This is more memory-efficient than iter_merge for large numbers
        of timeseries because it yields individual transitions instead
        of copying the full state list at each step.

        Uses a flat-sort strategy: all transitions are extracted into a
        single list and sorted once, rather than using a priority queue.
        See docs/merge_strategies.rst for a detailed comparison of merge
        implementation approaches with benchmarks.

        Args:
            timeseries_list: An iterable of TimeSeries objects.
            compact (bool): If True (default), only the measurements at
                which the value changes; if False, every measurement.

        Yields:
            Tuples of (time, index, previous_value, new_value) where:
                - time: the time of the transition
                - index: which timeseries changed
                - previous_value: the value before the transition
                - new_value: the value after the transition
        """
        for t, index, previous_value, next_value in _all_merge_transitions(
            timeseries_list
        ):
            if not (compact and _same_value(previous_value, next_value)):
                yield t, index, previous_value, next_value

    @classmethod
    def iter_merge(cls, timeseries_list, compact=False):
        """Iterate through several time series in order, yielding (time, list)
        tuples where list is the values of each individual TimeSeries
        in the list at time t. With `compact=True`, leave out the times at
        which the list only repeats the one before it, starting with the
        list of the defaults.

        Note: yields a full K-element list copy at each unique time.
        For large K, consider iter_merge_transitions which yields
        individual O(1) transitions instead. See
        docs/merge_strategies.rst for details.

        """
        timeseries_list = list(timeseries_list)
        if not timeseries_list:
            return

        state = [ts.default for ts in timeseries_list]
        previous = list(state)
        previous_t = object()
        first = True
        for t, index, _prev, value in _all_merge_transitions(timeseries_list):
            if not first and t != previous_t:
                if not (compact and _same_values(previous, state)):
                    yield previous_t, list(state)
                previous = list(state)
            state[index] = value
            previous_t = t
            first = False

        if not first and not (compact and _same_values(previous, state)):
            yield previous_t, list(state)

    @classmethod
    def merge(
        cls,
        ts_list,
        compact=False,
        operation=None,
        unknown=NotGiven,
        default=NotGiven,
    ):
        """A TimeSeries whose value at each time is the list of the values
        of the series in `ts_list` at that time, or `operation` of that
        list. That includes the default. It has a measurement at each time
        that any of them has one.

        Args:

            compact (bool): If True, leave out measurements that only
                repeat the value before them.

            operation (optional): A function of the list of values.

            unknown: Only with `operation`, what to do at a time at
                which one of the values is UNKNOWN: "propagate" (default),
                so that the result is UNKNOWN without calling `operation`;
                "exclude", so that `operation` gets the known values, and
                the result is UNKNOWN only if none is known; or "raise".
                Without `operation`, each list has UNKNOWN where the value
                of a series is unknown.

            default (optional): Only with `operation`, the default of the
                result, instead of `operation` of the defaults, which then
                isn't called. Like `map(..., default=...)`.

            >>> a = TimeSeries({0: 1, 5: UNKNOWN})
            >>> b = TimeSeries({0: 2, 3: 4})
            >>> TimeSeries.merge([a, b], operation=sum)
            TimeSeries({0: 3, 3: 5, 5: UNKNOWN})
            >>> TimeSeries.merge([a, b], operation=sum, unknown="exclude")
            TimeSeries({0: 3, 3: 5, 5: 4})

        """
        unknown = _merge_unknown_option(operation, unknown, default)
        # this goes through the list twice, so make sure that's possible
        ts_list = list(ts_list)

        def combine(values, time=None):
            if operation is None:
                return values
            known = [value for value in values if value is not UNKNOWN]
            if len(known) == len(values):
                return _call(operation, values, values)
            if unknown == "raise":
                when = (
                    "before the first measurement"
                    if time is None
                    else (f"at {time!r}")
                )
                msg = (
                    f"merge(): a value is UNKNOWN {when}.\n"
                    '  To leave it out:  unknown="exclude"\n'
                    '  To get UNKNOWN there:  unknown="propagate"'
                )
                raise ValueError(msg)
            if unknown == "propagate" or not known:
                return UNKNOWN
            return _call(operation, known, known)

        if default is NotGiven:
            default = combine([ts.default for ts in ts_list])

        data = {}
        previous = default
        for t, merged in cls.iter_merge(ts_list):
            value = combine(merged, t)
            if compact and _same_value(previous, value):
                continue
            data[t] = previous = value
        return cls(data, default=default)

    @staticmethod
    def _flush_pending(pending, t, counts, result_data):
        """Record current counts for all values affected by pending
        transitions at time t."""
        affected = {v for p, n in pending for v in (p, n)}
        for val in affected:
            result_data.setdefault(val, []).append((t, counts.get(val, 0)))

    @classmethod
    def count_by_value(cls, ts_list, compact=False):
        """Return a dict mapping each state value to a TimeSeries that
        counts how many of the input timeseries are in that state at
        each point in time. With `compact=True`, each count leaves out
        measurements that only repeat the count before them.

        Efficient for many timeseries with few discrete states (e.g.
        boolean on/off, ticket open/closed). Uses
        iter_merge_transitions to process O(1) per transition,
        independent of the number of timeseries K. See
        docs/merge_strategies.rst for how this avoids the O(K) list
        copies that iter_merge/merge require.

        Args:
            ts_list: An iterable of TimeSeries objects.

        Returns:
            A dict where keys are the distinct values found across all
            input timeseries (including defaults), and values are
            TimeSeries objects whose value at any time t is the count
            of input timeseries equal to that state at time t.
        """
        ts_list = list(ts_list)
        if not ts_list:
            return {}

        # Initialize counts from defaults
        counts = {}
        for ts in ts_list:
            counts[ts.default] = counts.get(ts.default, 0) + 1

        result_data = {}  # value -> list of (time, count)
        previous_t = object()
        pending = []

        for t, _index, prev_val, new_val in _all_merge_transitions(ts_list):
            if t != previous_t and pending:
                cls._flush_pending(pending, previous_t, counts, result_data)
                pending = []

            counts[prev_val] = counts.get(prev_val, 0) - 1
            counts[new_val] = counts.get(new_val, 0) + 1
            pending.append((prev_val, new_val))
            previous_t = t

        if pending:
            cls._flush_pending(pending, previous_t, counts, result_data)

        # Build result TimeSeries
        initial_counts = {}
        for ts in ts_list:
            initial_counts[ts.default] = initial_counts.get(ts.default, 0) + 1

        result = {}
        all_values = set(initial_counts) | set(result_data)
        for val in all_values:
            ts = cls(default=initial_counts.get(val, 0))
            if val in result_data:
                ts.set_many(result_data[val])
            if compact:
                ts.compact()
            result[val] = ts

        return result

    @classmethod
    def from_csv(
        cls,
        filename,
        time_column=0,
        value_column=1,
        time_transform=None,
        value_transform=None,
        skip_header=True,
        default=UNKNOWN,
        delimiter=",",
    ):
        """Load time series data from a CSV file.

        Args:
            filename (str): Path to the CSV file to read
            time_column (int): Index of the column containing time values (default: 0)
            value_column (int): Index of the column containing measurement values (default: 1)
            time_transform (callable, optional): Function to transform time strings to desired format.
                Default converts strings like "2020-01-01 12:00:00" to datetime objects.
            value_transform (callable, optional): Function to transform value strings.
                Default leaves values as strings.
            skip_header (bool): Whether to skip the first row of the file (default: True)
            default (any): Default value for the time series
            delimiter (str): CSV delimiter character (default: ",")

        Returns:
            TimeSeries: A new TimeSeries object with the data from the CSV

        Examples:
            >>> # Basic usage with default settings
            >>> ts = TimeSeries.from_csv("data.csv")
            >>>
            >>> # Custom time parsing
            >>> import datetime
            >>> ts = TimeSeries.from_csv(
            ...     "data.csv",
            ...     time_transform=lambda s: datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")
            ... )
            >>>
            >>> # Convert values to integers
            >>> ts = TimeSeries.from_csv(
            ...     "data.csv",
            ...     value_transform=int,
            ...     default=0
            ... )
        """
        # use default transformations if not specified
        if time_transform is None:
            time_transform = lambda s: datetime.datetime.strptime(
                s, "%Y-%m-%d %H:%M:%S"
            )
        if value_transform is None:
            value_transform = lambda s: s

        result = cls(default=default)
        with open(filename, newline="") as infile:
            reader = csv.reader(infile, delimiter=delimiter)
            if skip_header:
                next(reader, None)
            result.set_many(
                (
                    time_transform(row[time_column]),
                    value_transform(row[value_column]),
                )
                for row in reader
                if row
            )
        return result

    @classmethod
    def from_json(
        cls,
        filename=None,
        json_string=None,
        time_key="time",
        value_key="value",
        time_transform=None,
        value_transform=None,
        default=UNKNOWN,
    ):
        """Load time series data from a JSON file or string.

        The JSON should be either:
        1. A list of objects/dictionaries with time and value keys
        2. A single object/dictionary with time keys and value values

        Args:
            filename (str, optional): Path to the JSON file
            json_string (str, optional): JSON string (used if filename not provided)
            time_key (str): The key for time values in each record (default: "time")
            value_key (str): The key for measurement values in each record (default: "value")
            time_transform (callable, optional): Function to transform time values to desired format
                Default converts ISO format strings to datetime objects.
                In the dictionary format, where JSON only allows strings
                as keys, the default converts numbers back to numbers.
            value_transform (callable, optional): Function to transform measurement values
            default (any): Default value for the time series

        Returns:
            TimeSeries: A new TimeSeries object with the data from the JSON

        Examples:
            >>> # From a list of records
            >>> ts = TimeSeries.from_json('data.json')
            >>>
            >>> # From a JSON string with custom keys
            >>> ts = TimeSeries.from_json(
            ...     json_string='[{"timestamp": "2020-01-01T00:00:00", "temp": 20.5}]',
            ...     time_key="timestamp",
            ...     value_key="temp"
            ... )
            >>>
            >>> # With custom time parsing
            >>> ts = TimeSeries.from_json(
            ...     'data.json',
            ...     time_transform=lambda t: datetime.datetime.fromtimestamp(float(t))
            ... )
        """
        import json

        # Set default transformations if not specified
        key_transform = time_transform
        if time_transform is None:
            time_transform = lambda t: (
                _parse_time(t) if isinstance(t, str) else t
            )
            key_transform = lambda t: time_transform(_as_number(t))
        if value_transform is None:
            value_transform = lambda v: v

        result = cls(default=default)

        # Load JSON from either file or string
        if filename is not None:
            with open(filename) as infile:
                data = json.load(infile)
        elif json_string is not None:
            data = json.loads(json_string)
        else:
            msg = "Either filename or json_string must be provided"
            raise ValueError(msg)

        # Handle list format [{"time": t1, "value": v1}, ...]
        if isinstance(data, list):
            result.set_many(
                (
                    time_transform(record[time_key]),
                    value_transform(record[value_key]),
                )
                for record in data
            )

        # Handle dictionary format {"t1": v1, "t2": v2, ...}
        elif isinstance(data, dict):
            result.set_many(
                (key_transform(time_str), value_transform(value))
                for time_str, value in data.items()
            )

        else:
            msg = "JSON data must be either a list or dictionary"
            raise TypeError(msg)

        return result

    def to_json(
        self,
        filename=None,
        time_transform=None,
        value_transform=None,
        dict_format=False,
    ):
        """Export time series data to a JSON file or return as a JSON string.

        Args:
            filename (str, optional): Path where JSON file will be written.
                If None, returns a JSON string instead.
            time_transform (callable, optional): Function to transform time values before serializing.
                Default converts datetime objects to ISO format strings.
            value_transform (callable, optional): Function to transform values before serializing.
            dict_format (bool): If True, uses a dictionary format with times as keys.
                If False (default), uses a list of objects with time and value keys.

        Returns:
            str or None: If filename is None, returns the JSON string.
                Otherwise, writes to the file and returns None.

        Examples:
            >>> # Export to a file using default settings
            >>> ts.to_json('output.json')
            >>>
            >>> # Get JSON as a string and customize time formatting
            >>> json_str = ts.to_json(
            ...     time_transform=lambda dt: dt.timestamp()
            ... )
            >>>
            >>> # Use dictionary format instead of list format
            >>> ts.to_json('output.json', dict_format=True)
        """
        import json

        # Set default transformations if not specified
        if time_transform is None:
            time_transform = _iso_format
        if value_transform is None:
            value_transform = lambda v: v

        def json_value(value):
            value = utils.plain(value_transform(value))
            if value is UNKNOWN:
                msg = (
                    "JSON has no UNKNOWN. Choose what to write for it with "
                    "value_transform, for example "
                    "value_transform=lambda v: None if v is UNKNOWN else v"
                )
                raise TypeError(msg)
            return value

        # Create the JSON data structure
        if dict_format:
            # Dictionary format: {"t1": v1, "t2": v2, ...}
            data = {
                utils.plain(time_transform(t)): json_value(v)
                for t, v in self.items()
            }
        else:
            # List format: [{"time": t1, "value": v1}, ...]
            data = [
                {
                    "time": utils.plain(time_transform(t)),
                    "value": json_value(v),
                }
                for t, v in self.items()
            ]

        if filename is not None:
            with open(filename, "w") as outfile:
                json.dump(data, outfile, indent=2)
            return None
        else:
            return json.dumps(data, indent=2)

    def operation(self, other, function, default=NotGiven, compact=False):
        """A new TimeSeries whose value at each time is `function` of the
        values of this series and `other` at that time:

            result(t) = function(self(t), other(t))

        `other` is another TimeSeries or a constant, which is the same as
        a TimeSeries with that value at all times and no measurements. The
        result has a measurement at each time that either has one, so with
        a constant at the same times as this series.

        The defaults are values too: the default of the result is
        `function` of the defaults, unless `default` is given.

        Where either value is UNKNOWN, the result is UNKNOWN and `function`
        isn't called. If `function` raises an error, so does this.

        Args:

            compact (bool): If True, leave out measurements that only
                repeat the value before them.

        """
        return self._operation(
            other, _carry_unknown(function), default=default, compact=compact
        )

    def _operation(self, other, function, default=NotGiven, compact=False):
        """`operation` with a function that handles UNKNOWN itself."""
        _check_constant(other)
        is_series = isinstance(other, TimeSeries)

        if default is NotGiven:
            other_default = other.default if is_series else other
            default = function(self.default, other_default)

        if is_series:
            data = {time: function(value, other[time]) for time, value in self}
            for time, value in other:
                if time not in data:
                    data[time] = function(self[time], value)
        else:
            data = {time: function(value, other) for time, value in self}
        result = TimeSeries(data, default=default)
        if compact:
            result.compact()
        return result

    def _unary(self, function, default=NotGiven, compact=False):
        # with only the one value, so that an error isn't blamed on None
        one = _carry_unknown(function)
        return self._operation(
            None, lambda x, _: one(x), default=default, compact=compact
        )

    def map(self, function, default=NotGiven, compact=False):
        """A new TimeSeries whose value at each time is `function` of the
        value at that time, the default included. The times stay the
        same.

            >>> ts = TimeSeries({0: 2.4, 5: UNKNOWN, 8: -1.6}, default=0.5)
            >>> ts.map(round)
            TimeSeries({0: 2, 5: UNKNOWN, 8: -2}, default=0)

        Where the value is UNKNOWN, the result is UNKNOWN and `function`
        isn't called (to change UNKNOWN to a value, use `replace`). If
        `function` raises an error, so does this.

        Args:

            default (optional): The default of the result, instead of
                `function` of the default, which then isn't called. Like
                `operation(..., default=...)`.

                >>> ts = TimeSeries({0: 2, 5: 4}, default=0)
                >>> ts.map(lambda x: 1 / x, default=UNKNOWN)
                TimeSeries({0: 0.5, 5: 0.25})

            compact (bool): If True, leave out measurements that only
                repeat the value before them, starting with the default.

        """
        return self._unary(function, default=default, compact=compact)

    def to_bool(self, default=NotGiven, compact=False):
        """The truth value of the value at each time. UNKNOWN stays
        UNKNOWN; `~ts` gives the opposite.

            >>> TimeSeries({0: 0, 1: None, 2: "a", 3: UNKNOWN}).to_bool()
            TimeSeries({0: False, 1: False, 2: True, 3: UNKNOWN})

        Args:

            default: If default is not explicitly given, convert it
             like the values

        Returns:

            :obj:`TimeSeries` with the results.

        """
        return self.operation(
            None, lambda x, _: bool(x), default=default, compact=compact
        )

    def eq(self, other, tolerance=None, compact=False):
        """Time by time, whether the value is the same as that of `other`,
        a series or a constant. With `tolerance`, numbers that are at most
        that far apart count as the same. UNKNOWN where either is UNKNOWN.

        This is the time-by-time version of `==`, which compares two
        series as a whole: see `__eq__` and `equals`.

            >>> a = TimeSeries({0: 1, 5: 2}, default=0)
            >>> a.eq(TimeSeries({0: 1, 3: 3}, default=0))
            TimeSeries({0: True, 3: False, 5: False}, default=True)

        """
        return self.operation(
            other, lambda x, y: _same_value(x, y, tolerance), compact=compact
        )

    def ne(self, other, tolerance=None, compact=False):
        """Time by time, whether the value is not the same as that of
        `other`: the opposite of `eq`.

        """
        return self.operation(
            other,
            lambda x, y: not _same_value(x, y, tolerance),
            compact=compact,
        )

    def lt(self, other, compact=False):
        """Time by time, `value < other`. The same as `ts < other`."""
        return self.operation(other, operator.lt, compact=compact)

    def le(self, other, compact=False):
        """Time by time, `value <= other`. The same as `ts <= other`."""
        return self.operation(other, operator.le, compact=compact)

    def gt(self, other, compact=False):
        """Time by time, `value > other`. The same as `ts > other`."""
        return self.operation(other, operator.gt, compact=compact)

    def ge(self, other, compact=False):
        """Time by time, `value >= other`. The same as `ts >= other`."""
        return self.operation(other, operator.ge, compact=compact)

    def _arithmetic(self, function, other):
        """Do arithmetic with another time series or a constant."""
        return self.operation(other, function)

    def _reflected(self, function, other):
        """Like _arithmetic, with the constant on the left."""
        return self._arithmetic(lambda x, y: function(y, x), other)

    def sum(self, other, compact=False):
        """sum(t) = self(t) + other(t)."""
        return self.operation(other, operator.add, compact=compact)

    def difference(self, other, compact=False):
        """difference(t) = self(t) - other(t)."""
        return self.operation(other, operator.sub, compact=compact)

    def multiply(self, other, compact=False):
        """multiply(t) = self(t) * other(t)."""
        return self.operation(other, operator.mul, compact=compact)

    def logical_and(self, other, compact=False):
        """logical_and(t) = self(t) and other(t). Where one of them is
        UNKNOWN, the result is UNKNOWN only if it depends on it: `False &
        UNKNOWN` is False.

        """
        return self._operation(other, _and, compact=compact)

    def logical_or(self, other, compact=False):
        """logical_or(t) = self(t) or other(t). Where one of them is
        UNKNOWN, the result is UNKNOWN only if it depends on it: `True |
        UNKNOWN` is True.

        """
        return self._operation(other, _or, compact=compact)

    def logical_xor(self, other, compact=False):
        """logical_xor(t) = bool(self(t)) ^ bool(other(t))."""
        return self.operation(
            other, lambda x, y: bool(x) ^ bool(y), compact=compact
        )

    @staticmethod
    def _check_no_step(interval):
        if interval.step is not None:
            msg = f"an interval of time can't have a step, got {interval!r}"
            raise ValueError(msg)

    def __setitem__(self, time, value):
        """Allow a[time] = value syntax or a a[start:end]=value."""
        if isinstance(time, slice):
            self._check_no_step(time)
            return self.set_interval(time.start, time.stop, value)
        else:
            return self.set(time, value)

    def __getitem__(self, time):
        """Allow a[time] syntax."""
        if isinstance(time, slice):
            msg = "Syntax a[start:end] not allowed"
            raise ValueError(msg)  # noqa: TRY004
        else:
            return self.get(time)

    def __delitem__(self, time):
        """Allow del[time] syntax."""
        if isinstance(time, slice):
            self._check_no_step(time)
            return self.remove_points_from_interval(time.start, time.stop)
        else:
            return self.remove(time)

    def __add__(self, other):
        """Allow a + b syntax"""
        return self.sum(other)

    def __radd__(self, other):
        """Allow the operation 0 + TimeSeries() so that builtin sum function
        works on an iterable of TimeSeries.

        """
        return self._reflected(operator.add, other)

    def __sub__(self, other):
        """Allow a - b syntax"""
        return self.difference(other)

    def __mul__(self, other):
        """Allow a * b syntax"""
        return self.multiply(other)

    def __rsub__(self, other):
        """Allow 1 - a syntax"""
        return self._reflected(operator.sub, other)

    def __rmul__(self, other):
        """Allow 2 * a syntax"""
        return self._reflected(operator.mul, other)

    def __truediv__(self, other):
        """Allow a / b syntax"""
        return self._arithmetic(operator.truediv, other)

    def __rtruediv__(self, other):
        """Allow 1 / a syntax"""
        return self._reflected(operator.truediv, other)

    def __floordiv__(self, other):
        """Allow a // b syntax"""
        return self._arithmetic(operator.floordiv, other)

    def __rfloordiv__(self, other):
        """Allow 1 // a syntax"""
        return self._reflected(operator.floordiv, other)

    def __mod__(self, other):
        """Allow a % b syntax"""
        return self._arithmetic(operator.mod, other)

    def __rmod__(self, other):
        """Allow 1 % a syntax"""
        return self._reflected(operator.mod, other)

    def __pow__(self, other):
        """Allow a ** b syntax"""
        return self._arithmetic(operator.pow, other)

    def __rpow__(self, other):
        """Allow 2 ** a syntax"""
        return self._reflected(operator.pow, other)

    def __neg__(self):
        """Allow -a syntax"""
        return self._unary(operator.neg)

    def __pos__(self):
        """Allow +a syntax"""
        return self._unary(operator.pos)

    def __abs__(self):
        """Allow abs(a) syntax"""
        return self._unary(abs)

    def __and__(self, other):
        """Allow a & b syntax"""
        return self.logical_and(other)

    def __rand__(self, other):
        """Allow True & a syntax"""
        return self._operation(other, lambda x, y: _and(y, x))

    def __or__(self, other):
        """Allow a | b syntax"""
        return self.logical_or(other)

    def __ror__(self, other):
        """Allow False | a syntax"""
        return self._operation(other, lambda x, y: _or(y, x))

    def __xor__(self, other):
        """Allow a ^ b syntax"""
        return self.logical_xor(other)

    __rxor__ = __xor__

    def __invert__(self):
        """Time by time, `not a`. UNKNOWN stays UNKNOWN."""
        return self._unary(operator.not_)

    def __lt__(self, other):
        """Time by time, `a < b`."""
        return self.lt(other)

    def __le__(self, other):
        """Time by time, `a <= b`."""
        return self.le(other)

    def __gt__(self, other):
        """Time by time, `a > b`."""
        return self.gt(other)

    def __ge__(self, other):
        """Time by time, `a >= b`."""
        return self.ge(other)

    def __eq__(self, other):
        """`a == b`: whether two series have the same default and the same
        measurements, at the same times with the same values. So if it's
        True, nothing can tell them apart. NaN is the same as NaN, and
        UNKNOWN as UNKNOWN.

        To compare only the values over time, use `a.equals(b)`, and for
        a series of True and False at each time, `a.eq(b)`.

        """
        if not isinstance(other, TimeSeries):
            return NotImplemented
        mine, others = list(self.items()), list(other.items())
        # values are the same as when compacting: NaN is the same as NaN
        return (
            len(mine) == len(others)
            and _same_value(self.default, other.default)
            and all(
                t0 == t1 and _same_value(v0, v1)
                for (t0, v0), (t1, v1) in zip(mine, others, strict=True)
            )
        )

    __hash__ = None

    def equals(
        self,
        other,
        start=None,
        end=None,
        tolerance=None,
        *,
        mask=None,
        include_end=False,
    ):
        """Whether two time series have the same value at all times from
        `start` up to, but not including, `end`.

        Args:

            other (:obj:`TimeSeries`): What to compare with.

            start (optional): Only compare from this time. By default,
                compare from the beginning of time, so including the
                defaults.

            end (optional): Only compare before this time. By default,
                compare until the end of time.

            mask (:obj:`TimeSeries`, optional): Only compare at the times
                at which the mask is truthy. A mask that is UNKNOWN
                raises.

            include_end (bool): Also compare the values at exactly `end`,
                and at the end of each stretch in which the mask is
                truthy.

            tolerance (optional): Numbers that are at most this far
                apart count as the same.

        Unlike `==`, this doesn't look at when the measurements are: an
        extra measurement that repeats the value makes no difference.
        This asks whether two series say the same thing, so UNKNOWN is
        the same as UNKNOWN.

            >>> a = TimeSeries({0: 1, 5: 2}, default=0)
            >>> b = TimeSeries({0: 1, 3: 1, 5: 2})
            >>> a.equals(b)
            False
            >>> a.equals(b, start=0)
            True

        """
        if not isinstance(other, TimeSeries):
            msg = f"can only compare with a TimeSeries, got {other!r}"
            raise TypeError(msg)
        start, end = self._check_span(start, end)
        spans = [(start, end)]
        if mask is not None:
            # all of it first, so that a mask that is UNKNOWN anywhere raises
            spans = list(self._masked_periods("equals", start, end, mask))

        def values_differ(time):
            return not _same_value(self[time], other[time], tolerance)

        return not any(
            values_differ(t0)
            or (
                include_end
                and not infinity.is_infinite(t1)
                and values_differ(t1)
            )
            or any(
                values_differ(time)
                for ts in (self, other)
                for time in ts._d.islice(
                    ts._d.bisect_right(t0), ts._d.bisect_left(t1)
                )
            )
            for t0, t1 in spans
        )

    @staticmethod
    def _check_span(start, end):
        """Fill in the beginning and the end of time for a missing start
        and end, and check the order.

        """
        utils.check_ordered(start, end)
        start = -infinity.inf if start is None else start
        end = infinity.inf if end is None else end

        if start >= end:
            msg = f"start can't be >= end ({start} >= {end})"
            raise ValueError(msg)

        return start, end

    @staticmethod
    def _check_finite_span(name, start, end, call):
        if start is None or end is None:
            raise _no_answer_error(
                name,
                -infinity.inf if start is None else start,
                infinity.inf if end is None else end,
                call,
            )
        if infinity.is_infinite(start) or infinity.is_infinite(end):
            raise _no_answer_error(name, start, end, call)

    def _check_local_span(self, name, start, end, call):
        """Like _check_span, but compare in real time."""
        self._check_finite_span(name, start, end, call)
        zone = self._time_zone(start)
        start, end = self._check_span(
            utils.real_time(start), utils.real_time(end)
        )
        return utils.to_zone(start, zone), utils.to_zone(end, zone)

    def distribution_by_hour_of_day(
        self, first=0, last=23, start=None, end=None, unknown="raise"
    ):
        """List of (hour, distribution) for each hour of the day from
        `first` to `last`, of the time from `start` to `end` in that hour:
        the duration at each value, as for `distribution`.
        `start` and `end` are needed: for the time from the first to the
        last measurement, use `**ts.measured_span()`.

        """
        start, end = self._check_local_span(
            "distribution_by_hour_of_day",
            start,
            end,
            "ts.distribution_by_hour_of_day({})",
        )

        result = []
        for hour in range(first, last + 1):
            mask = hour_of_day(start, end, hour)
            result.append(
                (
                    hour,
                    self.distribution(start, end, mask=mask, unknown=unknown),
                )
            )

        return result

    def distribution_by_day_of_week(
        self, first=0, last=6, start=None, end=None, unknown="raise"
    ):
        """List of (day, distribution) for each day of the week from
        `first` to `last` (0 is Monday), of the time from `start` to `end`
        on that day: the duration at each value, as for `distribution`. `start` and `end` are needed: for the time from the
        first to the last measurement, use `**ts.measured_span()`.

        """
        start, end = self._check_local_span(
            "distribution_by_day_of_week",
            start,
            end,
            "ts.distribution_by_day_of_week({})",
        )

        result = []
        for week in range(first, last + 1):
            mask = day_of_week(start, end, week)
            result.append(
                (
                    week,
                    self.distribution(start, end, mask=mask, unknown=unknown),
                )
            )

        return result

    def plot(
        self,
        interpolate="previous",
        figure_width=12,
        linewidth=1,
        marker="o",
        markersize=3,
        color="#222222",
    ):
        """Create a plot of the time series data.

        Creates a visualization of the time series using matplotlib. The plot shows
        data points at each measurement time and connects them with lines using
        the specified interpolation method.

        Args:
            interpolate (str): "previous" (default) for steps, where each
                value stays the same until the next one, or "linear" for
                straight lines between the points. Where the value is
                UNKNOWN there is a gap.
            figure_width (float): Width of the figure in inches (default: 12)
            linewidth (float): Width of the connecting lines (default: 1)
            marker (str): Marker style for data points, using matplotlib marker
                notation (default: "o" for circular markers)
            markersize (float): Size of the markers for data points (default: 3)
            color (str): Color of the line and markers (default: "#222222")

        Returns:
            tuple: A tuple containing (figure, axes) matplotlib objects that can
            be further customized or saved to a file.

        Raises:
            ImportError: If matplotlib is not installed
            ValueError: If an invalid interpolation method is specified

        Examples:
            >>> ts = TimeSeries()
            >>> ts[0] = 0
            >>> ts[1] = 2
            >>> ts[3] = 1
            >>>
            >>> # Basic plot with default settings
            >>> fig, ax = ts.plot()
            >>>
            >>> # Custom plot with linear interpolation
            >>> fig, ax = ts.plot(
            ...     interpolate="linear",
            ...     figure_width=10,
            ...     linewidth=2,
            ...     marker="s",
            ...     markersize=5,
            ...     color="#FF5733"
            ... )
            >>>
            >>> # Save the plot to a file
            >>> fig.savefig("my_timeseries.png")
        """
        return plot.plot(
            self,
            interpolate=interpolate,
            figure_width=figure_width,
            linewidth=linewidth,
            marker=marker,
            markersize=markersize,
            color=color,
        )


def _slice_in_real_time(domain, start, end):
    """Slice a series of True and False, and end with False."""
    zone = getattr(start, "tzinfo", None)
    sliced = domain._in_real_time().slice(
        utils.real_time(start), utils.real_time(end)
    )
    result = TimeSeries(default=False)
    for time, value in sliced:
        result[utils.to_zone(time, zone)] = value
    result[end] = False
    return result


def _with_numpy_times(build, start, end, *args):
    """The mask that `build` makes for datetimes, at datetime64 times."""
    mask = build(
        utils.numpy_to_datetime(start),
        utils.numpy_to_datetime(end, round_up=True),
        *args,
    )
    result = TimeSeries(
        ((utils.datetime_to_numpy(t, start), v) for t, v in mask.items()),
        default=mask.default,
    )
    return _slice_in_real_time(result, start, end)


def hour_of_day(start, end, hour):
    if utils.is_numpy_datetime(start):
        return _with_numpy_times(hour_of_day, start, end, hour)
    if type(end) is datetime.date:
        msg = "dates have no hours, use datetimes instead"
        raise ValueError(msg)

    # start should be date, or if datetime, will use date of datetime
    floored = utils.datetime_floor(start)

    domain = TimeSeries(default=False)
    for day_start in utils.bin_edges(floored, end, "days", 1):
        interval_start = utils.wall_time(day_start, hour)
        interval_end = utils.wall_time(day_start, hour + 1)
        domain[interval_start] = True
        domain[interval_end] = False

    return _slice_in_real_time(domain, start, end)


def day_of_week(start, end, weekday):
    if utils.is_numpy_datetime(start):
        return _with_numpy_times(day_of_week, start, end, weekday)
    # allow weekday name or number
    number = utils.weekday_number(weekday)

    # start should be date, or if datetime, will use date of datetime
    floored = utils.floor_same_type(start, "days")

    domain = TimeSeries(default=False)
    days = utils.bin_edges(floored, end, "days", 1)
    for interval_start, interval_end in utils.pairwise(days):
        domain[interval_start] = interval_start.weekday() == number
        domain[interval_end] = False

    return _slice_in_real_time(domain, start, end)
