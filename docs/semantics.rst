.. _semantics:

What the numbers mean
=====================

This page is the written rule for what every calculation in traces
returns. The design principles behind these rules are in
`docs/principles.md
<https://github.com/stringertheory/traces/blob/main/docs/principles.md>`_.
The test suite checks the library against a deliberately simple model of
these rules (``tests/reference_model.py``).

The step function
-----------------

A ``TimeSeries`` is two things at once: a record of measurements, and the
function of time they define. The value at ``t`` is the value of the latest
measurement at or before ``t``. Before the first measurement it is
``default``: think of it as the value at the beginning of time. The default
is not a measurement, so ``len``, ``n_points`` and ``is_empty`` don't count
it.

.. image:: _static/img/step_function.png
   :alt: Two step functions with the same measurements. In the first the
         default is UNKNOWN, drawn hatched before the first measurement;
         in the second it is 1.

The default default is ``traces.UNKNOWN``, which says that the value isn't
known. ``UNKNOWN`` is the only special value: ``None``, ``NaN`` and
everything else are ordinary values (see `UNKNOWN, None and NaN`_).

Two measurements never share a time; the last one written wins.

* **Times** can be anything totally ordered. Calculations that need
  durations also need subtraction: int, float, ``Fraction``, ``Decimal``,
  ``datetime`` (naive or aware), pandas ``Timestamp`` and numpy
  ``datetime64`` all work. A number of seconds added to a ``datetime64``
  is rounded to the nanosecond. A value that can't
  be compared with itself can't be ordered, so using one as a time raises,
  also when looking up a value: ``None``, complex numbers and ``pd.NA``
  raise ``TypeError``, and ``NaN`` and ``NaT`` (for which ``t <= t`` is
  false) raise ``ValueError``. So do sets (``TypeError``), which are only
  partly ordered. As ``start`` or ``end``, ``None`` means no limit. Times
  in one series also have to be comparable with each other: mixing, say,
  numbers and text, or naive and aware datetimes, raises a ``TypeError``
  that names two of them, and leaves the series as it was.
  ``date`` works too, as long as everything added to it
  is a whole number of days (otherwise ``ValueError``).
* **Values** can be anything.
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

The record and the function
---------------------------

Some questions are about the record, and some about the function. To tell
which, add a measurement that repeats the value before it: that changes the
record, but not the function.

.. image:: _static/img/compact.png
   :alt: Two series with the same step function; the first has two extra
         measurements that repeat the value before them.

What Python does on its own describes the record:

* ``len(ts)`` is the number of measurements, ``iter(ts)`` gives the
  ``(time, value)`` pairs, and ``t in ts`` is whether there is a
  measurement at ``t``, like a ``dict``.
* ``a == b`` is true if they have the same measurements and the same
  default, where ``NaN`` is the same as ``NaN`` and ``UNKNOWN`` as
  ``UNKNOWN``. A ``TimeSeries`` can be changed, so it can't be hashed.
* ``repr(ts)`` shows the measurements, and the default if it isn't
  ``UNKNOWN``: ``TimeSeries({0: 1, 5: 2}, default=0)``.
* ``bool(ts)``, ``int(ts)`` and ``float(ts)`` raise ``TypeError``, because
  there's no single obvious answer. Use ``ts.is_empty()`` for whether there
  are measurements, and ``ts.all(start, end)`` or ``ts.any(start, end)`` for
  whether the value is truthy.

Questions about the function are methods:

* ``a.equals(b, start, end, tolerance)`` is whether the *value* is the same
  at every time in ``[start, end)``, whichever measurements it comes from.
  Leaving out ``start`` compares from the beginning of time, so with the
  defaults, and leaving out ``end`` until the end of time. ``UNKNOWN`` is
  the same as ``UNKNOWN``, ``NaN`` is the same as ``NaN``, and with
  ``tolerance`` numbers at most that far apart are the same.
* ``compact()`` removes the measurements that repeat the value before them
  (for the first one: the default). It never changes the value at any time.
  ``set``, ``set_many`` and ``set_interval`` with ``compact=True`` leave out
  new measurements that would repeat the value before them.

Time by time
------------

An operator applies a function to the values at each time, also to the
defaults: ``(a + b)[t]`` is ``a[t] + b[t]`` at *every* ``t``, also before the
first measurement. The result has a measurement at each time that either
operand has one.

