"""Pins the behaviour agreed for open questions on GitHub.

Issues 123 (DataFrame) and 230 (NaT) need pandas and are in
``test_found_bugs_external.py``.
"""

import operator

import pytest

from traces import TimeSeries


def test_issue_113_logical_or_uses_the_defaults():
    a = TimeSeries({10: 0}, default=1)
    b = TimeSeries(default=0)
    assert a.logical_or(b)[1] == 1
    assert a.logical_and(b)[1] == 0
    assert a.logical_xor(b)[1] is True


def test_issue_279_a_given_default_wins_even_if_it_is_none():
    a = TimeSeries({0: 1}, default=2)
    assert a.operation(3, operator.mul).default == 6
    assert a.operation(3, operator.mul, default=0).default == 0
    assert a.operation(3, operator.mul, default=None).default is None


def test_issue_279_impossible_defaults_give_none():
    a = TimeSeries({0: 1}, default=0)
    assert (1 / a).default is None
    assert (a - TimeSeries({0: 1})).default is None


def test_issue_278_truth_is_about_measurements():
    assert not TimeSeries(default=1)
    assert TimeSeries(default=1).is_empty()
    assert TimeSeries({0: 0})


OPERATORS = [
    operator.add,
    operator.sub,
    operator.mul,
    operator.truediv,
    operator.floordiv,
    operator.mod,
    operator.pow,
]


@pytest.mark.parametrize("function", OPERATORS)
def test_issues_283_284_constant_on_either_side(function):
    ts = TimeSeries({0: 2, 1: 3}, default=5)
    assert function(ts, 4).items() == [(0, function(2, 4)), (1, function(3, 4))]
    assert function(ts, 4).default == function(5, 4)
    assert function(4, ts).items() == [(0, function(4, 2)), (1, function(4, 3))]
    assert function(4, ts).default == function(4, 5)


def test_issues_170_282_283_unary_operators():
    ts = TimeSeries({0: -1, 1: 2, 2: None}, default=-3)
    assert (-ts).items() == [(0, 1), (1, -2), (2, None)]
    assert (-ts).default == 3
    assert abs(ts).items() == [(0, 1), (1, 2), (2, None)]
    assert abs(ts).default == 3
    assert +ts == ts
    flags = TimeSeries({0: False, 1: True})
    assert (~flags).items() == [(0, True), (1, False)]
    # and for anything else
    squared = ts.operation(None, lambda x, _: x and x**2)
    assert squared.items() == [(0, 1), (1, 4), (2, None)]


def test_none_is_unknown_except_in_a_sum():
    ts = TimeSeries({0: None, 1: 2})
    assert (ts - 1).items() == [(0, None), (1, 1)]
    assert (ts * 3).items() == [(0, None), (1, 6)]
    assert ts.threshold(1).items() == [(0, None), (1, True)]
    assert (ts + 1).items() == [(0, 1), (1, 3)]
