.. _semantics:

What the numbers mean
=====================

This page is the written rule for what every calculation in traces
returns. The test suite checks the library against a deliberately simple
model of these rules (``tests/reference_model.py``).

The step function
-----------------

A ``TimeSeries`` is a function of time that has a value at *all* times: the
value at ``t`` is the value of the latest measurement at or before ``t``.
Before the first measurement it is ``default``. Think of ``default`` as the
value at the beginning of time, as if it was measured at minus infinity. It
is not counted as a measurement, for example by ``n_points``, ``len`` or
``is_empty``.

Two measurements never share a time; the last one written wins.

Everything else follows from that:

* Methods do the same thing at every time, so also to the default.
* Operators are shorthand for methods: ``a - b`` is ``a.difference(b)``.
* A constant is shorthand for a series that only has a default: ``ts + 1``
  has the same value at all times as ``ts + TimeSeries(default=1)``.
* What raises an error in Python for the values at some time, raises the same
  error in traces. The exception is ``None``, which means "not known":
  arithmetic with something that isn't known gives something that isn't
  known.

* **Times** can be anything totally ordered. Calculations that need
  durations also need subtraction: int, float, ``Fraction``, ``datetime``
  (naive or aware) and pandas ``Timestamp`` all work. ``NaN`` and ``NaT``
  are not ordered, so using one as a time raises ``ValueError``, also when
  looking up a value. ``date`` works too, as long as everything added to it
  is a whole number of days (otherwise ``ValueError``).
* **Values** can be anything. ``None`` means "not known".
* **Durations** are real elapsed time, for every kind of time zone. A day
  on which the clocks change counts 23 or 25 hours, and sampling every 24
  hours moves to a different clock time. To follow the calendar, use
  ``bin`` or ``utils.datetime_range``.
* Python treats two datetimes with the same ``ZoneInfo`` and the same clock
  time as equal, also if one is in the hour that is repeated when the clocks
  go back. So measurements at the same clock time in both of those hours
  overwrite each other, and looking up a value by ``ts[t]`` goes by the
  clock. Everything with a duration, so also ``sample``, goes by real time.
  Use UTC for the times if that hour matters.
* The result never depends on the size of the times. Integer nanosecond
  timestamps give the same answer as the same series shifted to zero.

Periods, masks and boundaries
-----------------------------

* ``start`` and ``end`` default to the first and last measurement. A
  calculation over time covers ``[start, end)``. ``start >= end`` raises
  ``ValueError`` (``bin`` returns an empty result if it's given
  ``start == end``). So does an infinite duration.
* A mask is another ``TimeSeries``; time counts where the mask is
  *truthy*. If only a mask is given, the boundaries are the mask's first
  and last times. How the mask is split into measurements never matters,
  only its value at each time.
* ``iterperiods(start, end, value)`` yields ``(t0, t1, value)`` for each
  stretch between consecutive measurements, cut at ``start`` and ``end``.
  ``value`` keeps the periods equal to a constant, or for which
  ``value(t0, t1, v)`` is truthy.
* ``slice(start, end)`` has the same value as the original everywhere in
  ``[start, end]``, with measurements at exactly ``start``, ``end`` and the
  measurements between them.
* ``n_points`` counts measurements in the masked time. Each maximal
  stretch of truthy mask is one interval, closed on the left if
  ``include_start`` and on the right if ``include_end``. ``normalized``
  divides by the number of measurements.
* ``del ts[a:b]`` and ``remove_points_from_interval(a, b)`` remove the
  measurements in ``[a, b)``; ``None`` means unbounded.

Distribution, mean and sampling
-------------------------------

* ``distribution`` gives the time spent at each value (seconds for
  datetimes), or the fraction of the time if ``normalized``.
  With ``interpolate="linear"`` each period counts at its average value.
* With ``interpolate="linear"`` the value is on the straight line between
  the measurements before and after. At the time of a measurement it is that
  measurement, and after the last one it stays the same. Next to a
  measurement of ``None`` it isn't known, so ``None``.
* ``mean`` is the time-weighted average of ``distribution``. Time at
  ``None`` is left out of both the sum and the total; if there is nothing
  else, the mean is ``None``.
* ``sample(period, start, end)`` looks the series up at ``start + k *
  period`` for ``k = 0, 1, ...`` up to **and including** ``end``. A float
  that misses ``end`` only by rounding, like ``3 * 0.1`` for 0.3, counts as
  ``end``. For datetimes a period can be a number of seconds, and ``k *
  period`` is rounded to microseconds. With a
  mask, sampling starts again at the start of each maximal truthy stretch
  and includes both of its ends.
* ``moving_average(period, window)`` is the ``mean`` of the window
  ``[t - w/2, t + w/2)`` (``"center"``), ``[t, t + w)`` (``"left"``) or
  ``[t - w, t)`` (``"right"``) at the same times ``t`` as ``sample``.
