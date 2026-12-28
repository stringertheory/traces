"""Check that reading a file gives back what was written to it."""

import csv
import datetime
import json
import os
import tempfile
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from traces import UNKNOWN, TimeSeries

from .reference_model import Model
from .strategies_external import (
    NAN,
    axes,
    make_pair,
    points,
    same,
    same_items,
)

# exact in JSON: other times need a time_transform
JSON_AXES = [
    "int",
    "nanoseconds",
    "float",
    "decimal float",
    "large float",
    "naive datetime",
    "utc datetime",
    "fixed offset",
    "mixed offset",
    "Timestamp",
    "utc Timestamp",
]
JSON_VALUES = st.recursive(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(),
        st.floats(),
        st.text(max_size=5),
        st.sampled_from(["2020-01-01", "12", "null"]),
    ),
    lambda inner: st.one_of(
        st.lists(inner, max_size=2),
        st.dictionaries(st.text(max_size=3), inner, max_size=2),
    ),
    max_leaves=3,
)
TEXT = st.text(
    st.characters(min_codepoint=32, max_codepoint=126)
    | st.sampled_from([",", ";", '"', "\n", "'"]),
    max_size=6,
)


def with_file(function):
    """Call function with a filename that doesn't exist yet."""
    with tempfile.TemporaryDirectory() as directory:
        return function(os.path.join(directory, "data.txt"))


def written_and_read(ts, to_file, **options):
    """Export a TimeSeries and import it again."""
    if not to_file:
        text = ts.to_json(**options)
        return TimeSeries.from_json(json_string=text, default=ts.default)

    def round_trip(filename):
        assert ts.to_json(filename, **options) is None
        return TimeSeries.from_json(filename, default=ts.default)

    return with_file(round_trip)


def no_nan(value):
    return "NaN" not in json.dumps(value)


@given(st.data(), st.booleans(), st.booleans())
def test_json_round_trip(data, dict_format, to_file):
    """Exporting to JSON and importing it again gives the same times and
    values, in both formats, as text and as file.
    """
    axis = data.draw(axes(JSON_AXES))
    values = JSON_VALUES.filter(no_nan) | st.just(NAN)
    ts, model = make_pair(data.draw(points(axis, values)), default=5)
    result = written_and_read(ts, to_file, dict_format=dict_format)
    assert type(result) is TimeSeries
    assert result.default == 5
    assert same_items(result.items(), model.points)
    assert same_items(ts.items(), model.points)


@given(st.data(), st.booleans())
def test_json_round_trip_of_nanoseconds(data, dict_format):
    """The same for Timestamps with nanoseconds: nothing gets lost."""
    axis = data.draw(axes(["nanosecond Timestamp"]))
    some_points = data.draw(points(axis, st.integers(0, 9)))
    ts, model = make_pair(some_points)
    result = written_and_read(ts, False, dict_format=dict_format)
    assert [v for _, v in result.items()] == [v for _, v in model.points]
    assert [pd.Timestamp(t) for t, _ in result.items()] == model.times()


@given(
    st.lists(st.tuples(st.integers(-9, 9), st.integers(-9, 9)), min_size=1),
    st.booleans(),
)
def test_json_round_trip_of_numpy_integers(rows, dict_format):
    """The same for times and values from a numpy array."""
    some_points = [(np.int64(t), np.int64(v)) for t, v in rows]
    ts, model = make_pair(some_points)
    result = written_and_read(ts, False, dict_format=dict_format)
    assert result.items() == model.points


@given(st.data())
def test_json_is_what_the_format_says(data):
    """The list format has an object with time and value for each
    measurement, and the dict format one entry. Datetimes are ISO text.
    """
    axis = data.draw(axes(JSON_AXES))
    ts, model = make_pair(data.draw(points(axis, JSON_VALUES.filter(no_nan))))

    def text(time):
        return time.isoformat() if hasattr(time, "isoformat") else time

    assert json.loads(ts.to_json()) == [
        {"time": text(t), "value": v} for t, v in model.points
    ]
    assert json.loads(ts.to_json(dict_format=True)) == {
        str(text(t)): v for t, v in model.points
    }


@given(st.data(), st.booleans(), st.booleans())
def test_json_with_transforms(data, dict_format, to_file):
    """With a transform in both directions any time and value can be
    exported.
    """
    axis = data.draw(axes(["Fraction", "int"]))
    values = st.fractions(-5, 5, max_denominator=5)
    ts, model = make_pair(data.draw(points(axis, values)))
    export = {
        "time_transform": str,
        "value_transform": lambda v: [v.numerator, v.denominator],
        "dict_format": dict_format,
    }
    load = {
        "time_transform": Fraction,
        "value_transform": lambda pair: Fraction(*pair),
    }

    def round_trip(filename):
        ts.to_json(filename, **export)
        return TimeSeries.from_json(filename, **load)

    if to_file:
        result = with_file(round_trip)
    else:
        text = ts.to_json(**export)
        result = TimeSeries.from_json(json_string=text, **load)
    assert result.items() == model.points


