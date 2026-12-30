"""A step function that is slow and obviously correct.

The property tests compare traces with this model. To be worth anything it
has to be easier to check by eye than the library, so: a plain sorted list,
linear searches, one small loop for each rule, exact fractions, and nothing
imported from traces but the one value both have to agree on, ``UNKNOWN``.
The rules are written out in ``docs/principles.md`` and
``docs/semantics.rst``.

A start or end of ``None`` is the beginning or the end of time.
"""

import datetime
import itertools
import math
from fractions import Fraction

from traces import UNKNOWN


def plain(value):
    """The same as an ordinary Python number if it's a numpy number, because
    those wrap around when they get too large.
    """
    if getattr(getattr(value, "dtype", None), "kind", "mM") in "mM":
        return value  # its .item() is a date, a datetime or an int
    return value.item()


def exact(duration):
    """A duration as an exact number, in seconds if it's a timedelta."""
    nanoseconds = getattr(duration, "nanoseconds", None)
    if isinstance(duration, datetime.timedelta):
        microseconds = duration // datetime.timedelta(microseconds=1)
        return Fraction(microseconds, 10**6) + Fraction(nanoseconds or 0, 10**9)
    if getattr(getattr(duration, "dtype", None), "kind", None) == "m":
        # a numpy timedelta64
        nanoseconds = duration.astype("timedelta64[ns]").astype("int64")
        return Fraction(int(nanoseconds), 10**9)
    return Fraction(plain(duration))


def number(value):
    """A value as an exact number, unless it's infinite or NaN."""
    try:
        return Fraction(plain(value))
    except (ValueError, OverflowError):
        return value


def is_nan(value):
    return value is not None and value is not UNKNOWN and value != value


class NoAnswer(ValueError):
    """A calculation over an infinite time, which has no answer."""


class Unknown(ValueError):
    """A calculation over time at which the value isn't known."""


