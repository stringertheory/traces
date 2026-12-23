"""Mistakes in the arguments raise an error instead of giving a number."""

import sys
from datetime import date, datetime

import pytest

from traces import TimeSeries, inf, utils


@pytest.mark.parametrize(
    "method, arguments",
    [
        ("sample_interval", {"sampling_period": 1}),
        ("moving_average", {"sampling_period": 1, "pandas": True}),
        ("plot", {}),
    ],
)
def test_missing_optional_dependency(monkeypatch, method, arguments):
    monkeypatch.setitem(sys.modules, "pandas", None)
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "matplotlib.pyplot", None)
    ts = TimeSeries({0: 1, 5: 2})
    with pytest.raises(ImportError, match=r"pandas|matplotlib"):
        getattr(ts, method)(**arguments)


def test_json_with_nanoseconds_without_pandas(monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", None)
    text = '{"2020-01-01T00:00:00.123456": 1}'
    ts = TimeSeries.from_json(json_string=text)
    assert ts.first_key() == datetime(2020, 1, 1, 0, 0, 0, 123456)


def test_unknown_placement():
    with pytest.raises(ValueError, match="placement"):
        TimeSeries({0: 1, 5: 2}).moving_average(1, placement="middle")


def test_unknown_interpolation():
    with pytest.raises(ValueError):
        TimeSeries({0: 1, 5: 2}).mean(interpolate="cubic")


def test_average_of_words():
    with pytest.raises(TypeError):
        TimeSeries({0: "a", 5: "b"}).moving_average(1)


def test_bins_with_an_empty_mask():
    ts = TimeSeries({datetime(2020, 1, 1): 1, datetime(2020, 1, 2): 2})
    assert len(ts.bin("hours", mask=TimeSeries())) == 0
    with pytest.raises(ValueError, match="mask"):
        ts.mean(mask=TimeSeries())


def test_hours_of_dates():
    steps = utils.datetime_range(date(2020, 1, 1), date(2020, 1, 2), "hours")
    with pytest.raises(ValueError, match="dates"):
        list(steps)


def test_no_result_for_infinity_and_nan():
    nan = float("nan")
    for function in (
        lambda: inf + nan,
        lambda: inf**nan,
        lambda: nan**inf,
        lambda: inf // nan,
    ):
        with pytest.raises(TypeError):
            function()
    assert inf**0 == 1
