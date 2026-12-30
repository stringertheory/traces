# AGENTS.md

Guidance for coding agents working in this repository.

See next_directions.md, if present, for strategic planning and issue prioritization.

## Project Overview

**traces** is a Python library for unevenly-spaced time series analysis. It provides tools for working with time series data collected at irregular intervals, which is common in sensor data, IoT monitoring, and financial applications.

## Commands

```bash
# Install environment and pre-commit hooks
make install

# Run linting and code quality checks (ruff runs through pre-commit here)
make check

# Run tests with coverage
make test

# Run tests without external dependencies
make test-only-main

# Run a single test file
poetry run pytest tests/test_traces.py

# Run a specific test
poetry run pytest tests/test_traces.py::test_function_name

# Search longer for property-test failures
HYPOTHESIS_EXAMPLES=1000 poetry run pytest tests/test_model_time_external.py

# Build and serve documentation locally
make docs

# Multi-Python version testing (3.10-3.14)
tox
```

Run ruff only through `make check`: the pre-commit version is the one that counts, and a different version can rewrite or remove `noqa` comments.

## Architecture

traces has **zero runtime dependencies**. All core data structures are built on Python builtins (`dict`, `list`, `bisect`). `sortedcontainers` is a dev-only dependency used for benchmarking. `poetry.lock` is not committed since there are no runtime dependencies; dev deps resolve fresh on install.

### Core Classes (in `traces/`)

- **TimeSeries** (`timeseries.py`): The main class. Stores (time, value) pairs in a `traces.sorted_dict.SortedDict` (a lightweight `dict` + sorted `list` + `bisect` implementation). Supports dictionary-like access with interpolation between measurement points. Key methods: `get()`, `set_many()`, `distribution()`, `merge()`, `moving_average()`, `from_csv()`/`to_csv()`, `from_json()`/`to_json()`. Use `set_many()` for bulk insertion (avoids per-element `bisect.insort` cost).

- **Histogram** (`histogram.py`): Counts of values, used by `TimeSeries.distribution()` for time-weighted distributions. Keeps the counts in a plain `dict` and sorts the values only when they are read in order (`items()`, `keys()`, `min`, `max`, quantiles); values that can't be sorted, like NaN or sets, keep the order they were added in. Provides `mean()`, `median()`, `quantiles()`.

- **EventSeries** (`eventseries.py`): Handles discrete events at specific times (no associated values). Subclasses `list`, keeping items sorted via `sorted()` on init and `bisect.insort` on append. Used for counting events, tracking active cases, and analyzing inter-event times.

- **SortedDict** (`sorted_dict.py`): Internal sorted dictionary used by TimeSeries, with a `dict` for O(1) lookups and a sorted `list` of keys for ordered iteration and binary search. Key methods: `irange()`, `islice()`, `delete_range()`, `peekitem()`. See `docs/sorted_dict.rst` for performance characteristics.

- **UNKNOWN** (`unknown.py`): The one special value, meaning the value isn't known. `None` and `NaN` are ordinary values.

### Supporting Modules

- `utils.py`: Date/time utilities (`datetime_range()`, `datetime_floor()`, `duration_to_number()`), and the checks and error messages for times that can't be put in order
- `infinity.py`: Custom infinity objects for unbounded time ranges
- `plot.py`: Matplotlib visualization helpers

### Design Philosophy

From CONTRIBUTING.md:

- "Simplicity is better than functionality." - Pieter Hintjens
- "The API matters most, everything else is secondary." - Kenneth Reitz

The core value of traces is the **step-function mental model**: a TimeSeries holds the last-known value at any point in time, like a history of attributes on objects. The interface is designed to feel like a Python dict where any time can be a key.

The rules for the API are in `docs/principles.md`. Decide new methods and changes by its checklist, and update its "Changes from 0.7" list when behaviour changes. `docs/semantics.rst` states the exact behaviour of each operation.

## Testing

Tests are in `tests/`. Files ending in `_external.py` require dev dependencies (numpy, pandas, scipy, matplotlib). The CI runs `test-only-main` first to verify core functionality works without these optional dependencies.

- `test_model_*_external.py`: Hypothesis property tests that compare traces with the simple reference model in `tests/reference_model.py`; strategies are in `tests/strategies_external.py`
- `test_consistency_external.py`: A method that repeats another calculation (`sample`, `moving_average`, `bin`, the edges) gives what one call of it gives
- `test_principles.py`: Tests of each principle in `docs/principles.md`, named after it
- `test_public_api_external.py`: Every public function and method must be listed in its `COVERED` dict, with the property test that covers it
- `test_regressions.py`, `test_regressions_external.py`: Bugs that were fixed
- `test_traces.py`, `test_methods.py`, `test_operations.py`: Core TimeSeries tests (including `set_many`)
- `test_histogram.py`, `test_eventseries.py`, `test_sorted_dict.py`: Tests for the other classes

The doc tests write a stray `my_timeseries.png` in the working directory; delete it after a run.

Benchmarks are in `experiments/bench_sorted_dict.py` (requires `sortedcontainers`).

## Releasing

Publishing to PyPI is automated via GitHub Actions (`.github/workflows/on-release-main.yml`). To release:

1. Bump version in `pyproject.toml`, `traces/__init__.py`, and `docs/conf.py` (all three are listed in `[tool.bumpversion]`)
2. Commit, tag (e.g. `git tag v0.7.0`), and push with `--tags`
3. Create a GitHub release from the tag — this triggers the workflow to build and publish to PyPI, then deploy docs via `mkdocs gh-deploy`. A pre-release (e.g. `v1.0.0a1`) publishes to PyPI but leaves the live docs alone.

Docs are also built on Read the Docs (configured in `.readthedocs.yaml`) using Sphinx.

## Code Style

- Ruff for linting and formatting (line length: 80)
- Pre-commit hooks run automatically on commit
- Python 3.10+ compatibility required