.. image:: _static/img/time_by_time.png
   :alt: Series a and b, a + b and a > b. The results have a measurement
         wherever a or b has one, and are UNKNOWN wherever a or b is.

* This holds for ``+ - * / // % **``, ``& | ^``, unary ``- + abs ~``, the
  comparisons ``< <= > >=``, and the methods ``sum``, ``difference``,
  ``multiply``, ``logical_and``, ``logical_or``, ``logical_xor``,
  ``to_bool``, ``lt``, ``le``, ``gt``, ``ge``, ``eq``, ``ne``,
  ``map`` and ``operation``.
* ``==`` and ``!=`` are the exception: they compare the record (see above).
  The time-by-time versions are ``a.eq(b)`` and ``a.ne(b)``, which also take
  a ``tolerance``.
* A **constant** on either side is a series that only has a default:
  ``ts + 1`` has the same value at all times as ``ts + TimeSeries(default=1)``,
  and the same measurements as ``ts``. Anything that isn't a ``TimeSeries``
  is a constant, except things that have times of their own: a ``dict``, a
  list or tuple of pairs, an ``EventSeries`` or a pandas ``Series`` or
  ``DataFrame`` raise ``TypeError``. Make a ``TimeSeries`` of them first.
* Operators never change times: ``ts + timedelta(hours=1)`` adds an hour to
  the *values*. ``ts.shift(timedelta(hours=1))`` moves the measurements.
* What raises an error in Python for the values at some time, raises the
  same error here, also if it's for the defaults: ``a / b`` raises
  ``ZeroDivisionError`` if both defaults are 0. ``operation(...,
  default=x)`` sets the default to ``x`` instead of calculating it.
* Where a value is ``UNKNOWN``, the result is ``UNKNOWN`` and the function
  isn't called. The exception is ``&`` and ``|``, which are ``UNKNOWN`` only
  if the answer depends on it: ``False & UNKNOWN`` is ``False`` and ``True |
  UNKNOWN`` is ``True``. Otherwise ``a & b`` and ``a | b`` return one of the
  operands, like ``and`` and ``or``.
* ``a ^ b`` is ``bool(a) ^ bool(b)``, ``~a`` is ``not a``, and ``to_bool``
  is ``bool(a)``, so ``None`` is ``False``.
* ``compact=True`` on any of the methods leaves out measurements of the
  result that repeat the value before them. The default is ``False``, which
  keeps every time.

``merge(list, operation)`` has at each time the list of the values of the
inputs, or ``operation`` of that list, also for the default, and a
measurement at each time that any input has one. Where a value is
``UNKNOWN``, ``unknown="propagate"`` (the default) gives ``UNKNOWN`` without
calling ``operation``, ``unknown="exclude"`` calls it with the values that
are known (``UNKNOWN`` if none is), and ``unknown="raise"`` raises.
``unknown`` is only for the operation: without one, each list has
``UNKNOWN`` where an input's value is unknown, and ``unknown=`` raises
``TypeError``. ``default=`` (also only with an operation) is the default
of the result, and then ``operation`` isn't called for the defaults; the
same holds for ``map(function, default=...)`` and ``operation``.

``iter_merge`` yields ``(time, list)`` at each time any input has a
measurement, and ``iter_merge_transitions`` yields ``(time, index,
previous, value)`` for each change of an input's value, or for each
measurement with ``compact=False``; for one series that's
``iter_transitions`` with the index. ``iter_merge(compact=True)`` and
``count_by_value(compact=True)`` leave out the times at which the result
only repeats itself, starting from the defaults.

Reductions
----------

A reduction answers a question about a stretch of time: ``mean``,
``distribution``, ``all``, ``any``, ``n_points``, ``sample``,
``moving_average``, ``sample_interval``, ``bin`` and
``distribution_by_hour_of_day`` / ``distribution_by_day_of_week``.

.. image:: _static/img/reduction.png
   :alt: A series over the range 0 to 10, with UNKNOWN time from 0 to 1
         and 6 to 7, and its mean if the unknown time is left out.

