"""A step function that is slow and obviously correct.

The property tests compare traces with this model. To be worth anything it
has to be easier to check by eye than the library, so: a plain sorted list,
linear searches, one small loop for each rule, exact fractions, and nothing
imported from traces. The rules are written out in ``docs/semantics.rst``.
"""

import datetime
import itertools
import math
from fractions import Fraction


def plain(value):
    """The same as an ordinary Python number if it's a numpy number, because
    those wrap around when they get too large.
    """
    return value.item() if hasattr(value, "dtype") else value


def exact(duration):
    """A duration as an exact number, in seconds if it's a timedelta."""
    nanoseconds = getattr(duration, "nanoseconds", None)
    if isinstance(duration, datetime.timedelta):
        microseconds = duration // datetime.timedelta(microseconds=1)
        return Fraction(microseconds, 10**6) + Fraction(nanoseconds or 0, 10**9)
    return Fraction(plain(duration))


def number(value):
    """A value as an exact number, unless it's infinite or NaN."""
    try:
        return Fraction(plain(value))
    except (ValueError, OverflowError):
        return value


def is_nan(value):
    return value is not None and value != value


class Model:
    """``points`` is a list of (time, value). Later ones replace earlier
    ones at the same time.
    """

    def __init__(self, points=(), default=None):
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

    def periods(self, start, end):
        """List of (t0, t1, value) between start and end."""
        cuts = [start, *(t for t in self.times() if start < t < end), end]
        return [(t0, t1, self.at(t0)) for t0, t1 in itertools.pairwise(cuts)]

    def masked_stretches(self, start, end):
        """The longest stretches of [start, end) with a truthy value."""
        stretches = []
        for t0, t1, value in self.periods(start, end):
            if not value:
                continue
            if stretches and stretches[-1][1] == t0:
                stretches[-1] = (stretches[-1][0], t1)
            else:
                stretches.append((t0, t1))
        return stretches

    def span(self, start=None, end=None, mask=None):
        """Fill in default boundaries. Returns a list of stretches."""
        if mask is not None and start is None and end is None:
            start, end = mask.times()[0], mask.times()[-1]
        start = self.times()[0] if start is None else start
        end = self.times()[-1] if end is None else end
        if mask is None:
            return start, end, [(start, end)]
        return start, end, mask.masked_stretches(start, end)

    # -- time spent ---------------------------------------------------------

    def weights(self, start=None, end=None, mask=None, linear=False):
        """List of (value, time spent at it), one for each period."""
        _, _, stretches = self.span(start, end, mask)
        result = []
        for s0, s1 in stretches:
            for t0, t1, value in self.periods(s0, s1):
                if linear:
                    value = self.linear_average(t0, t1)
                result.append((value, exact(t1 - t0)))
        return result

    def linear_average(self, t0, t1):
        """Average of a straight line: halfway between its two ends."""
        before = [t for t in self.times() if t <= t0]
        after = [t for t in self.times() if t >= t1]
        if not before or not after:
            return self.at(t0)
        left, right = before[-1], after[0]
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

    def n_points(
        self,
        start=None,
        end=None,
        mask=None,
        include_start=True,
        include_end=False,
    ):
        count = 0
        _, _, stretches = self.span(start, end, mask)
        for s0, s1 in stretches:
            for t in self.times():
                if (
                    s0 < t < s1
                    or (include_start and t == s0)
                    or (include_end and t == s1)
                ):
                    count += 1
        return count

    def sample_times(self, period, start=None, end=None, mask=None):
        _, _, stretches = self.span(start, end, mask)
        result = []
        for s0, s1 in stretches:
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


def weighted_mean(weighted):
    known = [(number(v), number(n)) for v, n in weighted if v is not None]
    total = sum(n for _, n in known)
    if not total:
        return None
    return sum(v * n for v, n in known) / total


def weighted_variance(weighted):
    mean = weighted_mean(weighted)
    if mean is None:
        return None
    return weighted_mean([
        ((number(v) - mean) ** 2, n) for v, n in weighted if v is not None
    ])


def observed(weighted):
    """In order of value, without None and without zero counts."""
    known = [(v, n) for v, n in weighted if v is not None and n > 0]
    return sorted(known, key=lambda row: row[0])


def quantile(weighted, q, alpha, smallest_count=None):
    """See "Histogram" in docs/semantics.rst."""
    rows = [(v, number(n)) for v, n in observed(add_up(weighted))]
    if not rows:
        return None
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


def unless_none(function):
    """Arithmetic with something that isn't known isn't known."""

    def result(*values):
        if any(value is None for value in values):
            return None
        return function(*values)

    return result


def constant(value):
    """A constant is a series that has only a default."""
    return Model(default=value)


def combine(function, *models):
    """Apply `function` to the values at every time that anything changes,
    and to the defaults, which are the values before the first one.

    An error is an error, also for the defaults. But if one of the defaults
    isn't known, the default of the result isn't known either.
    """
    result = Model()
    try:
        result.default = function(*[m.default for m in models])
    except Exception:
        if not any(m.default is None for m in models):
            raise
    for t in {t for model in models for t in model.times()}:
        result.set(t, function(*[m.at(t) for m in models]))
    return result


def equals(a, b, start=None, end=None):
    """Whether two models have the same value at all times in [start, end),
    where None is no limit.
    """
    times = [
        t
        for t in [start, *a.times(), *b.times()]
        if t is not None
        and (start is None or t >= start)
        and (end is None or t < end)
    ]
    same_start = start is not None or a.default == b.default
    return same_start and all(a.at(t) == b.at(t) for t in times)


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
