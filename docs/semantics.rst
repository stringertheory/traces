.. _semantics:

What the numbers mean
=====================

This page is the written rule for what every calculation in traces
returns. The test suite checks the library against a deliberately simple
model of these rules (``tests/reference_model.py``).

The step function
-----------------

A ``TimeSeries`` is a function of time: the value at ``t`` is the value of
the latest measurement at or before ``t``, or ``default`` if there is none.
Two measurements never share a time; the last one written wins.

* **Times** can be anything totally ordered. Calculations that need
  durations also need subtraction: int, float, ``Fraction``, ``datetime``
  (naive or aware) and pandas ``Timestamp`` all work. ``NaN`` and ``NaT``
  are not ordered, so using one as a time raises ``ValueError``, also when
  looking up a value. ``date`` works too, as long as everything added to it
  is a whole number of days (otherwise ``ValueError``).
* **Values** can be anything. ``None`` means "not known".
* Arithmetic on datetimes is that of their type. Two datetimes that share
  a ``ZoneInfo`` are subtracted by wall clock, so a day on which the clocks
  change still counts 24 hours. pandas Timestamps and datetimes with a
  ``pytz`` time zone count real time. ``sample_interval`` converts to
  pandas, so it always counts real time.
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
* ``sample_interval`` gives, for every pair of neighbouring index times,
  the time-weighted mean, the largest or the smallest value the series
  *takes* in ``[t_i, t_i+1)``. ``None`` is left out as in ``mean``; an
  interval with nothing else is ``NaN``. Only whole periods are returned.
* ``bin(unit, n_units)`` divides ``[floor(start), end)`` in bins of equal
  length starting at ``datetime_floor(start, unit, n_units)``. Time outside
  ``[start, end)`` is not counted. The last bin is kept even if ``end``
  cuts it short. Days, weeks, months and years start at midnight in the
  time zone. Bins with ``smaller=`` are the same bins, added up from a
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
  than the smallest observed count, which is also the default).

Merging and operators
---------------------

* ``merge(list, operation)`` has at each time the list of the values of
  the inputs, or ``operation`` of that list. That includes the default,
  which is ``None`` if the operation can't be applied to the defaults.
* An operator applies the same function to the defaults as to the
  values: ``(a - b)[t]`` is ``a[t] - b[t]`` at *every* ``t``, also before
  the first measurement. This holds for ``+ - * / // % **``, ``& | ^``,
  ``threshold`` and ``operation``, and for a constant on either side.
  ``operation(..., default=x)`` sets the default to ``x`` instead. If the
  function can't be applied to the defaults, the default is ``None``.
* Arithmetic and ``threshold`` give ``None`` where an operand is ``None``.
  The exception is ``+``, which leaves ``None`` out: ``None + 3`` is ``3``
  and ``None + None`` is ``0``.
* ``a & b`` and ``a | b`` return one of the operands, like ``and`` and
  ``or``. ``a ^ b`` is ``bool(a) ^ bool(b)``. ``~a`` is ``not a``, except
  that a default of ``None`` stays ``None``.
* ``a == b`` compares the measurements and not the defaults;
  ``bool(a)`` is whether there are any measurements.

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
but it also compares with datetimes, and ``inf // x`` is infinite. Where a float would give ``nan``,
or raise, it raises ``TypeError`` or ``ZeroDivisionError``.