class Model:
    """``points`` is a list of (time, value). Later ones replace earlier
    ones at the same time.
    """

    def __init__(self, points=(), default=UNKNOWN):
        self.default = default
        self.points = []
        for time, value in points:
            self.set(time, value)

    # -- the function -------------------------------------------------------

    def at(self, time):
        """The value of the last measurement at or before `time`."""
        result = self.default
        for t, v in self.points:
            if t <= time:
                result = v
        return result

    def linear_at(self, time):
        """The value on the straight line between two measurements."""
        before = [(t, v) for t, v in self.points if t <= time]
        after = [(t, v) for t, v in self.points if t > time]
        if not before:
            return self.default
        if not after or before[-1][0] == time:
            return before[-1][1]
        (t0, v0), (t1, v1) = before[-1], after[0]
        if UNKNOWN in (v0, v1):
            return UNKNOWN
        share = exact(time - t0) / exact(t1 - t0)
        return number(v0) + share * (number(v1) - number(v0))

    def times(self):
        return [t for t, _ in self.points]

    # -- changing it --------------------------------------------------------

    def set(self, time, value):
        self.points = [(t, v) for t, v in self.points if t != time]
        self.points.append((time, value))
        self.points.sort(key=lambda point: point[0])

    def set_interval(self, start, end, value):
        end_value = self.at(end)
        self.points = [(t, v) for t, v in self.points if not (start < t < end)]
        self.set(start, value)
        self.set(end, end_value)

    def remove_between(self, start, end):
        """Remove the measurements in [start, end). None is no limit."""
        self.points = [
            (t, v)
            for t, v in self.points
            if (start is not None and t < start)
            or (end is not None and t >= end)
        ]

    # -- periods ------------------------------------------------------------

    def periods(self, start=None, end=None):
        """List of (t0, t1, value) between start and end."""
        inside = [
            t
            for t in self.times()
            if (start is None or t > start) and (end is None or t < end)
        ]
        cuts = [start, *inside, end]
        return [
            (t0, t1, self.default if t0 is None else self.at(t0))
            for t0, t1 in itertools.pairwise(cuts)
        ]

    def transitions(
        self,
        start=None,
        end=None,
        compact=True,
        include_start=True,
        include_end=False,
    ):
        """List of (time, previous value, value) for the measurements in
        [start, end), or with the ends that are included; with compact,
        only the ones that change the value.
        """
        result = []
        previous = self.default
        for t, v in self.points:
            after_start = (
                start is None or t > start or (include_start and t == start)
            )
            before_end = end is None or t < end or (include_end and t == end)
            inside = after_start and before_end
            if inside and not (compact and same_value(previous, v)):
                result.append((t, previous, v))
            previous = v
        return result

    def stretches(self, start=None, end=None):
        """The longest stretches of [start, end) in which the value is
        truthy, or UNKNOWN: list of (t0, t1, True or UNKNOWN).
        """
        result = []
        for t0, t1, value in self.periods(start, end):
            counts = UNKNOWN if value is UNKNOWN else bool(value)
            if result and result[-1][1] == t0 and result[-1][2] is counts:
                result[-1] = (result[-1][0], t1, counts)
            else:
                result.append((t0, t1, counts))
        return [stretch for stretch in result if stretch[2] is not False]

    def counted(self, start=None, end=None, mask=None):
        """The stretches of time that count, with a mask or without."""
        if mask is None:
            return [(start, end, True)]
        return mask.stretches(start, end)

    def known_stretches(self, start=None, end=None, mask=None):
        """The same, but the mask can't be UNKNOWN."""
        result = []
        for t0, t1, counts in self.counted(start, end, mask):
            if counts is UNKNOWN:
                raise Unknown
            result.append((t0, t1))
        return result

    # -- time spent ---------------------------------------------------------

    def weights(
        self, start=None, end=None, mask=None, linear=False, unknown="raise"
    ):
        """List of (value, time spent at it), one for each period."""
        rows = []
        for s0, s1, counts in self.counted(start, end, mask):
            if counts is UNKNOWN:
                rows.append((s0, s1, UNKNOWN))
                continue
            for t0, t1, value in self.periods(s0, s1):
                if linear and None not in (t0, t1):
                    value = self.linear_average(t0, t1)
                rows.append((t0, t1, value))
        if unknown == "exclude":
            rows = [row for row in rows if row[2] is not UNKNOWN]
        if any(t0 is None or t1 is None for t0, t1, _ in rows):
            raise NoAnswer
        if unknown == "raise" and any(value is UNKNOWN for _, _, value in rows):
            raise Unknown
        return [(value, exact(t1 - t0)) for t0, t1, value in rows]

    def linear_average(self, t0, t1):
        """Average of a straight line: halfway between its two ends."""
        before = [t for t in self.times() if t <= t0]
        after = [t for t in self.times() if t >= t1]
        if not before or not after:
            return self.at(t0)
        left, right = before[-1], after[0]
        if UNKNOWN in (self.at(left), self.at(right)):
            return UNKNOWN
        v0, v1 = number(self.at(left)), number(self.at(right))
        length = exact(right - left)
        first = v0 + (v1 - v0) * exact(t0 - left) / length
        last = v0 + (v1 - v0) * exact(t1 - left) / length
        return (first + last) / 2

    def distribution(self, *args, **kwargs):
        """List of [value, total time], in no particular order."""
        return add_up(self.weights(*args, **kwargs))

    def mean(self, *args, **kwargs):
        return weighted_mean(self.weights(*args, **kwargs))

    def all(
        self,
        start=None,
        end=None,
        unknown="raise",
        stop=False,
        mask=None,
        include_end=False,
    ):
        """Whether the value is truthy at all times; `any` if `stop`. With
        `include_end`, also at the end of each stretch that counts.
        """
        values = []
        for s0, s1, counts in self.counted(start, end, mask):
            if counts is UNKNOWN:
                values.append(UNKNOWN)
            else:
                values += [v for _, _, v in self.periods(s0, s1)]
            if include_end and s1 is not None:
                values.append(UNKNOWN if counts is UNKNOWN else self.at(s1))
        if unknown == "exclude":
            values = [v for v in values if v is not UNKNOWN]
        if unknown == "raise" and UNKNOWN in values:
            raise Unknown
        known = [bool(v) for v in values if v is not UNKNOWN]
        if stop in known:
            return stop
        return UNKNOWN if UNKNOWN in values else not stop

    def any(
        self,
        start=None,
        end=None,
        unknown="raise",
        mask=None,
        include_end=False,
    ):
        return self.all(start, end, unknown, True, mask, include_end)

    def n_points(
        self,
        start=None,
        end=None,
        mask=None,
        include_start=True,
        include_end=False,
    ):
        count = 0
        for s0, s1 in self.known_stretches(start, end, mask):
            for t in self.times():
                after = s0 is None or t > s0
                before = s1 is None or t < s1
                if (
                    (after and before)
                    or (include_start and t == s0)
                    or (include_end and t == s1)
                ):
                    count += 1
        return count

    def sample_times(self, period, start=None, end=None, mask=None):
        result = []
        for s0, s1 in self.known_stretches(start, end, mask):
            if s0 is None or s1 is None:
                raise NoAnswer
            k = 0
            time = s0
            while time <= s1:
                result.append(time)
                k += 1
                time = s0 + k * period
                # a float that misses the end only by rounding is the end
                if isinstance(time, float) and (
                    0 < abs(time - s1) < 1e-9 * period
                ):
                    time = s1
        return result

    def unknown_intervals(self, start=None, end=None, mask=None):
        result = []
        for s0, s1 in self.known_stretches(start, end, mask):
            for t0, t1, value in self.periods(s0, s1):
                if value is not UNKNOWN:
                    continue
                if result and result[-1][1] == t0:
                    result[-1] = (result[-1][0], t1)
                else:
                    result.append((t0, t1))
        return result


