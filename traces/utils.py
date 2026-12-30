import calendar
import datetime
import decimal
import itertools
import math
import numbers
import re
from fractions import Fraction

from .infinity import inf


def plain(value):
    """Convert a numpy number to a Python one, which can't overflow. A
    datetime64 or timedelta64 stays as it is, because it could become a
    date, a datetime or an int, depending on its unit.

    """
    dtype = getattr(value, "dtype", None)
    if (
        getattr(dtype, "kind", "mM") not in "mM"
        and getattr(value, "ndim", None) == 0
    ):
        return value.item()
    return value


def fine(duration):
    """Give a pandas Timedelta its smallest unit, because dividing one that
    is in seconds rounds to seconds.

    """
    if hasattr(duration, "as_unit"):
        try:
            return duration.as_unit("ns")
        except ValueError:
            # nanoseconds only go up to 292 years
            return duration.as_unit("us")
    return duration


def _order_error(time):
    """The error for a value that can't be a time, because it can't be put
    in order with others like it, or None if it can be.

    A value that can be ordered can be compared with itself, so this
    refuses None, complex numbers and dicts (the comparison raises:
    TypeError) and NaN and NaT (it's False: ValueError). Sets compare
    with themselves, but only partly: of two sets, neither need be the
    smaller.

    """
    if isinstance(time, set | frozenset):
        error = TypeError
    else:
        try:
            if time <= time:
                return None
        except (TypeError, ValueError):
            error = TypeError
        else:
            error = ValueError
    msg = f"{time!r} can't be a time; it isn't orderable"
    if time is None:
        msg += " (as start or end, None means no limit)"
    return error(msg)


def check_time(time):
    """Refuse a value that can't be a time, with an error that says why."""
    error = _order_error(time)
    if error is not None:
        raise error


def _kind(time):
    """The type of a time, where naive and aware datetimes differ."""
    return type(time), getattr(time, "tzinfo", 0) is None


def _comparison_error(error, times):
    """A TypeError like `error`, from sorting or searching `times`, that
    names two of them that can't be compared and says what to do. None if
    there aren't two like that, so that `error` stays as it is.

    """
    if not isinstance(error, TypeError):
        return None
    examples = {}
    for time in times:
        examples.setdefault(_kind(time), time)
    for a, b in itertools.combinations(examples.values(), 2):
        try:
            a < b  # noqa: B015
            b < a  # noqa: B015
        except TypeError:
            break
    else:
        return None
    msg = (
        f"{a!r} and {b!r} can't both be times in one series, because "
        f"they can't be compared ({error})."
    )
    if isinstance(a, str) is not isinstance(b, str):
        msg += (
            "\n  To use text as times, convert it first, for example with "
            "datetime.datetime.fromisoformat()."
        )
    elif isinstance(a, datetime.datetime) and isinstance(b, datetime.datetime):
        msg += "\n  Give every time a time zone, or none of them."
    return TypeError(msg)


def check_ordered(*times):
    """Refuse start and end times that can't be times. None is allowed,
    because it means no limit.

    """
    for time in times:
        if time is not None:
            check_time(time)


def _none_error(error, values):
    """If one of `values` is None, a TypeError like `error` with a note
    on what None means in traces and how to say "not known" instead.
    Otherwise None, so that `error` stays as it is.

    """
    if _NONE_NOTE in str(error) or not any(v is None for v in values):
        return None
    return type(error)(f"{error}\n{_NONE_NOTE}")


_NONE_NOTE = (
    "  traces treats None as an ordinary value, not as unknown.\n"
    "  If None means the value isn't known, replace it first:  "
    "ts.replace(None, traces.UNKNOWN)"
)


_PLAIN_TYPES = frozenset({int, float, bool, str, type(None)})


