# Changelog

## [Unreleased]

Results are now checked against a simple reference model with property-based
tests. The rules are written down in `docs/semantics.rst`.

### Changed

These give a different result than 0.7.0 without being a plain bug fix. The
reasons are in `docs/principles.md`.

- `traces.UNKNOWN` is the default default, and the only special value: it means
  the value isn't known. `None` is an ordinary value now, and `TimeSeries()[t]`
  before the first measurement is `UNKNOWN` instead of `None`.
  - `a == b` counts `NaN` as the same as `NaN`, as `equals` and `compact` do.
  - Operators give `UNKNOWN` where a value is `UNKNOWN`, without calling the
    function. `&` and `|` only give `UNKNOWN` if the answer depends on it:
    `False & UNKNOWN` is `False`.
  - Reductions (`mean`, `distribution`, `sample_interval`, `moving_average`,
    `bin`, ...) raise over time at which the value is `UNKNOWN`, with a message
    that names the fix. `unknown="exclude"` leaves that time out, and
    `unknown="propagate"` gives `UNKNOWN`.
  - `Histogram` statistics are `UNKNOWN` if `UNKNOWN` has a count or nothing
    does (they were `None`), and `None` is no longer left out.
  - `traces.operations` (`ignorant_sum`, `strict_sum`, `unknown_if_none`) and
    `traces.decorators` are removed. `TimeSeries.merge(list, operation=sum)` is
    the old `strict_sum` with `UNKNOWN` in place of `None`, and
    `merge(..., unknown="exclude")` the old `ignorant_sum`.