# -- histograms as a list of (value, count) ---------------------------------


def add_up(weighted):
    """Add up the counts of equal values."""
    result = []
    for value, count in weighted:
        for row in result:
            if row[0] == value or row[0] is value:
                row[1] += count
                break
        else:
            result.append([value, count])
    return result


def is_unknown(weighted):
    """Statistics are UNKNOWN if a value is, or if there are none."""
    counted = [(v, n) for v, n in weighted if n != 0]
    return not counted or any(v is UNKNOWN for v, _ in counted)


def weighted_mean(weighted):
    if is_unknown(weighted):
        return UNKNOWN
    rows = [(number(v), number(n)) for v, n in weighted if n != 0]
    return sum(v * n for v, n in rows) / sum(n for _, n in rows)


def weighted_variance(weighted):
    mean = weighted_mean(weighted)
    if mean is UNKNOWN:
        return UNKNOWN
    return weighted_mean(
        [((number(v) - mean) ** 2, n) for v, n in weighted if n != 0]
    )


def observed(weighted):
    """In order of value, without zero counts."""
    known = [(v, n) for v, n in weighted if n > 0]
    return sorted(known, key=lambda row: row[0])


def quantile(weighted, q, alpha, smallest_count=None):
    """See "Histogram" in docs/semantics.rst."""
    if is_unknown(weighted):
        return UNKNOWN
    rows = [(v, number(n)) for v, n in observed(add_up(weighted))]
    smallest = min(n for _, n in rows)
    if smallest_count is not None:
        smallest = min(smallest, number(smallest_count))
    margin = number(alpha) * smallest
    target = number(q) * sum(n for _, n in rows)

    # each value covers the cumulative counts from a to b
    flat = []
    a = 0
    for value, n in rows:
        b = a + n
        flat.append((a + margin, b - margin, value))
        a = b

    if target <= flat[0][0]:
        return flat[0][2]
    for (_, b0, v0), (a1, _, v1) in itertools.pairwise(flat):
        if target < b0:
            return v0
        if target == b0 == a1:
            return (number(v0) + number(v1)) / 2
        if target < a1:
            infinite = [v for v in (v0, v1) if v in (math.inf, -math.inf)]
            if infinite:
                return infinite[0]
            share = (target - b0) / (a1 - b0)
            return number(v0) + share * (number(v1) - number(v0))
    return flat[-1][2]


