# Changelog

## [Unreleased]

Results are now checked against a simple reference model with property-based
tests. The rules are written down in `docs/semantics.rst`.

### Changed

These give a different result than 0.7.0 without being a plain bug fix:

- The default is the value of a series from the beginning of time until the first
  measurement, although it isn't counted as a measurement. So:
  - An operator applies the same function to the defaults as to the values, and
    `(a - b).default` is `a.default - b.default` instead of `None`. This
    includes `*`, `&`, `|`, `^`, `threshold` and `operation` (#113, #279). An
    explicit `operation(..., default=x)` works as before.
  - If that raises an error for two defaults that aren't `None`, such as `a / b`
    with a default of 0 for both, then so does the operator.
  - `a == b` compares the defaults too. Use `a.equals(b, start, end)` to compare
    the values in a part of the time.
  - `bool(ts)` is true if the default isn't `None` (#278). Use `ts.is_empty()` to
    check for measurements.
- `None` means "not known". `+`, `-`, `*`, `^` and `threshold` give `None` where a
  value is `None`, and `~ts` and `to_bool` keep `None`. Before, `+` counted `None`
  as 0, which is still possible with
  `TimeSeries.merge([a, b], operation=traces.operations.ignorant_sum)`.
- Durations are real elapsed time for datetimes with a `ZoneInfo`: a day on which
  the clocks change counts 23 or 25 hours.
- `bin()` keeps the last bin if the data ends in the middle of it.
- `NaN` and `NaT` raise a `ValueError` when used as a time (#230), and a
  `DataFrame` as data raises a `TypeError` with an explanation (#123).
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

- `ts.equals(other, start, end)` compares the values of two series, optionally in
  a part of the time.
- `+ - * / // % **` with a series or constant on either side, `-ts`, `+ts` and
  `abs(ts)` (#282, #283, #284).
- `bin()` by months and years, and by several days or weeks.
- Time zones in `datetime_floor`, `bin` and `distribution_by_*`.

### Fixed

- `mean` and `distribution` counted time at the wrong value for large integer
  times, such as nanoseconds since 1970.
- `datetime_floor` to weeks could return a later date.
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
- And others, with a test for each in `tests/test_confirmed_bugs.py` and
  `tests/test_found_bugs.py`.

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