* Dates count as midnight in ``sample_interval`` with an index, and
  ``distribution_by_hour_of_day`` raises ``ValueError`` for them.
* ``sample_interval`` gives, for every pair of neighbouring index times,
  the time-weighted mean, the largest or the smallest value the series
  *takes* in ``[t_i, t_i+1)``. ``None`` is left out as in ``mean``; an
  interval with nothing else is ``NaN``. Only whole periods are returned.
* ``bin(unit, n_units)`` divides ``[floor(start), end)`` in bins of equal
  length starting at ``datetime_floor(start, unit, n_units)``. Time outside
  ``[start, end)`` is not counted. The last bin is kept even if ``end``
  cuts it short. Days, weeks, months and years start at midnight in the
  time zone, or at the first time after it if the clocks skipped midnight.
  Clock times that were skipped have no bin. With a ``ZoneInfo``, the hour
  that is repeated is counted in the bin that has the last clock time
  before the clocks go back. Bins with ``smaller=`` are the same bins, added up from a
  finer binning; that's not possible for means.
* ``datetime_floor`` returns the latest unit boundary that is not after
  its argument and keeps its time zone. A ``n_units`` below 1 raises
  ``ValueError``. Weeks start on Monday and are
  numbered by ISO week; ``n_units`` counts from the first week of the ISO
  year, month of the year, day of the month, hour of the day, and so on.

Histogram
---------

* ``None`` keys are left out of statistics. Keys with a zero count are not
  observed: they never affect ``min``, ``max`` or a quantile.
* All ``NaN`` keys are the same key. If one was observed, every statistic
  is ``NaN``.
* Order statistics of values that can't be ordered raise
  ``UnorderableElements``, a ``TypeError``.
* ``quantile(q)`` never decreases as ``q`` grows. With ``alpha=0`` it is
  the inverse of the empirical distribution function: the smallest
  observed value whose cumulative share is above ``q``, averaged with the
  one below when ``q`` falls exactly between two values; ``q=0`` is the
  minimum and ``q=1`` the maximum. If the counts are floats, "exactly"
  allows for rounding. ``alpha`` must be from 0 to 0.5. For
  ``alpha > 0``, a value whose count covers cumulative count ``a`` to ``b``
  is returned from ``a + alpha * s`` to ``b - alpha * s`` with straight
  lines between neighbours, where ``s`` is ``smallest_count`` (never more
  than the smallest observed count, which is also the default). Between
  an infinite value and another one it is the infinite value (the lower
  one if both are).

Merging and operators
---------------------

* ``merge(list, operation)`` has at each time the list of the values of
  the inputs, or ``operation`` of that list. That includes the default.
* An operator applies the same function to the defaults as to the
  values: ``(a - b)[t]`` is ``a[t] - b[t]`` at *every* ``t``, also before
  the first measurement. This holds for ``+ - * / // % **``, ``& | ^``,
  ``threshold`` and ``operation``, and for a constant on either side.
  ``operation(..., default=x)`` sets the default to ``x`` instead.
* If the function raises an error for the defaults: the default is ``None``
  if one of the defaults (or the constant) is ``None``, because then the result
  isn't known. Otherwise the error is raised.
* Arithmetic, ``^`` and ``threshold`` give ``None`` where an operand is
  ``None``. The functions given to ``merge`` and ``operation`` are called
  with every value, also ``None``. For a sum that leaves ``None`` out, use
  ``merge(list, operation=traces.operations.ignorant_sum)``.
* ``a & b`` and ``a | b`` return one of the operands, like ``and`` and
  ``or``. ``a ^ b`` is ``bool(a) ^ bool(b)``. ``~a`` is ``not a`` and
  ``to_bool`` is ``bool(a)``, except that ``None`` stays ``None``. So a time
  at which a mask is ``None`` counts neither with ``mask=a`` nor with
  ``mask=~a``.
* ``a == b`` is true if they have the same measurements and the same
  default. ``a.equals(b, start, end)`` is true if they have the same *value*
  at every time in ``[start, end)``, whichever measurements that comes from.
  Leaving out ``start`` compares from the beginning of time, so with the
  defaults, and leaving out ``end`` until the end of time.
* ``bool(a)`` is false only if there are no measurements and the default is
  ``None``. ``a.is_empty()`` is whether there are no measurements.

Compact
-------

``compact=True`` never changes the value at any time. ``set_many(data,
compact=True)`` gives the same function as ``set_many(data)`` and leaves
out new measurements that repeat the value just before them.

Events
------

An ``EventSeries`` stays sorted whatever is done to it. ``events_between``
counts events in the closed interval ``[start, end]``, and is 0 if
``start > end``. ``count_active`` is the number of events opened so far
minus the number closed so far, 0 before the first.

Infinity
--------

``traces.inf`` behaves like ``float("inf")`` in arithmetic with numbers,
but it also compares with datetimes, and ``inf // x`` is infinite. Where a
float would give ``nan``, or raise, it raises ``TypeError`` or ``ZeroDivisionError``.