* A calculation over time covers ``[start, end)``. Leaving out ``start``
  means from the beginning of time, and leaving out ``end`` until the end
  of time. ``start >= end`` raises ``ValueError`` (``bin`` returns an empty
  result if it's given ``start == end``).
* If there's no answer for that time, the reduction raises ``ValueError``
  with a message that says what to do: a mean over infinite time has no
  answer, but whether the value is ever truthy does. For the time from the
  first to the last measurement, use ``ts.mean(**ts.measured_span())``.
  ``measured_span()`` raises if there are no measurements.
* A **mask** is another ``TimeSeries``; time counts where the mask is
  *truthy*. A mask that is truthy for a finite time makes the range finite.
  How the mask is split into measurements never matters, only its value at
  each time. Time at which the mask is ``UNKNOWN`` is unknown time.
* **Unknown time.** By default, a reduction over time at which the value is
  ``UNKNOWN`` raises ``ValueError``. With ``unknown="exclude"`` that time is
  left out, and with ``unknown="propagate"`` the answer is ``UNKNOWN`` if it
  depends on that time. ``ts.unknown_intervals(start, end)`` lists where the
  value is ``UNKNOWN``, and ``ts.is_known()`` is a series of whether it is
  known.

The reductions:

* ``distribution`` gives the time spent at each value (seconds for
  datetimes and dates, and the units of the times for numbers), and so do
  ``bin`` and ``distribution_by_*``; ``.normalized()`` gives the fraction
  of the time. With
  ``unknown="propagate"``, time at ``UNKNOWN`` is counted under the key
  ``UNKNOWN``.
* ``mean`` is the time-weighted average of ``distribution``. If no time
  counts, it is ``UNKNOWN``.
* ``all`` and ``any`` are whether the value is truthy at all times or at
  some time. They have an answer over infinite time. With
  ``unknown="propagate"``, ``UNKNOWN`` only matters if the answer depends
  on it, as for ``&`` and ``|``. With a ``mask`` that counts no time,
  ``all`` is ``True`` and ``any`` is ``False``, like ``all([])`` and
  ``any([])``.
* ``equals`` and ``unknown_intervals`` take a ``mask`` too, and only look
  at the time at which it's truthy. A mask that is ``UNKNOWN`` anywhere in
  the range raises ``ValueError``, as for ``n_points``.
* With ``interpolate="linear"`` the value is on the straight line between
  the measurements before and after. At the time of a measurement it is
  that measurement, and after the last one it stays the same. Next to an
  ``UNKNOWN`` it is ``UNKNOWN``. Interpolation is never a property of the
  series: operators, ``compact`` and lookups with ``ts[t]`` use the
  previous value.
* ``sample(period, start, end)`` looks the series up at ``start + k *
  period`` for ``k = 0, 1, ...`` up to **and including** ``end``. A float
  that misses ``end`` only by rounding, like ``3 * 0.1`` for 0.3, counts as
  ``end``. For datetimes a period can be a number of seconds, and ``k *
  period`` is rounded to microseconds. With a mask, sampling starts again
  at the start of each maximal truthy stretch and includes both of its
  ends.
* ``moving_average(period, window)`` is the ``mean`` of the window ``[t -
  w/2, t + w/2)`` (``"center"``), ``[t, t + w)`` (``"left"``) or ``[t - w,
  t)`` (``"right"``) at the same times ``t`` as ``sample``. ``unknown``
  applies to each window.
* ``sample_interval`` gives, for every pair of neighbouring index times,
  the time-weighted mean, the largest or the smallest value the series
  *takes* in ``[t_i, t_i+1)``. ``unknown`` applies to each interval; an
  interval with nothing known is ``UNKNOWN``. Only whole periods are
  returned. Dates count as midnight with an index.
* ``n_points`` counts measurements in the masked time. Each maximal
  stretch of truthy mask is one interval, closed on the left if
  ``include_start`` and on the right if ``include_end``.
* ``bin(size, start, end)`` divides time in bins, and returns a ``dict``
  from the start of each bin to its distribution (with
  ``normalized=False``), in time order, from the bin
  that ``start`` is in to the one that ``end`` is in. For dates and
  datetimes, ``size`` is a unit of the calendar with a count, like
  ``"6 hours"`` or ``"3mo"``, and the bins start at
  ``datetime_floor(start, unit, count)``. The count has to divide the next
  larger unit evenly (15 minutes, 6 hours, 3 months; days and weeks only
  one at a time; any number of years), so that the bins are the same
  whatever ``start`` is. A bare ``"m"`` raises, because it could be minutes
  or months. For number times, ``size`` is a number and the bins are at
  its whole multiples. ``bin(edges)`` with a list of increasing times gives
  the bins from each edge to the next, and then ``start`` and ``end``
  raise ``TypeError``. Two edges that start bins and are the same by the
  clock, in the hour that is repeated, raise ``ValueError``, because they
  would be the same key. Without
  ``start`` or ``end``, the mask gives them: the bins go from where it
  first counts to where it last does. Time outside ``[start, end)`` is not
  counted. The last bin is kept even if ``end`` cuts it short. Days, weeks,
  months and years start at midnight in the time zone, or at the first time
  after it if the clocks skipped midnight. Clock times that were skipped
  have no bin. With a ``ZoneInfo``, the hour that is repeated is counted in
  the bin that has the last clock time before the clocks go back.
* ``distribution_by_hour_of_day`` raises ``ValueError`` for dates.
* ``datetime_floor`` returns the latest unit boundary that is not after
  its argument and keeps its time zone. A ``n_units`` below 1 raises
  ``ValueError``. Weeks start on Monday and are numbered by ISO week;
  ``n_units`` counts from the first week of the ISO year, month of the
  year, day of the month, hour of the day, and so on.

Repeated calculations
---------------------

A method that repeats another calculation gives what one call of it gives,
with the same options:

* ``sample`` is ``get`` at each time, with the same ``interpolate``. It
  has no ``unknown``, because ``get`` has none, and its ``mask`` chooses
  the times instead of the time that counts.
* ``moving_average`` is ``mean`` over each window, with the same
  ``interpolate`` and ``unknown``. It has no ``mask`` yet.
* ``bin`` is ``distribution`` over the part of each bin from ``start`` to
  ``end``, with the same ``mask`` and ``unknown``.
* ``distribution_by_hour_of_day`` and ``distribution_by_day_of_week`` are
  ``distribution`` with the mask of each hour or day, with the same
  ``unknown``, and the groups add up to the distribution of all of the
  time. They have no ``mask`` of their own yet.
* ``rising_edges`` and ``falling_edges`` are the transitions of
  ``iter_transitions`` that go up or down, with the same ends. They have
  no ``compact``: a measurement that repeats the value is never an edge.
* Over a finite time, ``all`` and ``any`` are whether every value or some
  value in the ``distribution`` is truthy, with the same ``mask`` and
  ``unknown``.

Periods and slices
------------------

* ``iterperiods(start, end, value, compact)`` yields ``(t0, t1, value)``
  for each stretch between consecutive measurements, cut at ``start`` and
  ``end``, which default to the beginning and the end of time. ``value``
  keeps the periods equal to a constant, or for which ``value(t0, t1, v)``
  is truthy. ``compact=True`` joins neighbouring periods with the same
  value.
* ``iter_transitions(start, end, compact)`` yields ``(t, previous, value)``
  for each measurement in ``[start, end)``, where ``previous`` is the value
  before it (the default, for the first). It leaves out measurements that
  repeat the value before them, unless ``compact=False``.
  ``include_start=False`` leaves out a measurement at exactly ``start``,
  and ``include_end=True`` adds one at exactly ``end``; ``previous`` is
  still the value just before it. With ``compact=False`` and the same
  options, there are as many as ``n_points`` counts.
* ``rising_edges(start, end)`` and ``falling_edges(start, end)`` are the
  transitions in which ``previous < value`` (or ``>``). A transition to or
  from ``UNKNOWN`` isn't known to go either way, so it isn't an edge, and
  values that can't be compared raise.
* ``slice(start, end)`` has the same value as the original everywhere in
  ``[start, end]``, with measurements at exactly ``start``, ``end`` and the
  measurements between them. A ``start`` or ``end`` that is left out isn't
  cut.
* ``del ts[a:b]`` and ``remove_points_from_interval(a, b)`` remove the
  measurements in ``[a, b)``; ``None`` means unbounded.
  ``remove_points_from_interval`` takes ``include_start`` and
  ``include_end`` for the ends.
* ``all``, ``any`` and ``equals`` take ``include_end=True`` to also count
  the value at the instant ``end``, and at the end of each stretch of a
  mask, as ``n_points`` does; an ``end`` that is the end of time adds
  nothing. They have no ``include_start``: the value at ``start`` is the
  value right after it, so it never changes the answer.
* ``sample`` and ``moving_average`` take ``include_start`` and
  ``include_end`` (both ``True`` by default) to leave out the result at
  exactly ``start`` or ``end`` without moving the others, so that a call
  from ``end`` doesn't repeat it.

Histogram
---------

* If ``UNKNOWN`` has a count, or there are no counts at all, every
  statistic (``mean``, ``variance``, ``min``, ``max``, quantiles) is
  ``UNKNOWN``. Keys with a zero count are not observed: they never affect a
  statistic.
* All ``NaN`` keys are the same key. If one was observed, every statistic
  is ``NaN`` (unless ``UNKNOWN`` was observed too).
* ``bin(bins)`` moves each value to the start of its bin and adds up the
  counts in each bin, with the same ``bins`` as ``TimeSeries.bin``: a
  number gives bins at its whole multiples, counted from 0, so ``k *
  width <= value < (k + 1) * width``; a calendar unit like ``"3mo"`` bins
  dates and datetimes; a list of edges gives the bins from each edge to
  the next, and a value outside of them raises ``ValueError``. ``NaN`` and
  ``UNKNOWN`` stay as they are, and other values that can't be put in a
  bin raise ``TypeError``.
* Order statistics of values that can't be ordered raise
  ``UnorderableElements``, a ``TypeError``. ``None`` is an ordinary value,
  so it can't be averaged with numbers.
* ``quantile(q)`` never decreases as ``q`` grows. With ``alpha=0`` it is
  the inverse of the empirical distribution function: the smallest
  observed value whose cumulative share is above ``q``, averaged with the
  one below when ``q`` falls exactly between two values; ``q=0`` is the
  minimum and ``q=1`` the maximum. If the counts are floats, "exactly"
  allows for rounding. ``alpha`` must be from 0 to 0.5. For ``alpha > 0``,
  a value whose count covers cumulative count ``a`` to ``b`` is returned
  from ``a + alpha * s`` to ``b - alpha * s`` with straight lines between
  neighbours, where ``s`` is ``smallest_count`` (never more than the
  smallest observed count, which is also the default). Between an infinite
  value and another one it is the infinite value (the lower one if both
  are).

UNKNOWN, None and NaN
---------------------

traces doesn't decide what values mean. The one thing it knows for itself
is when it has no value, and ``traces.UNKNOWN`` says so.

* ``UNKNOWN`` means the value isn't known. It comes only from a default
  (``UNKNOWN`` unless one is given), from a measurement set to
  ``UNKNOWN``, or from an answer that depends on one. Never from ``None``
  or ``NaN``.
* ``None`` is an ordinary value, often "known to be nothing", and does
  what it does in Python: ``None + 1`` and ``None < 1`` raise ``TypeError``,
  and ``bool(None)`` is ``False``. When a calculation raises a
  ``TypeError`` because of ``None``, the message suggests
  ``ts.replace(None, traces.UNKNOWN)``.
* ``NaN`` is an ordinary number: ``NaN + 1`` is ``NaN``, so is a mean that
  includes it, and ``NaN < 1`` is ``False``. Where traces asks whether two
  values are the same (``==``, ``equals``, ``eq``, ``compact``,
  ``replace``), ``NaN`` is the same as ``NaN``.
* ``ts.replace(old, new)`` has ``new`` wherever the value is ``old``, the
  default included, at the same times. Use it where data says "not known"
  its own way: ``ts.replace(None, UNKNOWN)``, ``ts.replace(-999, UNKNOWN)``;
  or the other way, ``ts.replace(UNKNOWN, 0)``.
* ``traces.UNKNOWN`` is a single object: copies and pickles of it are the
  same object, and it is only equal to itself. ``bool(UNKNOWN)``,
  arithmetic and ordering raise ``TypeError``, so that it can't silently
  count as false or spread through code that doesn't expect it. It's
  traces' operations that carry it through. ``to_json`` raises for it
  unless ``value_transform`` turns it into something JSON can hold.

Events
------

An ``EventSeries`` stays sorted whatever is done to it. ``events_between``
counts events in the closed interval ``[start, end]``, all of the events
at the same time, and is 0 if ``start > end``; ``include_start=False`` and
``include_end=False`` leave out the ends. ``count_active`` is the number of events opened so far
minus the number closed so far, 0 before the first.

Infinity
--------

``traces.inf`` behaves like ``float("inf")`` in arithmetic with numbers,
but it also compares with datetimes, and ``inf // x`` is infinite. Where a
float would give ``nan``, or raise, it raises ``TypeError`` or
``ZeroDivisionError``.
