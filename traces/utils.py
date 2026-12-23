import calendar
import datetime
import numbers
from fractions import Fraction

from .infinity import inf


def duration_to_number(duration, units="seconds"):
    """If duration is already a numeric type, then just return
    duration. If duration is a timedelta, return a duration in
    seconds.

    TODO: allow for multiple types of units.

    """
    if isinstance(duration, numbers.Integral | numbers.Real):
        return duration
    elif isinstance(duration, datetime.timedelta):
        if units == "seconds":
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


def time_midpoint(t0, t1):
    """Return the midpoint between two time values."""
    duration = t1 - t0
    midpoint = t0 + duration / 2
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


def datetime_shift(dt, unit, amount):
    """Add a number of units to a date or datetime."""
    if unit in ("months", "years"):
        months = amount * (12 if unit == "years" else 1)
        years, month = divmod(dt.month - 1 + months, 12)
        year, month = dt.year + years, month + 1
        # e.g. one month after January 31 is the last day of February
        day = min(dt.day, calendar.monthrange(year, month)[1])
        return dt.replace(year=year, month=month, day=day)
    return dt + datetime.timedelta(**{unit: amount})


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


def _at(dt, year, month=1, day=1, hour=0, minute=0, second=0):
    """A datetime in the same time zone as `dt`."""
    naive = datetime.datetime(year, month, day, hour, minute, second)
    if hasattr(dt.tzinfo, "localize"):
        # pytz needs to look up the offset for each datetime
        return dt.tzinfo.localize(naive)
    return naive.replace(tzinfo=dt.tzinfo)


def floor_datetime(dt, unit, n_units=1):
    """Floor a datetime to nearest n units. For example, if we want to
    floor to nearest three months, starting with 2016-05-06-yadda, it
    will go to 2016-04-01. Or, if starting with 2016-05-06-11:45:06
    and rounding to nearest fifteen minutes, it will result in
    2016-05-06-11:45:00.

    The result has the same time zone as `dt`.
    """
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
