"""A class for manipulating time series based on measurements at
unevenly-spaced times, see:

http://en.wikipedia.org/wiki/Unevenly_spaced_time_series

"""

import bisect
import csv
import datetime
import itertools
import numbers
import operator
import re
import warnings
from fractions import Fraction

from . import histogram, infinity, operations, plot, utils
from .sorted_dict import SortedDict

NotGiven = object()


def _is_truthy(_t0, _t1, value):
    return bool(value)


def _as_duration(value, time):
    """Convert a number of seconds or a timedelta to a duration that can
    be added to `time`.

    """
    if isinstance(time, datetime.date):
        if not isinstance(value, datetime.timedelta):
            return datetime.timedelta(seconds=float(value))
        return utils.fine(value)

    value = utils.duration_to_number(value)
    if isinstance(time, numbers.Integral) and isinstance(value, float):
        # adding a float to a large integer loses the last digits
        if value.is_integer():
            return int(value)
        if abs(time) >= 2**50:
            return Fraction(value)
    return value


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


def _function_of_defaults(function, defaults, *args):
    """The default for the result of an operation. If the function doesn't
    work because a default isn't known, then neither is the result.

    """
    try:
        return function(*args)
    except Exception:
        if any(default is None for default in defaults):
            return None
        raise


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

    def __init__(self, data=None, default=None):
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

    def __bool__(self):
        """Whether there is any value: a measurement, or a default."""
        return bool(self._d) or self.default is not None

    def is_empty(self):
        return len(self) == 0

    @staticmethod
    def linear_interpolate(v0, v1, t):
        if v0 is None or v1 is None:
            return None
        if type(v0) not in (int, float) or type(v1) not in (int, float):
            v0, v1 = utils.plain(v0), utils.plain(v1)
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
            interpolate (str): The interpolation method to use. Available options:
                - "previous": Use the value from the most recent measurement time
                   (step function / zero-order hold)
                - "linear": Use linear interpolation between adjacent measurements

        Returns:
            The interpolated value at the specified time

        Raises:
            ValueError: If an invalid interpolation method is specified

        Examples:
            >>> ts = TimeSeries()
            >>> ts[0] = 0
            >>> ts[10] = 10
            >>>
            >>> # Previous value interpolation (default)
            >>> ts.get(5)  # Returns 0
            >>>
            >>> # Linear interpolation
            >>> ts.get(5, interpolate="linear")  # Returns 5
        """
        if time != time:
            utils.check_ordered(time)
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
        value if it's different from what it would be anyway.

        """
        if (
            (len(self) == 0)
            or (not compact)
            or not utils.is_same(self.get(time), value)
        ):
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
                if not utils.is_same(new_value, value):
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
            if t in self._d or not utils.is_same(new_value, value):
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
            TimeSeries(default=None, {1: 5, 2: 3, 6: 1})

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
          TimeSeries(default=None, {1: 5, 6: 1})

        """
        previous_value = object()
        redundant = []
        for time, value in self:
            if utils.is_same(value, previous_value):
                redundant.append(time)
            previous_value = value
        for time in redundant:
            del self[time]

    def items(self):
        """ts.items() -> list of the (key, value) pairs in ts, as 2-tuples"""
        return self._d.items()

    def exists(self):
        """Returns a new TimeSeries where values are True when the original value is not None.

        Deprecated: Use `is_not_none()` instead, which has a clearer name.

        Returns:
            TimeSeries: A new TimeSeries with boolean values (True where original values
                        are not None, False where they are None)

        Examples:
            >>> ts = TimeSeries()
            >>> ts[0] = "data"
            >>> ts[1] = None
            >>> ts[2] = 42
            >>> exists_ts = ts.exists()
            >>> exists_ts[0]  # Returns True
            >>> exists_ts[1]  # Returns False
            >>> exists_ts[2]  # Returns True
        """
        warnings.warn(
            "The 'exists' method is deprecated. Use 'is_not_none' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.is_not_none()

    def is_not_none(self):
        """Returns a new TimeSeries where values are True when the original value is not None.

        This method checks for None values in the TimeSeries and creates a new
        TimeSeries with boolean values indicating presence (not None) or absence (None)
        of values.

        Returns:
            TimeSeries: A new TimeSeries with boolean values (True where original values
                        are not None, False where they are None)

        Examples:
            >>> ts = TimeSeries()
            >>> ts[0] = "data"
            >>> ts[1] = None
            >>> ts[2] = 42
            >>> exists_ts = ts.is_not_none()
            >>> exists_ts[0]  # Returns True
            >>> exists_ts[1]  # Returns False
            >>> exists_ts[2]  # Returns True
        """
        result = TimeSeries(default=self.default is not None)
        for t, v in self:
            result[t] = v is not None
        return result

    def remove(self, time):
        """Allow removal of measurements from the time series. This throws an
        error if the given time is not actually a measurement point.

        """
        try:
            del self._d[time]
        except KeyError as error:
            msg = f"no measurement at {time}"
            raise KeyError(msg) from error

    def remove_points_from_interval(self, start, end):
        """Remove all measurement points within a specified time interval.

        This method removes all measurement points that fall within the interval
        [start, end), not including the end point. Unlike `remove()`, this method
        won't raise KeyError if there are no points in the interval.

        Args:
            start: The start time of the interval (inclusive). If None,
                there is no lower limit.
            end: The end time of the interval (exclusive). If None,
                there is no upper limit.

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
        self._delete_range(start, end, inclusive=(True, False))

    def n_measurements(self):
        """Return the number of measurements in the time series."""
        return len(self._d)

    def __len__(self):
        """Number of points in the TimeSeries."""
        return self.n_measurements()

    def __repr__(self):
        """A detailed string representation for debugging.

        Returns:
            str: A string representation showing the class name, default value,
                 and all time-value pairs
        """

        def format_item(item):
            return "{!r}: {!r}".format(*item)

        items = dict(self._d.items())
        return f"{type(self).__name__}(default={self.default!r}, {items!r})"

    def __str__(self):
        """A human-readable string representation (truncated if it gets too long).

        Returns a string showing the class name, default value, and time-value pairs.
        If there are more than MAX_LENGTH items, the middle section is truncated.

        Returns:
            str: A formatted string representation of the TimeSeries
        """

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

        return f"{type(self).__name__}(default={self.default!r}, {{{items}}})"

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
        # todo: should this be able to take NotGiven, so that it would
        # be possible to filter for None explicitly?

        # if value is None, don't filter
        if value is None:

            def value_function(t0_, t1_, value_):
                return True

        # if value is a function, use the function to filter
        elif callable(value):
            value_function = value

        # if value is a constant other than None, then filter to
        # return only the intervals where the value equals the
        # constant
        else:

            def value_function(t0_, t1_, value_):
                return value_ == value

        return value_function

    def iterperiods(self, start=None, end=None, value=None):
        """This iterates over the periods (optionally, within a given time
        span) and yields (interval start, interval end, value) tuples.

        """

        # todo: add mask argument here.
        # todo: check whether this can be simplified with newer SortedDict

        start, end = self._check_span(start, end)

        value_function = self._value_function(value)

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
            if value_function(interval_t0, interval_t1, interval_value):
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
        if interval_t0 < end and value_function(
            interval_t0, end, interval_value
        ):
            yield interval_t0, end, interval_value

    def slice(self, start, end):
        """Return an equivalent TimeSeries that only has points between
        `start` and `end` (always starting at `start`)

        """
        start, end = self._check_span(start, end, allow_infinite=True)

        result = TimeSeries(default=self.default)
        for t0, t1, value in self.iterperiods(start, end):  # noqa: B007
            result[t0] = value

        result[t1] = self[t1]

        return result

    @staticmethod
    def _masked_periods(mask):
        """Yield the (start, end) of each longest period in which the mask
        is truthy, however many measurements the mask has in it.

        """
        period = None
        for t0, t1, _ in mask.iterperiods(value=_is_truthy):
            if period is not None and period[1] == t0:
                period = period[0], t1
            else:
                if period is not None:
                    yield period
                period = t0, t1
        if period is not None:
            yield period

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
        is_number = not isinstance(sampling_period, datetime.timedelta)
        if (
            not isinstance(step, float)
            and not isinstance(start, float)
            and not (
                is_date
                and is_number
                and step.total_seconds() != sampling_period
            )
        ):
            # these can be added up without rounding errors
            time = start
            while time <= end:
                yield time
                time += step
            return

        # multiply instead of adding up, because rounding errors would add
        # up too: ten steps of 0.1 have to get to 1.0
        if is_date:
            # round to microseconds only after multiplying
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
    ):
        """Sampling at regular time periods.

        Args:

            sampling_period: The time between samples, in seconds if
                the times are datetimes and this is a number.

            start (optional): Time of the first sample. By default, the
                first time point will be used.

            end (optional): No samples are taken after this time, but
                there can be one at exactly this time. By default, the
                last time point will be used.

            interpolate (str, optional): "previous" (default) or
                "linear", see `get`.

            mask (:obj:`TimeSeries`, optional): Only sample while the
                mask is truthy. Sampling starts again at the start of
                each period in which it is.

        Returns:

            A list of (time, value) pairs.

        """
        ts = self._in_real_time()
        zone = self._time_zone(start, mask, end)
        start, end, mask = ts._check_boundaries(start, end, mask=mask)

        self._check_regularization(start, end, sampling_period)

        times = [
            time
            for t0, t1 in self._masked_periods(mask)
            for time in self._regular_times(t0, t1, sampling_period)
        ]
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
    ):
        """Sampling on intervals by using some operation (mean,max,min).

        It can be called either with sampling_period, [start], [end]
        or with a idx as a DateTimeIndex.

        The returing pandas.Series will be indexed either on
        pandas.date_range(start,end,freq=sampling_period) or on idx.

        :param sampling_period: the sampling period
        :param start: the start time of the sampling
        :param end: the end time of the sampling
        :param idx: a DateTimeIndex with the start times of the intervals
        :param operation: "mean", "max" or "min"
        :return: a pandas Series with the Trace sampled
        """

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
            return by_midnight.sample_interval(idx=idx, operation=operation)

        if idx is None:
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
                first, last, freq=sampling_period, inclusive="both"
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
            time = edge0
            while time < edge1:
                value = values[index]
                next_time = times[index + 1]
                if next_time <= edge1:
                    index += 1
                else:
                    next_time = edge1
                if value is not None and next_time > time:
                    weighted.append((value, next_time - time))
                time = max(time, next_time)
            result.append(function(weighted) if weighted else float("nan"))

        return pd.Series(result, index=idx[:-1], name=1)

    def moving_average(
        self,
        sampling_period,
        window_size=None,
        start=None,
        end=None,
        placement="center",
        pandas=False,
    ):
        """Averaging over regular intervals.

        The result is a list of (time, mean) pairs, at the same times as
        `sample`. Each is the mean over a window that is in the middle of
        the window ("center"), at the start ("left") or at the end
        ("right"), depending on `placement`.

        """
        if placement not in ("center", "left", "right"):
            msg = f'unknown placement "{placement}"'
            raise ValueError(msg)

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
            before = window / 2
            if isinstance(window, numbers.Real):
                # stay exact when the times are too large for a float
                before = Fraction(utils.plain(window)) / 2
                is_float = isinstance(start, float) and abs(start) >= 2**50
                if before.denominator == 1 and not is_float:
                    # faster, and exact unless a float is this large
                    before = int(before)
        else:
            before = 0 * window if placement == "left" else window
        _check_whole_days(start, window, before)

        result = []
        for current_time in self._regular_times(start, end, sampling_period):
            window_start = _minus(current_time, before)
            window_end = _minus(current_time, before - window)

            # calculate mean over window and add (t, v) tuple to list
            mean = ts.mean(window_start, window_end)
            if isinstance(mean, Fraction):
                mean = float(mean)
            result.append((utils.to_zone(current_time, zone), mean))

        # convert to pandas Series if pandas=True
        if pandas:
            try:
                import pandas as pd
            except ImportError as error:
                msg = "can't have pandas=True if pandas is not installed"
                raise ImportError(msg) from error

            result = pd.Series(
                [v for t, v in result],
                index=[t for t, v in result],
            )

        return result

    @staticmethod
    def rebin(binned, key_function):
        result = SortedDict()
        for bin_start, value in binned.items():
            new_bin_start = key_function(bin_start)
            try:
                result[new_bin_start] += value
            except KeyError:
                result[new_bin_start] = value

        return result

    def bin(
        self,
        unit,
        n_units=1,
        start=None,
        end=None,
        mask=None,
        smaller=None,
        transform="distribution",
    ):
        """Divide the time between `start` and `end` in bins, and calculate
        something for each.

        Args:

            unit (str): "years", "months", "weeks", "days", "hours",
                "minutes" or "seconds".

            n_units (int): Number of units in each bin. The first bin
                starts at `start`, rounded down with
                `utils.datetime_floor`.

            start (optional): Time before this isn't counted. By
                default, the first time point will be used.

            end (optional): Time from here on isn't counted, so that the
                last bin can be a partial one. By default, the last time
                point will be used.

            mask (:obj:`TimeSeries`, optional): Only count the time when
                the mask is truthy.

            smaller (optional): Result of an earlier call with smaller
                bins. Add up those instead of starting from the data.
                Then `start`, `end` and `mask` are the ones that were
                used for the smaller bins.

            transform (str): Name of the method to use for each bin:
                "distribution" (default), "n_points" or "mean".

        Returns:

            A :obj:`SortedDict` from the start of each bin to its result.

        """
        if mask is not None and mask.is_empty():
            return SortedDict()

        if start is not None and utils.real_time(start) == utils.real_time(end):
            return SortedDict()

        # use smaller if available
        if smaller:
            if transform == "mean":
                msg = "can't add up the means of smaller bins"
                raise ValueError(msg)
            small_bins = sorted(smaller)
            bins = utils.bin_edges(
                utils.floor_same_type(small_bins[0], unit, n_units),
                small_bins[-1],
                unit,
                n_units,
            )
            return self.rebin(
                smaller, lambda x: bins[bisect.bisect_right(bins, x) - 1]
            )

        ts = self._in_real_time()
        zone = self._time_zone(start, mask, end)
        start, end, mask = ts._check_boundaries(start, end, mask=mask)
        if infinity.is_infinite(start) or infinity.is_infinite(end):
            msg = "start and end must be finite"
            raise ValueError(msg)
        if start == end:
            return SortedDict()
        # the first and last bin can be partly outside of start and end
        mask = mask & self._span_mask(start, end)

        function = getattr(ts, transform)
        # the mean has no total to normalize by
        kwargs = {} if transform == "mean" else {"normalized": False}

        first = utils.floor_same_type(
            utils.to_zone(start, zone), unit=unit, n_units=n_units
        )
        bins = utils.bin_edges(first, end, unit, n_units)

        result = SortedDict()
        for bin_start, bin_end in utils.pairwise(bins):
            result[bin_start] = function(
                utils.real_time(bin_start),
                utils.real_time(bin_end),
                mask=mask,
                **kwargs,
            )

        return result

    def mean(self, start=None, end=None, mask=None, interpolate="previous"):
        """This calculated the average value of the time series over the given
        time range from `start` to `end`, when `mask` is truthy.

        """
        return self.distribution(
            start=start, end=end, mask=mask, interpolate=interpolate
        ).mean()

    def distribution(
        self,
        start=None,
        end=None,
        normalized=True,
        mask=None,
        interpolate="previous",
    ):
        """Calculate the distribution of values over the given time range from
        `start` to `end`.

        Args:

            start (orderable, optional): The lower time bound of
                when to calculate the distribution. By default, the
                first time point will be used.

            end (orderable, optional): The upper time bound of
                when to calculate the distribution. By default, the
                last time point will be used.

            normalized (bool): If True, distribution will sum to
                one. If False and the time values of the TimeSeries
                are datetimes, the units will be seconds.

            mask (:obj:`TimeSeries`, optional): A domain on which to
                calculate the distribution.

            interpolate (str, optional): Method for interpolating
                between measurement points: either "previous"
                (default) or "linear". Note: if "previous" is used,
                then the resulting histogram is exact. If "linear" is
                given, then the values used for the histogram are the
                average value for each segment -- the mean of this
                histogram will be exact, but higher moments (variance)
                will be approximate.

        Returns:

            :obj:`Histogram` with the results.

        """

        ts = self._in_real_time()
        start, end, mask = ts._check_boundaries(start, end, mask=mask)

        if interpolate not in ("previous", "linear"):
            # raises the error for an unknown method
            self.get(start, interpolate=interpolate)

        counter = histogram.Histogram()
        for i_start, i_end in self._masked_periods(mask):
            for t0, t1, value in ts.iterperiods(i_start, i_end):
                duration = utils.duration_to_number(
                    _minus(t1, t0),
                    units="seconds",
                )
                if interpolate == "linear":
                    value = ts._average_linear(t0, t1)
                counter[value] += duration

        # divide by total duration if result needs to be normalized
        if normalized:
            return counter.normalized()
        else:
            return counter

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
        share = ((t0 - left_time) + (t1 - left_time)) / (
            2 * (right_time - left_time)
        )
        return self.linear_interpolate(left_value, right_value, share)

    def n_points(
        self,
        start=-infinity.inf,
        end=+infinity.inf,
        mask=None,
        include_start=True,
        include_end=False,
        normalized=False,
    ):
        """Calculate the number of points over the given time range from
        `start` to `end`.

        Args:

            start (orderable, optional): The lower time bound of when
                to calculate the distribution. By default, start is
                -infinity.

            end (orderable, optional): The upper time bound of when to
                calculate the distribution. By default, the end is
                +infinity.

            mask (:obj:`TimeSeries`, optional): A
                domain on which to calculate the distribution.

        Returns:

             `int` with the result

        """
        # just go ahead and return 0 if we already know it regardless
        # of boundaries
        if not self.n_measurements():
            return 0

        ts = self._in_real_time()
        start, end, mask = ts._check_boundaries(start, end, mask=mask)

        count = 0
        for i_start, i_end in self._masked_periods(mask):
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

        if normalized:
            count /= self.n_measurements()

        return count

    @staticmethod
    def iter_merge_transitions(timeseries_list):
        """Yield (time, index, previous_value, new_value) for each
        transition across all timeseries.

        This is more memory-efficient than iter_merge for large numbers
        of timeseries because it yields individual transitions instead
        of copying the full state list at each step.

        Uses a flat-sort strategy: all transitions are extracted into a
        single list and sorted once, rather than using a priority queue.
        See docs/merge_strategies.rst for a detailed comparison of merge
        implementation approaches with benchmarks.

        Args:
            timeseries_list: An iterable of TimeSeries objects.

        Yields:
            Tuples of (time, index, previous_value, new_value) where:
                - time: the time of the transition
                - index: which timeseries changed
                - previous_value: the value before the transition
                - new_value: the value after the transition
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

    @classmethod
    def iter_merge(cls, timeseries_list):
        """Iterate through several time series in order, yielding (time, list)
        tuples where list is the values of each individual TimeSeries
        in the list at time t.

        Note: yields a full K-element list copy at each unique time.
        For large K, consider iter_merge_transitions which yields
        individual O(1) transitions instead. See
        docs/merge_strategies.rst for details.

        """
        timeseries_list = list(timeseries_list)
        if not timeseries_list:
            return

        state = [ts.default for ts in timeseries_list]
        previous_t = object()
        first = True
        for t, index, _prev, value in cls.iter_merge_transitions(
            timeseries_list
        ):
            if not first and t != previous_t:
                yield previous_t, list(state)
            state[index] = value
            previous_t = t
            first = False

        if not first:
            yield previous_t, list(state)

    @classmethod
    def merge(cls, ts_list, compact=True, operation=None):
        """Iterate through several time series in order, yielding (time,
        `value`) where `value` is the either the list of each
        individual TimeSeries in the list at time t (in the same order
        as in ts_list) or the result of the optional `operation` on
        that list of values.
        """
        # this goes through the list twice, so make sure that's possible
        ts_list = list(ts_list)

        # If operation is not given then the default is the list
        # of defaults of all time series
        # If operation is given, then the default is the result of
        # the operation over the list of all defaults, or None if that's
        # not possible
        default = [ts.default for ts in ts_list]
        if operation:
            default = _function_of_defaults(operation, default, default)

        data = {}
        previous = None
        for t, merged in cls.iter_merge(ts_list):
            value = merged if operation is None else operation(merged)
            if data and compact and utils.is_same(previous, value):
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
    def count_by_value(cls, ts_list):
        """Return a dict mapping each state value to a TimeSeries that
        counts how many of the input timeseries are in that state at
        each point in time.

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

        for t, _index, prev_val, new_val in cls.iter_merge_transitions(ts_list):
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
        default=None,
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
        default=None,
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
            time_transform = lambda t: (
                t.isoformat() if hasattr(t, "isoformat") else t
            )
        if value_transform is None:
            value_transform = lambda v: v

        # Create the JSON data structure
        if dict_format:
            # Dictionary format: {"t1": v1, "t2": v2, ...}
            data = {
                utils.plain(time_transform(t)): utils.plain(value_transform(v))
                for t, v in self.items()
            }
        else:
            # List format: [{"time": t1, "value": v1}, ...]
            data = [
                {
                    "time": utils.plain(time_transform(t)),
                    "value": utils.plain(value_transform(v)),
                }
                for t, v in self.items()
            ]

        if filename is not None:
            with open(filename, "w") as outfile:
                json.dump(data, outfile, indent=2)
            return None
        else:
            return json.dumps(data, indent=2)

    def operation(self, other, function, default=NotGiven):
        """Calculate "elementwise" operation either between this TimeSeries
        and another one, i.e.

        operation(t) = function(self(t), other(t))

        or between this timeseries and a constant:

        operation(t) = function(self(t), other)

        If it's another time series, the measurement times in the
        resulting TimeSeries will be the union of the sets of
        measurement times of the input time series. If it's a
        constant, the measurement times will not change.

        A constant is shorthand for a TimeSeries that only has a
        default.

        The default is the value before the first measurement, so the
        same function is used on the defaults. If that fails because one
        of them is None, the default of the result is None. Set `default`
        to use something else.

        """

        if default is NotGiven:
            other_default = (
                other.default if isinstance(other, TimeSeries) else other
            )
            default = _function_of_defaults(
                function,
                [self.default, other_default],
                self.default,
                other_default,
            )

        if isinstance(other, TimeSeries):
            data = {time: function(value, other[time]) for time, value in self}
            for time, value in other:
                if time not in data:
                    data[time] = function(self[time], value)
        else:
            data = {time: function(value, other) for time, value in self}
        return TimeSeries(data, default=default)

    def to_bool(self, invert=False, default=NotGiven):
        """Return the truth value of each element.


        Args:

            invert: opposite truth values

            default: If default is not explicitly given, convert it
             like the values

        None means "not known" rather than "false", so it stays None.

        Returns:

            :obj:`TimeSeries` with the results.

        """

        def function(x, y):
            if x is None:
                return None
            return bool(x) != invert

        return self.operation(None, function, default=default)

    def threshold(self, value, inclusive=False):
        """Return True if > than treshold value (or >= threshold value if
        inclusive=True).

        """

        function = operator.ge if inclusive else operator.gt
        return self.operation(value, operations.unknown_if_none(function))

    def _arithmetic(self, function, other):
        """Do arithmetic with another time series or a constant. The
        result is None whenever one of the two is None.

        """
        return self.operation(other, operations.unknown_if_none(function))

    def _reflected(self, function, other):
        """Like _arithmetic, with the constant on the left."""
        return self._arithmetic(lambda x, y: function(y, x), other)

    def sum(self, other):
        """sum(x, y) = x(t) + y(t).

        To count None as nothing instead, use `merge` with
        `operation=traces.operations.ignorant_sum`.

        """
        if not isinstance(other, TimeSeries):
            return self._arithmetic(operator.add, other)
        add = operations.unknown_if_none(operator.add)
        return TimeSeries.merge(
            [self, other], operation=lambda values: add(*values)
        )

    def difference(self, other):
        """difference(x, y) = x(t) - y(t)."""
        return self._arithmetic(operator.sub, other)

    def multiply(self, other):
        """mul(t) = self(t) * other(t)."""
        return self._arithmetic(operator.mul, other)

    def logical_and(self, other):
        """logical_and(t) = self(t) and other(t)."""
        return self.operation(other, lambda x, y: x and y)

    def logical_or(self, other):
        """logical_or(t) = self(t) or other(t)."""
        return self.operation(other, lambda x, y: x or y)

    def logical_xor(self, other):
        """logical_xor(t) = self(t) ^ other(t)."""
        return self._arithmetic(lambda x, y: bool(x) ^ bool(y), other)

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
        return self._arithmetic(lambda x, _: -x, 0)

    def __pos__(self):
        """Allow +a syntax"""
        return self._arithmetic(lambda x, _: +x, 0)

    def __abs__(self):
        """Allow abs(a) syntax"""
        return self._arithmetic(lambda x, _: abs(x), 0)

    def __and__(self, other):
        """Allow a & b syntax"""
        return self.logical_and(other)

    def __rand__(self, other):
        """Allow True & a syntax"""
        return self.operation(other, lambda x, y: y and x)

    def __or__(self, other):
        """Allow a | b syntax"""
        return self.logical_or(other)

    def __ror__(self, other):
        """Allow False | a syntax"""
        return self.operation(other, lambda x, y: y or x)

    def __xor__(self, other):
        """Allow a ^ b syntax"""
        return self.logical_xor(other)

    __rxor__ = __xor__

    def __invert__(self):
        """Allow ~a syntax"""
        return self.to_bool(invert=True)

    def __eq__(self, other):
        if not isinstance(other, TimeSeries):
            return NotImplemented
        # compare as part of a list, which is how the values are compared
        mine = [self.default, *self.items()]
        others = [other.default, *other.items()]
        try:
            return mine == others
        except (TypeError, ValueError):
            # some of the values are arrays or pandas.NA
            return utils.is_same(mine, others)

    def equals(self, other, start=None, end=None):
        """Whether two time series have the same value at all times from
        `start` up to, but not including, `end`.

        Args:

            other (:obj:`TimeSeries`): What to compare with.

            start (optional): Only compare from this time. By default,
                compare from the beginning of time, so including the
                defaults.

            end (optional): Only compare before this time. By default,
                compare until the end of time.

        Unlike `==`, this doesn't look at when the measurements are: an
        extra measurement that repeats the value makes no difference.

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
        start, end = self._check_span(start, end, allow_infinite=True)

        def values_differ(time):
            return not utils.is_same(self[time], other[time])

        return not values_differ(start) and not any(
            values_differ(time)
            for ts in (self, other)
            for time in ts._d.islice(
                ts._d.bisect_right(start), ts._d.bisect_left(end)
            )
        )

    def _check_boundary(self, value, allow_infinite, lower_or_upper):
        if lower_or_upper == "lower":
            infinity_value = -infinity.inf
            method_name = "first_key"
        elif lower_or_upper == "upper":
            infinity_value = infinity.inf
            method_name = "last_key"
        else:
            msg = (
                f'`lower_or_upper` must be "lower" or "upper", '
                f"got {lower_or_upper}"
            )
            raise ValueError(msg)

        if value is None:
            if allow_infinite:
                return infinity_value
            else:
                try:
                    return getattr(self, method_name)()
                except IndexError as error:
                    msg = (
                        f"can't use '{method_name}' for default "
                        f"{lower_or_upper} boundary of empty TimeSeries"
                    )
                    raise KeyError(msg) from error
        else:
            return value

    def _check_span(self, start, end, allow_infinite=False):
        """Fill in the default for start and end, and check the order."""
        utils.check_ordered(start, end)
        start = self._check_boundary(start, allow_infinite, "lower")
        end = self._check_boundary(end, allow_infinite, "upper")

        if start >= end:
            msg = f"start can't be >= end ({start} >= {end})"
            raise ValueError(msg)

        return start, end

    @staticmethod
    def _span_mask(start, end):
        return TimeSeries({start: True, end: False}, default=False)

    def _check_boundaries(self, start, end, mask=None):
        if mask is not None and mask.is_empty():
            msg = "mask can not be empty"
            raise ValueError(msg)

        if self._is_real_time:
            start, end = utils.real_time(start), utils.real_time(end)
        if mask is not None:
            mask = mask._in_real_time()

        # if only a mask is passed in, return mask boundaries and mask
        if start is None and end is None and mask is not None:
            return mask.first_key(), mask.last_key(), mask

        start, end = self._check_span(start, end)

        span_mask = self._span_mask(start, end)
        mask = span_mask if mask is None else mask & span_mask

        return start, end, mask

    def _check_local_span(self, start, end):
        """Like _check_span, but compare in real time."""
        zone = self._time_zone(start)
        start, end = self._in_real_time()._check_span(
            utils.real_time(start), utils.real_time(end)
        )
        return utils.to_zone(start, zone), utils.to_zone(end, zone)

    def distribution_by_hour_of_day(
        self, first=0, last=23, start=None, end=None
    ):
        start, end = self._check_local_span(start, end)

        result = []
        for hour in range(first, last + 1):
            mask = hour_of_day(start, end, hour)
            result.append((hour, self.distribution(mask=mask)))

        return result

    def distribution_by_day_of_week(
        self, first=0, last=6, start=None, end=None
    ):
        start, end = self._check_local_span(start, end)

        result = []
        for week in range(first, last + 1):
            mask = day_of_week(start, end, week)
            result.append((week, self.distribution(mask=mask)))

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
            interpolate (str): Interpolation method between points. Options are:
                - "previous": Step-like plot where each value stays constant until
                  the next value (default)
                - "linear": Straight lines between data points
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


def hour_of_day(start, end, hour):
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
