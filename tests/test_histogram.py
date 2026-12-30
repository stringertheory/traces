import datetime

import pytest

import traces


def test_normalize():
    data = [15, 15, 20, 20, 20, 35, 35, 40, 40, 50, 50]
    histogram = traces.Histogram(data)
    normalized = histogram.normalized()

    assert sum(normalized.values()) == 1.0


def test_addition():
    hist_a = traces.Histogram([1, 1, 1, 2, 3, 5])
    hist_b = traces.Histogram([0, 0, 1, 2, 2])

    together = hist_a.add(hist_b)
    assert list(together.items()) == [(0, 2), (1, 4), (2, 3), (3, 1), (5, 1)]


def test_minmax_with_zeros():
    histogram = traces.Histogram()

    histogram[0] += 0
    histogram[1] += 1
    histogram[2] += 1
    histogram[3] += 0

    assert histogram.min() == 1
    assert histogram.max() == 2


def test_histogram_stats_of_nothing():
    histogram = traces.Histogram()

    assert histogram.mean() is traces.UNKNOWN
    assert histogram.variance() is traces.UNKNOWN
    assert histogram.standard_deviation() is traces.UNKNOWN
    assert histogram.min() is traces.UNKNOWN
    assert histogram.max() is traces.UNKNOWN
    assert histogram.median() is traces.UNKNOWN

    histogram = traces.Histogram.from_dict({traces.UNKNOWN: 1, 3: 1})

    assert histogram.mean() is traces.UNKNOWN
    assert histogram.variance() is traces.UNKNOWN
    assert histogram.standard_deviation() is traces.UNKNOWN
    assert histogram.min() is traces.UNKNOWN
    assert histogram.max() is traces.UNKNOWN
    assert histogram.median() is traces.UNKNOWN

    ts = traces.TimeSeries()
    ts[0] = traces.UNKNOWN
    ts[1] = 5
    ts[2] = 6
    ts[3] = traces.UNKNOWN
    ts[9] = 7
    ts[10] = traces.UNKNOWN

    histogram = ts.distribution(start=0, end=10, unknown="exclude")
    assert histogram.mean() == 6
    assert histogram.max() == 7
    assert histogram.min() == 5


def test_bin():
    histogram = traces.Histogram.from_dict({3: 1, 14: 2.5, 17: 1, -3: 1})
    assert list(histogram.bin(10).items()) == [(-10, 1), (0, 1), (10, 3.5)]
    by_edges = histogram.bin([-10, 0, 15, 30])
    assert list(by_edges.items()) == [(-10, 1), (0, 3.5), (15, 1)]


def test_bin_of_dates():
    dates = [datetime.date(2024, 2, 1), datetime.date(2024, 5, 20)]
    binned = traces.Histogram(dates).bin("3mo")
    assert list(binned) == [
        datetime.date(2024, 1, 1),
        datetime.date(2024, 4, 1),
    ]


@pytest.mark.parametrize(
    ("data", "bins", "error"),
    [
        ([1], 0, ValueError),
        ([1], -2, ValueError),
        ([1], [0, 0, 1], ValueError),
        ([1], [], ValueError),
        ([-3], [0, 30], ValueError),
        ([30], [0, 30], ValueError),
        ([1], "2 days", ValueError),
        (["a"], 10, TypeError),
        ([None], 10, TypeError),
        ([1], object(), TypeError),
    ],
)
def test_bin_that_raises(data, bins, error):
    with pytest.raises(error):
        traces.Histogram(data).bin(bins)