- The default is the value of a series from the beginning of time until the first
  measurement, although it isn't counted as a measurement. So:
  - An operator applies the same function to the defaults as to the values, and
    `(a - b).default` is `a.default - b.default` instead of `None`. This
    includes `*`, `&`, `|`, `^`, `gt` and `operation` (#113, #279). An
    explicit `operation(..., default=x)` works as before.
  - If that raises an error for the defaults, such as `a / b` with a default of 0
    for both, then so does the operator.
  - `a == b` compares the defaults too. Use `a.equals(b, start, end)` to compare
    the values in a part of the time.
- Reductions without `start` and `end` cover all of time, instead of the first to
  the last measurement, and raise if that has no answer (a mean over infinite
  time). Use `ts.mean(**ts.measured_span())` for the old range. A mask that is
  truthy for a finite time is enough. `iterperiods()` and `slice()` cover all of
  time too.
- `bool(ts)` raises `TypeError` (#278), and so do `int(ts)` and `float(ts)`. Use
  `ts.is_empty()`, `ts.all(start, end)` or `ts.any(start, end)`.
- `t in ts` is whether there is a measurement at `t`, like for a `dict`.
- `<`, `<=`, `>` and `>=` work time by time and give a series of booleans.
- A `dict`, a list of pairs, an `EventSeries` or a pandas object as the other
  operand raises `TypeError` instead of being used as a constant.
- `merge` keeps a measurement at every time (`compact=False`), like the
  operators; `compact=True` leaves out repeats. `compact()` also removes a first
  measurement that repeats the default, and NaN counts as repeating NaN.
- `repr(ts)` is `TimeSeries({...})`, with `default=...` after the measurements
  if it isn't `UNKNOWN`.
- `to_bool` and `~` give `False`/`True` for `None`, like `bool`.
- Durations are real elapsed time for datetimes with a `ZoneInfo`: a day on which
  the clocks change counts 23 or 25 hours.
- `bin()` keeps the last bin if the data ends in the middle of it.
- `bin()` returns a plain `dict` from the start of each bin to its result, in
  time order, instead of the internal `SortedDict`.
- `bin()` takes the size of the bins as one argument, like `"day"`, `"15min"`,
  `"6 hours"` or `"3mo"`, instead of `unit` and `n_units`, or a list of the bin
  edges. A count has to divide the next larger unit evenly, like 15 minutes or 6
  hours; others, like 2 days or 5 months, raise. They gave bins that depended
  on where they started.
- `moving_average(pandas=True)` is removed, so that `sample`, `moving_average`
  and `bin` all return plain Python results. Use
  `pd.Series(dict(ts.moving_average(...)))`.
- `distribution`, `bin` and `distribution_by_hour_of_day`/`_day_of_week` always
  give the time at each value: seconds for datetimes and dates, and the units of
  the times for numbers. `normalized=` is removed; use `.normalized()` for the
  fraction of the time. Statistics like `mean`, `median` and `quantile` are the
  same either way, but code that reads the counts, like `h["on"]`, now gets
  seconds instead of a fraction.
- `distribution(interpolate=...)` is removed: a histogram of a straight line
  between measurements had only the right mean. `mean(interpolate="linear")`
  stays, and `moving_average` takes `interpolate` too (#301).
- `iter_merge_transitions` gives only the changes of value by default, like
  `iter_transitions`; `compact=False` gives every measurement, as before.
  `iter_merge(compact=True)` and `count_by_value(compact=True)` leave out
  repeats; both keep every time by default.
- `merge(unknown=...)` without an `operation` raises `TypeError`: `unknown` is
  only for the operation. It used to have no effect.
- `threshold` is removed: `ts.threshold(v)` is `ts > v` or `ts.gt(v)`, and
  `inclusive=True` is `ts >= v` or `ts.ge(v)`. `to_bool(invert=True)` is
  removed: use `~ts`. `n_points(normalized=True)` is removed: it divided by the
  number of measurements in the whole series, whatever the range.
- `bin(transform=...)` is removed: `bin` gives the distribution in each bin,
  and the mean or another statistic comes from it, like
  `{start: h.mean() for start, h in bins.items()}`. For the number of
  measurements in each bin, use `n_points` with each bin's start and end.
- `bin(smaller=...)` and `TimeSeries.rebin`, its undocumented helper, are
  removed. `bin` takes one pass over the data, however many bins there are, so
  adding up smaller bins only saved that one pass. Histograms add up with `+`.
- A time that can't be put in order raises when it's used, with a message
  that says why: `NaN` and `NaT` a `ValueError` (#230), and `None`, complex
  numbers, `pd.NA` and sets a `TypeError`. Times that can't be compared with
  each other, like numbers and text, raise a `TypeError` that names two of
  them and says how to fix it. A `DataFrame` as data raises a
  `TypeError` with an explanation (#123).
- An `EventSeries` stays sorted with `+=`, `*=`, `insert` and item assignment.
- `from_json` turns object keys that are numbers into numbers. A key like
  `"20200101"` used to become a date.
- `del ts[a:]` removes the last measurement too.
- Linear interpolation at the time of a measurement returns the measured value
  itself, so 53 and not 53.0, and also if the next value is `NaN`.
- `sample` and `moving_average` calculate each time from the start, so that
  rounding errors don't add up, and include `end` if it's only missed by
  rounding.
- `Histogram` raises for `alpha` outside of 0 to 0.5, and for the minimum,
  maximum or quantiles of values that can't be ordered.

### Added

- `traces.UNKNOWN`, and `unknown="raise"`/`"exclude"`/`"propagate"` on
  reductions and `merge`.
- `ts.all(start, end)`, `ts.any(start, end)`, `ts.is_known()`,
  `ts.unknown_intervals(start, end)` and `ts.measured_span()`.
- `ts.eq`, `ne`, `lt`, `le`, `gt` and `ge`, the time-by-time comparisons, where
  `eq` and `ne` take a `tolerance`. `ts.equals` takes a `tolerance` too.
- `ts.shift(delta)` moves the measurements; operators never change times.
- `histogram.bin(10)` or `histogram.bin([0, 1, 5, 20])` moves each value to the
  start of its bin, with the same sizes and edges as `ts.bin`, so
  `ts.distribution(start, end).bin(10)` bins by value.
- `mask=` on `all`, `any`, `equals` and `unknown_intervals`, as on `mean`
  (#300).
- `include_start=` and `include_end=` on `iter_transitions`, `rising_edges`,
  `falling_edges`, `remove_points_from_interval`, `EventSeries.events_between`,
  `sample` and `moving_average`, and `include_end=` on `all`, `any` and
  `equals`, like `n_points`. The defaults keep what each did (#299).
- `ts.map(function)` applies a function to the value at each time, the default
  included (#170). `map(function, default=x)` uses `x` as the default instead,
  without calling the function for it, like `operation`, and so does
  `merge(..., operation=f, default=x)` (#304).
- `ts.iter_transitions(start, end)` yields `(time, previous value, value)` for
  each change, and `rising_edges` and `falling_edges` the ones where the value
  goes up or down.
- `ts.replace(old, new)`, for example `ts.replace(None, UNKNOWN)` for data that
  uses `None` for "not known". A `TypeError` caused by `None` in a calculation
  suggests it.
- `compact=` on `sum`, `difference`, `multiply`, `logical_*`, `operation`,
  `to_bool`, `is_not_none` and `iterperiods`.
- `ts.equals(other, start, end)` compares the values of two series, optionally in
  a part of the time.
- `+ - * / // % **` with a series or constant on either side, `-ts`, `+ts` and
  `abs(ts)` (#282, #283, #284).
- `bin()` by months, quarters and years, with a number as the size for number
  times, and with a list of edges for bins of any size.
- Time zones in `datetime_floor`, `bin` and `distribution_by_*`.

### Fixed

- The UNKNOWN error from `distribution_by_hour_of_day` and
  `distribution_by_day_of_week` names their range, not all of time.
- `mean(interpolate="linear")` over a window that starts or ends at a `Fraction`
  near a very large float lost the difference, like 1 from 1e16.
- `bin()` by several hours, minutes or seconds after the clocks skip a time:
  the next bins started at odd hours, like 5am and 7am for 2-hour bins.
- `mean`, `distribution` and `Histogram` took time that grew with the square of
  the number of different values: 1.7 s for a `mean` over 100,000 measured
  floats, now 0.3 s.
- `Histogram.mean` of floats could be rounded to just outside the values, so
  the mean of one value wasn't always that value.
- `mean` and `distribution` counted time at the wrong value for large integer
  times, such as nanoseconds since 1970.
- `datetime_floor` to weeks could return a later date.
- numpy `datetime64` times work everywhere `datetime`s do. A number of seconds
  was added in the `datetime64`'s own unit, so `sample(60)` of nanosecond times
  went 60 nanoseconds at a time, and calculations over time, the calendar
  methods and `to_json` failed for some or all units.
- `Decimal` times work in calculations over time, like `Fraction` times.
- `moving_average` of large float times could round the end of a window.
- An error in `-ts`, `+ts` or `abs(ts)` suggested that `None` was the cause.
- `sample_interval` with `"max"` or `"min"` used the value before the interval.
- `sample` ignored its mask, and a mask by itself had to be equal to `True`.
- `n_points` counted a point twice where two parts of a mask touch.
- `set_many(compact=True)` on a series with data dropped changes.
- `merge` of a generator was empty.
- `Histogram.quantile(0, alpha=0)` wasn't the minimum.
- `Histogram.variance` was wrong for large integers, and quantiles with `alpha=0`
  didn't work for datetimes.
- `from_json` merged measurements less than a microsecond apart, and `to_json`
  didn't work with numpy integers.
- The labels of a plot over less than a few days were all the same date.
- And others. The property tests compare every public function with the
  reference model; `tests/test_regressions.py` has the cases they don't reach.

## [0.6.5] - In Development

### Added

- Added JSON import/export functionality:
  - `TimeSeries.from_json()` method to load from JSON files or strings
  - `TimeSeries.to_json()` method to export to JSON files or strings
  - Support for custom time and value transformations
  - Support for different JSON formats (list or dictionary)
- Added `is_not_none()` method as an improved replacement for the `exists()` method
- Added comprehensive docstrings for all public methods
- Added comprehensive documentation for `EventSeries` class
- Added three new advanced examples:
  - `financial_analysis.py`: Demonstrating financial time series use cases
  - `iot_sensor_analysis.py`: Demonstrating IoT sensor data analysis
  - `event_analysis.py`: Demonstrating EventSeries use cases
- Added deprecation warning to `exists()` method

### Fixed

- Fixed incorrect error handling in `_get_previous()` method
- Fixed string representation (`__str__` and `__repr__`) to consistently include default value
- Improved variable naming in string representation methods for clarity

## [0.6.4] - 2023-03-01

- Updating dependencies
- Fix vulnerability in dependencies