@given(
    st.lists(st.tuples(st.integers(-5, 5), JSON_VALUES.filter(no_nan))),
    st.lists(st.text(max_size=4), min_size=3, max_size=3, unique=True),
    st.integers() | st.none(),
)
def test_json_with_other_keys(rows, keys, default):
    """Reads the keys you ask for in records in any order. The last one
    wins if a time is repeated, and other keys are ignored.
    """
    time_key, value_key, other = keys
    records = [{other: 9, value_key: v, time_key: t} for t, v in rows]
    result = TimeSeries.from_json(
        json_string=json.dumps(records),
        time_key=time_key,
        value_key=value_key,
        default=default,
    )
    assert result.items() == Model(rows).points
    assert result.default == default


@given(
    st.lists(
        st.datetimes(
            min_value=datetime.datetime(1, 1, 2),
            max_value=datetime.datetime(9999, 12, 30),
        ).map(lambda t: t.replace(microsecond=t.microsecond // 1000 * 1000)),
        max_size=4,
    )
)
def test_json_with_utc_times_of_javascript(moments):
    """Reads times that end with Z, which means UTC."""
    records = [
        {"time": t.isoformat(timespec="milliseconds") + "Z", "value": 1}
        for t in moments
    ]
    result = TimeSeries.from_json(json_string=json.dumps(records))
    assert [t for t, _ in result.items()] == [
        t.replace(tzinfo=datetime.timezone.utc) for t in sorted(set(moments))
    ]


@given(st.none() | st.booleans() | st.integers() | st.text(max_size=3))
def test_json_of_something_else(data):
    """JSON that isn't a list or an object is refused."""
    with pytest.raises(TypeError):
        TimeSeries.from_json(json_string=json.dumps(data))
    with pytest.raises(ValueError):
        TimeSeries.from_json()


# -- CSV --------------------------------------------------------------------


@st.composite
def csv_files(draw, times):
    """The rows of a file, its (time, value) pairs and the options that
    from_csv needs to read it.
    """
    n_columns = draw(st.integers(2, 4))
    columns = st.integers(0, n_columns - 1)
    time_column, value_column = draw(
        st.lists(columns, min_size=2, max_size=2, unique=True)
    )
    some_points = draw(st.lists(st.tuples(times, TEXT), max_size=8))
    has_header = draw(st.booleans())
    rows = [["header"] * n_columns] if has_header else []
    for time, value in some_points:
        row = [draw(TEXT) for _ in range(n_columns)]
        row[time_column], row[value_column] = str(time), value
        rows.append(row)
    if draw(st.booleans()):
        time_column -= n_columns  # count from the right
    options = {
        "time_column": time_column,
        "value_column": value_column,
        "skip_header": has_header,
        "delimiter": draw(st.sampled_from([",", ";", "\t"])),
    }
    if options == {
        "time_column": 0,
        "value_column": 1,
        "skip_header": True,
        "delimiter": ",",
    }:
        options = {}
    return rows, some_points, options


def read_csv(rows, options, end=""):
    def write_and_read(filename):
        with open(filename, "w", newline="") as file:
            writer = csv.writer(file, delimiter=options.get("delimiter", ","))
            writer.writerows(rows)
            file.write(end)
        return TimeSeries.from_csv(filename, **options)

    return with_file(write_and_read)


@given(csv_files(st.datetimes().map(lambda t: t.replace(microsecond=0))))
def test_csv(file):
    """Reads the datetimes and texts of the two columns, whatever is in
    the others. The last row wins if a time is repeated.
    """
    rows, some_points, options = file
    result = read_csv(rows, options)
    assert result.items() == Model(some_points).points
    assert result.default is UNKNOWN


@given(csv_files(st.fractions(-5, 5, max_denominator=6)), st.none() | TEXT)
def test_csv_with_transforms(file, default):
    """Converts the text of times and values with your functions."""
    rows, some_points, options = file
    options = {
        **options,
        "time_transform": Fraction,
        "value_transform": len,
        "default": default,
    }
    expected = Model([(t, len(value)) for t, value in some_points])
    result = read_csv(rows, options)
    assert result.items() == expected.points
    assert same(result.default, default)


@given(csv_files(st.integers(-5, 5)), st.sampled_from(["\n", "\r\n\r\n"]))
def test_csv_with_empty_lines(file, end):
    """Empty lines, e.g. at the end of the file, are not measurements."""
    rows, some_points, options = file
    result = read_csv(rows, {**options, "time_transform": int}, end)
    assert result.items() == Model(some_points).points
