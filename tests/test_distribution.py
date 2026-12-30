import datetime

import pytest

from traces import UNKNOWN, Histogram, TimeSeries


def test_distribution():
    start = datetime.datetime(2015, 3, 1)

    # v. simple
    a = TimeSeries()
    a.set(start, 1)
    a.set(datetime.datetime(2015, 3, 2), 0)
    a.set(datetime.datetime(2015, 3, 3), 1)
    a.set(datetime.datetime(2015, 3, 4), 0)
    end = datetime.datetime(2015, 3, 5)

    # not normalized
    distribution = a.distribution(
        start=start,
        end=end,
    )
    assert distribution[0] == 24 * 60 * 60 * 2  # two days
    assert distribution[1] == 24 * 60 * 60 * 2

    # normalized
    distribution = a.distribution(start=start, end=end).normalized()
    assert distribution[0] == 0.5
    assert distribution[1] == 0.5


def test_default_values():
    # v. simple
    a = TimeSeries()
    a.set(datetime.datetime(2015, 3, 1), 1)
    a.set(datetime.datetime(2015, 3, 2), 0)
    a.set(datetime.datetime(2015, 3, 3), 1)
    a.set(datetime.datetime(2015, 3, 4), 0)

    start = datetime.datetime(2015, 3, 1)
    end = datetime.datetime(2015, 3, 4)
    measured = a.distribution(**a.measured_span()).normalized()
    distribution = a.distribution(start=start, end=end).normalized()
    assert measured == distribution
    assert distribution[0] == 1.0 / 3
    assert distribution[1] == 2.0 / 3


def test_mask():
    start = datetime.datetime(2015, 3, 1)

    # v. simple
    a = TimeSeries()
    a.set(start, 1)
    a.set(datetime.datetime(2015, 4, 2), 0)
    a.set(datetime.datetime(2015, 4, 3), 1)
    a.set(datetime.datetime(2015, 4, 4), 0)
    end = datetime.datetime(2015, 4, 5)

    mask = TimeSeries(default=False)
    mask[datetime.datetime(2015, 4, 1)] = True
    mask[datetime.datetime(2015, 4, 3)] = False

    # not normalized
    distribution = a.distribution(
        start=start,
        end=end,
        mask=mask,
    )
    assert distribution[0] == 24 * 60 * 60  # one day
    assert distribution[1] == 24 * 60 * 60

    # normalized
    distribution = a.distribution(
        start=start,
        end=end,
        mask=mask,
    ).normalized()
    assert distribution[0] == 0.5
    assert distribution[1] == 0.5


def test_integer_times():
    # v. simple
    a = TimeSeries()
    a[0] = 1
    a[1] = 0
    a[3] = 1
    a[4] = 0

    distribution = a.distribution(start=0, end=6)

    assert distribution[0] == 4
    assert distribution[1] == 2
    distribution = distribution.normalized()
    assert distribution[0] == 2.0 / 3
    assert distribution[1] == 1.0 / 3


def test_distribution_set():
    time_series = TimeSeries()
    time_series[1.2] = {"broccoli"}
    time_series[1.4] = {"broccoli", "orange"}
    time_series[1.7] = {"broccoli", "orange", "banana"}
    time_series[2.2] = {"orange", "banana"}
    time_series[3.5] = {"orange", "banana", "beets"}

    # TODO: How to convert the set into multiple ts?


def test_distribution_empty():
    ts = TimeSeries()

    mask = TimeSeries(default=0)
    mask[0] = 1
    mask[2] = 0

    # without start and end or a mask, there's no answer for all time
    with pytest.raises(ValueError, match="infinite"):
        ts.distribution()

    # with them, the value is UNKNOWN all of the time
    for arguments in ({"start": 0, "end": 10}, {"mask": mask}):
        with pytest.raises(ValueError, match="UNKNOWN"):
            ts.distribution(**arguments)
        histogram = ts.distribution(**arguments, unknown="propagate")
        assert histogram.normalized() == Histogram.from_dict({UNKNOWN: 1.0})
        assert histogram.mean() is UNKNOWN

    ts = TimeSeries(default=0)
    with pytest.raises(ValueError, match="infinite"):
        ts.distribution()

    # start and end or mask given, is fine
    distribution = ts.distribution(0, 10)
    assert distribution[0] == 10

    distribution = ts.distribution(mask=mask)
    assert distribution[0] == 2

    # a mask that is never truthy counts no time, so nothing is known
    mask = TimeSeries(default=0)
    assert ts.distribution(mask=mask) == Histogram()
    assert ts.distribution(start=0, end=2, mask=mask) == Histogram()
    assert ts.mean(mask=mask) is UNKNOWN

    # a mask that isn't known is an error
    with pytest.raises(ValueError, match="mask"):
        ts.distribution(0, 2, mask=TimeSeries())


def test_none_handling():
    ts = TimeSeries()
    ts[1] = (0, 1)
    ts[2] = (None, 0)
    ts[3] = (2, 0)

    distribution = ts.distribution(**ts.measured_span())
    assert distribution[(0, 1)] == 1
    assert distribution[(None, 0)] == 1


def test_timestamp_range():
    ts = TimeSeries({848: 5.5, 1036: 51.4, 1038: 15.2, 1039: 0.1, 1041: 4.5})
    assert ts.distribution(**ts.measured_span()).max() == 51.4

    with_start_end = ts.distribution(start=755, end=1056, unknown="exclude")
    assert with_start_end.max() == 51.4
    assert with_start_end.min() == 0.1
