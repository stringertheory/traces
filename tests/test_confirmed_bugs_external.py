"""Confirmed bugs in traces 0.7.0 that need pandas to show."""

from datetime import datetime, timedelta

from traces import TimeSeries


def test_03_sample_interval_ignores_the_value_before_the_bin():
    ts = TimeSeries(
        {
            datetime(2020, 1, 1, 0): 10,
            datetime(2020, 1, 1, 1): 0,
            datetime(2020, 1, 1, 2): 0,
        }
    )
    hour = timedelta(hours=1)
    assert ts.sample_interval(hour, operation="max").tolist() == [10, 0]
    ts = -1 * ts
    assert ts.sample_interval(hour, operation="min").tolist() == [-10, 0]