def is_same(value, other):
    """Compare two values, where arrays are the same if every element is."""
    if type(value) in _PLAIN_TYPES and type(other) in _PLAIN_TYPES:
        return value == other

    if type(value) in (list, tuple) and type(other) is type(value):
        # the same object counts as the same, as it does for Python
        return len(value) == len(other) and all(
            x is y or is_same(x, y) for x, y in zip(value, other, strict=True)
        )

    shape = getattr(value, "shape", None)
    other_shape = getattr(other, "shape", None)
    if (shape or other_shape) and shape != other_shape:
        return False

    result = value == other
    if shape:
        # twice, because a data frame gives the result for each column
        result = result.all()
        return bool(getattr(result, "all", lambda: result)())
    try:
        return bool(result)
    except TypeError:
        # comparing with pandas.NA is neither true nor false
        return value is other


def duration_to_number(duration, units="seconds"):
    """If duration is already a numeric type, then just return
    duration. If duration is a timedelta, return a duration in
    seconds.

    TODO: allow for multiple types of units.

    """
    if is_numpy_timedelta(duration):
        # numpy counts a timedelta64 as an integer in its own units
        return float(numpy_seconds(duration))
    if isinstance(duration, decimal.Decimal):
        if not duration.is_finite():
            msg = "Can't convert infinite duration to number"
            raise ValueError(msg)
        # exact, and unlike a Decimal it can be mixed with floats
        return Fraction(duration)
    if isinstance(duration, numbers.Integral | numbers.Real):
        if isinstance(duration, float) and math.isinf(duration):
            msg = "Can't convert infinite duration to number"
            raise ValueError(msg)
        return plain(duration)
    elif isinstance(duration, datetime.timedelta):
        if units == "seconds":
            if hasattr(duration, "nanoseconds"):
                # total_seconds() of pandas can leave out the nanoseconds
                return duration / datetime.timedelta(seconds=1)
            return duration.total_seconds()
        else:
            msg = 'unit "%s" is not supported' % units
            raise NotImplementedError(msg)
    elif duration in (inf, -inf):
        msg = "Can't convert infinite duration to number"
        raise ValueError(msg)
    else:
        msg = "duration is an unknown type (%s)" % duration
        raise TypeError(msg)


def is_numpy_datetime(time):
    return getattr(getattr(time, "dtype", None), "kind", None) == "M"


def is_numpy_timedelta(duration):
    return getattr(getattr(duration, "dtype", None), "kind", None) == "m"


def _numpy_unit(value):
    """The unit of a datetime64 or timedelta64, like "D" or "ns"."""
    return str(value.dtype).partition("[")[2].removesuffix("]")


def _nanoseconds_per(timedelta64, unit):
    """How many nanoseconds there are in one `unit`, or None for years
    and months, which have no fixed length.

    """
    try:
        return int(timedelta64(1, unit) / timedelta64(1, "ns"))
    except (TypeError, ValueError):
        return None


def numpy_seconds(duration):
    """The exact number of seconds in a timedelta64, as a Fraction. In
    Python's integers, because 300 years overflow nanoseconds in numpy.

    """
    per_unit = _nanoseconds_per(type(duration), _numpy_unit(duration))
    if per_unit is None:
        msg = f"{duration} has no fixed length in seconds"
        raise ValueError(msg)
    return Fraction(int(duration.astype("int64")) * per_unit, 10**9)