# -- several step functions -------------------------------------------------


def unless_unknown(function):
    """Where a value isn't known, the result isn't either."""

    def result(*values):
        if any(value is UNKNOWN for value in values):
            return UNKNOWN
        return function(*values)

    return result


def kleene_and(x, y):
    """`x and y`, which is only UNKNOWN if the answer depends on it."""
    known = [v for v in (x, y) if v is not UNKNOWN]
    for v in known:
        if not v:
            return v
    return UNKNOWN if len(known) < 2 else y


def kleene_or(x, y):
    known = [v for v in (x, y) if v is not UNKNOWN]
    for v in known:
        if v:
            return v
    return UNKNOWN if len(known) < 2 else y


def constant(value):
    """A constant is a series that has only a default."""
    return Model(default=value)


def combine(function, *models):
    """Apply `function` to the values at every time that anything changes,
    and to the defaults, which are the values before the first one. An
    error is an error, also for the defaults.
    """
    result = Model(default=function(*[m.default for m in models]))
    for t in {t for model in models for t in model.times()}:
        result.set(t, function(*[m.at(t) for m in models]))
    return result


def same_value(x, y, tolerance=None):
    if x is UNKNOWN or y is UNKNOWN:
        return x is y
    if x == y or (is_nan(x) and is_nan(y)):
        return True
    try:
        return tolerance is not None and abs(x - y) <= tolerance
    except TypeError:
        # only numbers can be close
        return False


def equals(a, b, start=None, end=None, tolerance=None):
    """Whether two models have the same value at all times in [start, end),
    where None is no limit. Cut the time at the measurements of both.
    """
    return all(
        same_value(a_value, b_value, tolerance)
        for t0, t1, a_value in a.periods(start, end)
        for _, _, b_value in b.periods(t0, t1)
    )


# -- calendar ---------------------------------------------------------------


def floor(moment, unit, n_units=1):
    """Step back one small unit at a time until reaching a boundary."""
    wall = datetime.datetime(
        moment.year,
        moment.month,
        moment.day,
        moment.hour,
        moment.minute,
        moment.second,
    )
    second = datetime.timedelta(seconds=1)
    day = datetime.timedelta(days=1)
    if unit == "seconds":
        while wall.second % n_units:
            wall -= second
        return wall
    wall = wall.replace(second=0)
    if unit == "minutes":
        while wall.minute % n_units:
            wall -= datetime.timedelta(minutes=1)
        return wall
    wall = wall.replace(minute=0)
    if unit == "hours":
        while wall.hour % n_units:
            wall -= datetime.timedelta(hours=1)
        return wall
    wall = wall.replace(hour=0)
    at_boundary = {
        "days": lambda d: (d.day - 1) % n_units == 0,
        "weeks": lambda d: (
            d.weekday() == 0 and (d.isocalendar()[1] - 1) % n_units == 0
        ),
        "months": lambda d: d.day == 1 and (d.month - 1) % n_units == 0,
        "years": lambda d: (
            (d.month, d.day) == (1, 1) and (d.year - 1) % n_units == 0
        ),
    }[unit]
    while not at_boundary(wall):
        wall -= day
    return wall


def next_boundary(wall, unit, n_units=1):
    """Step forward from the boundary `wall` to the end of its bin."""
    if unit not in ("months", "years"):
        return wall + datetime.timedelta(**{unit: n_units})
    for _ in range(n_units * (12 if unit == "years" else 1)):
        wall += datetime.timedelta(days=1)
        while wall.day != 1:
            wall += datetime.timedelta(days=1)
    return wall


def bins(start, end, unit, n_units=1):
    """List of (start, end) of the bins that cover [start, end), as clock
    times in the time zone of `start`.
    """

    def moment(wall):
        return wall.replace(tzinfo=start.tzinfo)

    result = []
    wall = floor(start, unit, n_units)
    while moment(wall) < end:
        after = next_boundary(wall, unit, n_units)
        result.append((moment(wall), moment(after)))
        wall = after
    return result