def numpy_duration(seconds, time):
    """A timedelta64 of exactly `seconds` to add to the datetime64 `time`:
    in the unit of `time` if it's a whole number of them, so that the
    result keeps the unit, and otherwise in seconds or nanoseconds.

    """
    timedelta64 = type(time - time)
    # to the nanosecond, which is as fine as datetime64s usually go, and
    # because a float is a little off: 2e-6 is 2.0000000000000002e-06
    nanoseconds = round(Fraction(seconds) * 10**9)
    unit = _numpy_unit(time)
    per_unit = _nanoseconds_per(timedelta64, unit)
    if per_unit and nanoseconds % per_unit == 0:
        return timedelta64(nanoseconds // per_unit, unit)
    if nanoseconds % 10**9 == 0:
        return timedelta64(nanoseconds // 10**9, "s")
    return timedelta64(nanoseconds, "ns")


def time_midpoint(t0, t1):
    """Return the midpoint between two time values."""
    duration = t1 - t0
    if is_numpy_datetime(t0):
        return t0 + numpy_duration(numpy_seconds(duration) / 2, t0)
    if real_time(t0) is not t0:
        middle = time_midpoint(real_time(t0), real_time(t1))
        return to_zone(middle, t0.tzinfo)
    if type(t0) is datetime.date and duration.days % 2:
        msg = f"there is no date in the middle of {t0} and {t1}"
        raise ValueError(msg)
    midpoint = t0 + fine(duration) / 2
    if isinstance(duration, numbers.Integral):
        # a float can't hold the middle of large integers, e.g. epoch
        # timestamps in nanoseconds: it might even be outside [t0, t1]
        exact = t0 + Fraction(int(duration), 2)
        if midpoint != exact:
            return exact
    return midpoint


def convert_args_to_list(args):
    """Convert all iterable pairs of inputs into a list of list"""
    list_of_pairs = []
    if len(args) == 0:
        return []

    if any(isinstance(arg, list | tuple) for arg in args):
        # Domain([[1, 4]])
        # Domain([(1, 4)])
        # Domain([(1, 4), (5, 8)])
        # Domain([[1, 4], [5, 8]])
        if len(args) == 1 and any(
            isinstance(arg, list | tuple) for arg in args[0]
        ):
            for item in args[0]:
                list_of_pairs.append(list(item))
        else:
            # Domain([1, 4])
            # Domain((1, 4))
            # Domain((1, 4), (5, 8))
            # Domain([1, 4], [5, 8])
            for item in args:
                list_of_pairs.append(list(item))
    else:
        # Domain(1, 2)
        if len(args) == 2:
            list_of_pairs.append(list(args))
        else:
            msg = f"The argument type is invalid. {args}"
            raise TypeError(msg)

    return list_of_pairs


def real_time(time):
    """Convert a datetime for which Python does arithmetic by what the clock
    says to UTC, so that durations are right if the clocks change.

    """
    tz = getattr(time, "tzinfo", None)
    if tz is None or type(tz) is datetime.timezone or _knows_offset(time):
        return time
    return time.astimezone(datetime.timezone.utc)


def to_zone(time, zone):
    """Convert the result of a calculation with `real_time` back."""
    if zone is None or getattr(time, "tzinfo", None) is zone:
        return time
    if time.tzinfo is datetime.timezone.utc:
        return time.astimezone(zone)
    return time


def _knows_offset(dt):
    """Whether arithmetic on this datetime is in real time. That's the case
    for pandas and pytz, but not for a datetime with a ZoneInfo.

    """
    return hasattr(dt, "tz_localize") or hasattr(dt.tzinfo, "localize")


def _in_same_zone(naive, dt, is_dst=None):
    """Interpret a date and time in the time zone of `dt`.

    If the clocks went back, so that this is not unique, take the one with
    the same daylight saving time as `dt`.
    """
    if getattr(dt, "tzinfo", None) is None:
        return naive
    naive = naive.replace(tzinfo=None)
    if is_dst is None:
        is_dst = bool(dt.dst())
    if hasattr(dt, "tz_localize"):
        return (
            type(dt)(naive)
            .tz_localize(None)
            .tz_localize(
                dt.tzinfo, ambiguous=is_dst, nonexistent="shift_forward"
            )
        )
    if hasattr(dt.tzinfo, "localize"):
        tz = dt.tzinfo
        result = tz.normalize(tz.localize(naive, is_dst=is_dst))
        if result.replace(tzinfo=None) < naive:
            # the clock skips this, so go forward and not back
            result = tz.normalize(tz.localize(naive, is_dst=False))
        return result
    # the same fold only makes sense for a time near to `dt`
    is_near = abs(naive - dt.replace(tzinfo=None)) < datetime.timedelta(days=1)
    local = naive.replace(tzinfo=dt.tzinfo, fold=dt.fold if is_near else 0)
    return _skip_gap(local)


def _skip_gap(local):
    """If the clocks went forward and skipped this time, get the first
    time after that.

    """
    before = local.replace(fold=0).utcoffset()
    after = local.replace(fold=1).utcoffset()
    if after <= before:
        return local

    # The clocks changed somewhere in the hour (usually) before this time
    # if it's interpreted with the old offset.
    high = local.replace(fold=0).astimezone(datetime.timezone.utc)
    low = high - (after - before)
    second = datetime.timedelta(seconds=1)
    while high - low > second:
        middle = low + (high - low) // second // 2 * second
        if middle.astimezone(local.tzinfo).utcoffset() == after:
            high = middle
        else:
            low = middle
    return high.replace(microsecond=0).astimezone(local.tzinfo)


def wall_time(midnight, hours):
    """The first time that the clock says this on the day of `midnight`."""
    delta = datetime.timedelta(hours=hours)
    if getattr(midnight, "tzinfo", None) is None:
        return midnight + delta
    # midnight itself can be skipped, and then the day starts later
    naive = midnight.replace(tzinfo=None, hour=0, minute=0) + delta
    return _in_same_zone(naive, midnight.replace(fold=0), is_dst=True)


def datetime_shift(dt, unit, amount):
    """Add a number of units to a date or datetime."""
    if unit in ("months", "years"):
        months = amount * (12 if unit == "years" else 1)
        years, month = divmod(dt.month - 1 + months, 12)
        year, month = dt.year + years, month + 1
        # e.g. one month after January 31 is the last day of February
        day = min(dt.day, calendar.monthrange(year, month)[1])
        naive = dt.replace(year=year, month=month, day=day)
        return _in_same_zone(naive, dt)

    shifted = dt + datetime.timedelta(**{unit: amount})
    tz = getattr(dt, "tzinfo", None)
    if tz is None:
        return shifted
    if unit in ("weeks", "days") or not _knows_offset(dt):
        # days start at midnight, also after the clocks have changed
        naive = dt.replace(tzinfo=None) + datetime.timedelta(**{unit: amount})
        return _in_same_zone(naive, dt)
    if hasattr(dt, "tz_localize"):
        return shifted
    # pytz needs to update the offset
    return tz.normalize(shifted)


def datetime_range(start_dt, end_dt, unit, n_units=1, inclusive_end=False):
    """A range of datetimes/dates."""
    if n_units <= 0:
        msg = f"n_units must be > 0, got {n_units}"
        raise ValueError(msg)
    if (
        isinstance(start_dt, datetime.date)
        and not isinstance(start_dt, datetime.datetime)
        and unit not in ("years", "months", "weeks", "days")
    ):
        msg = f"can't step through dates by {unit}, use datetimes instead"
        raise ValueError(msg)

    current = start_dt
    n_steps = 0
    while current < end_dt or (inclusive_end and current == end_dt):
        yield current
        # always count from the start, so that a short month doesn't
        # move all of the later steps
        n_steps += 1
        current = datetime_shift(start_dt, unit, n_steps * n_units)


def numpy_to_datetime(time, round_up=False):
    """A datetime64 as a datetime, which only has microseconds."""
    result = time.astype("datetime64[us]")
    if round_up and result < time:
        result += type(time - time)(1, "us")
    return result.item()


def datetime_to_numpy(value, like):
    """A datetime as a datetime64 in the unit of `like`, if it fits in
    it, and otherwise in seconds, which every bin edge fits in.

    """
    result = type(like)(value, _numpy_unit(like))
    if numpy_to_datetime(result) != value:
        result = type(like)(value, "s")
    return result


# every way to write each unit of a bin size
_UNIT_NAMES = {
    "seconds": ("s", "sec", "secs", "second", "seconds"),
    "minutes": ("min", "mins", "minute", "minutes"),
    "hours": ("h", "hr", "hrs", "hour", "hours"),
    "days": ("d", "day", "days"),
    "weeks": ("w", "wk", "wks", "week", "weeks"),
    "months": ("mo", "mon", "mons", "month", "months"),
    "quarters": ("q", "qtr", "qtrs", "quarter", "quarters"),
    "years": ("y", "yr", "yrs", "year", "years"),
}
_UNITS = {name: unit for unit, names in _UNIT_NAMES.items() for name in names}

# the counts that divide the next larger unit evenly, so that the bins are
# the same whatever time they start from; any number of years is fine
_EVEN_COUNTS = {
    "seconds": (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60),
    "minutes": (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60),
    "hours": (1, 2, 3, 4, 6, 8, 12, 24),
    "days": (1,),
    "weeks": (1,),
    "months": (1, 2, 3, 4, 6, 12),
    "quarters": (1, 2, 4),
}
_LARGER = {
    "seconds": "minute",
    "minutes": "hour",
    "hours": "day",
    "days": "month",
    "weeks": "year",
    "months": "year",
    "quarters": "year",
}


def multiple_below(value, width):
    """The k such that k * width <= value < (k + 1) * width."""
    if isinstance(value, numbers.Rational) and isinstance(
        width, numbers.Rational
    ):
        k = value // width
    else:
        k = math.floor(value / width)
    # by rounding, k can be one off either way
    if k * width > value:
        k -= 1
    elif (k + 1) * width <= value:
        k += 1
    return k


def check_bin_width(width):
    """Raise unless `width` is a number above 0."""
    if isinstance(width, bool) or not 0 < width < float("inf"):
        msg = f"the size of the bins has to be above 0, got {width!r}"
        raise ValueError(msg)


def divides_evenly(unit, n_units):
    """Whether `n_units` of `unit` divide the next larger unit evenly."""
    return unit == "years" or n_units in _EVEN_COUNTS.get(unit, ())


def parse_bin_size(text):
    """The (unit, count) of a bin size like "15min", "2 hours" or "month".

    The count has to divide the next larger unit evenly: 15 minutes or 6
    hours, but not 7 minutes or 2 days, which would give different bins
    for different start times.

    """
    match = re.fullmatch(r"\s*(\d*)\s*([A-Za-z]+)\s*", text)
    name = match.group(2).lower() if match else None
    if name == "m":
        msg = f"{text!r} could be minutes or months; use 'min' or 'mo'"
        raise ValueError(msg)
    if name not in _UNITS:
        msg = (
            f"{text!r} isn't a bin size; use a unit like 'hours', '15min' "
            "or '3 months', or pass the edges of the bins"
        )
        raise ValueError(msg)
    unit = _UNITS[name]
    count = int(match.group(1)) if match.group(1) else 1
    if count < 1:
        msg = f"{text!r} isn't a bin size; the count has to be at least 1"
        raise ValueError(msg)
    if not divides_evenly(unit, count):
        counts = ", ".join(str(c) for c in _EVEN_COUNTS[unit])
        larger = _LARGER[unit]
        article = "an" if larger == "hour" else "a"
        msg = (
            f"{text!r} doesn't divide {article} {larger} evenly, so the bins "
            f"would depend on where they start; use a count of {counts}, "
            "or pass the edges of the bins"
        )
        raise ValueError(msg)
    if unit == "quarters":
        return "months", 3 * count
    return unit, count


def bin_edges(first, end, unit, n_units):
    """The start of each bin until `end`, and the end of the last one."""
    if is_numpy_datetime(first):
        # the calendar is in datetime
        edges = bin_edges(
            numpy_to_datetime(first),
            numpy_to_datetime(end, round_up=True),
            unit,
            n_units,
        )
        result = [datetime_to_numpy(edge, first) for edge in edges]
        if any(edge.dtype != first.dtype for edge in result):
            # all in one unit
            result = [type(first)(edge, "s") for edge in edges]
        return result
    is_date = not isinstance(first, datetime.datetime)
    end = real_time(end)
    edges = [first]
    n_steps = 0
    while real_time(edges[-1]) < end:
        n_steps += 1
        edge = datetime_shift(first, unit, n_steps * n_units)
        # the first might be later than its bin's start by the clock, if
        # that was skipped; times that know their offset step hours,
        # minutes and seconds in real time
        by_clock = unit not in ("hours", "minutes", "seconds")
        by_clock = by_clock or not _knows_offset(edge)
        if not is_date and by_clock:
            even = divides_evenly(unit, n_units)
            edge = floor_datetime(edge, unit, n_units if even else 1)
        # clock times that were skipped are all at the same time
        if real_time(edge) > real_time(edges[-1]):
            edges.append(edge)
    return edges


def _at(dt, year, month=1, day=1, hour=0, minute=0, second=0):
    """A datetime in the same time zone as `dt`."""
    naive = datetime.datetime(year, month, day, hour, minute, second)
    return _in_same_zone(naive, dt)


def floor_datetime(dt, unit, n_units=1):
    """Floor a datetime to nearest n units. For example, if we want to
    floor to nearest three months, starting with 2016-05-06-yadda, it
    will go to 2016-04-01. Or, if starting with 2016-05-06-11:45:06
    and rounding to nearest fifteen minutes, it will result in
    2016-05-06-11:45:00.

    The result has the same time zone as `dt`.
    """
    if n_units <= 0:
        msg = f"n_units must be > 0, got {n_units}"
        raise ValueError(msg)

    if unit == "years":
        return _at(dt, dt.year - (dt.year - 1) % n_units)
    elif unit == "months":
        return _at(dt, dt.year, dt.month - (dt.month - 1) % n_units)
    elif unit == "weeks":
        # the ISO year can differ from the year around January 1
        iso_year, iso_week, _ = dt.isocalendar()
        new_week = iso_week - (iso_week - 1) % n_units
        monday = datetime.date.fromisocalendar(iso_year, new_week, 1)
        return _at(dt, monday.year, monday.month, monday.day)
    elif unit == "days":
        return _at(dt, dt.year, dt.month, dt.day - (dt.day - 1) % n_units)

    today = (dt.year, dt.month, dt.day)
    if unit == "hours":
        return _at(dt, *today, dt.hour - dt.hour % n_units)
    elif unit == "minutes":
        return _at(dt, *today, dt.hour, dt.minute - dt.minute % n_units)
    elif unit == "seconds":
        new_second = dt.second - dt.second % n_units
        return _at(dt, *today, dt.hour, dt.minute, new_second)
    else:
        msg = f"Unknown unit type {unit}"
        raise ValueError(msg)


def datetime_floor(value, unit="days", n_units=1):
    # if it's a date, convert to datetime at start of day
    if type(value) is datetime.date:
        value = datetime.datetime.combine(value, datetime.time())

    if isinstance(value, datetime.datetime):
        return floor_datetime(value, unit, n_units)
    elif value == -inf:
        return -inf
    elif value == inf:
        return inf
    else:
        msg = f"must be date, datetime, or inf; got {value}"
        raise ValueError(msg)


def floor_same_type(value, unit, n_units=1):
    """Like datetime_floor, but the result for a date is a date, and for
    a datetime64 a datetime64.

    """
    if is_numpy_datetime(value):
        floored = floor_same_type(numpy_to_datetime(value), unit, n_units)
        return datetime_to_numpy(floored, value)
    floored = datetime_floor(value, unit, n_units)
    return floored.date() if type(value) is datetime.date else floored


WEEKDAY_LOOKUP = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def weekday_number(value):
    if isinstance(value, numbers.Integral):
        if 0 <= value < 7:
            return int(value)
        msg = "must be value from 0-6"
        raise ValueError(msg)

    name = value.lower() if isinstance(value, str) else value
    # Monday is 0, so check for the name and not for a truthy number
    if name in WEEKDAY_LOOKUP:
        return WEEKDAY_LOOKUP[name]
    msg = f"must be a valid weekday, got {value}"
    raise ValueError(msg)


def pairwise(iterable):
    """given an interable `p1, p2, p3, ...`
    it iterates through pairwise tuples `(p0, p1), (p1, p2), ...`"""
    it = iter(iterable)
    a = next(it, None)

    for b in it:
        yield (a, b)
        a = b
