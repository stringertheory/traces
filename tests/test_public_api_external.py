"""Check that every public function has a property test.

COVERED is written by hand: add a line for each new function or method, with
the test that compares it with something simple. It says where to look, and
the test below fails if a function or a test is missing.
"""

import importlib
import inspect
import pkgutil

import pytest
from hypothesis.stateful import RuleBasedStateMachine

import traces
from traces import EventSeries

# methods of list that change it, or that aren't an operator
FROM_LIST = {
    name
    for name in dir(list)
    if not name.startswith("_") or name in ("__delitem__", "__setitem__")
}

COVERED = {
    # eventseries
    "eventseries.EventSeries.__delitem__": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.__iadd__": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.__imul__": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.__init__": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.__setitem__": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.append": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.bisect_left": "events::test_bisect",
    "eventseries.EventSeries.bisect_right": "events::test_bisect",
    "eventseries.EventSeries.clear": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.copy": "events::test_copies",
    "eventseries.EventSeries.count": "events::test_reading_is_like_a_list",
    "eventseries.EventSeries.count_active": "events::test_count_active",
    "eventseries.EventSeries.cumsum": "events::test_cumulative_sum",
    "eventseries.EventSeries.cumulative_sum": "events::test_cumulative_sum",
    "eventseries.EventSeries.events_between": "events::test_events_between",
    "eventseries.EventSeries.extend": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.index": "events::test_reading_is_like_a_list",
    "eventseries.EventSeries.insert": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.iter_interevent_times": "events::test_interevent_times",
    "eventseries.EventSeries.pop": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.remove": "events::test_every_change_keeps_the_events_sorted",
    "eventseries.EventSeries.reverse": "events::test_reverse_and_other_orders_are_refused",
    "eventseries.EventSeries.sort": "events::test_every_change_keeps_the_events_sorted",
    # histogram
    "histogram.Histogram.__add__": "histogram::test_add",
    "histogram.Histogram.__bool__": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.__contains__": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.__eq__": "histogram::test_equality",
    "histogram.Histogram.__getitem__": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.__init__": "histogram::test_constructor_counts_each_value",
    "histogram.Histogram.__iter__": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.__len__": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.__repr__": "histogram::test_repr",
    "histogram.Histogram.__setitem__": "histogram::test_setting_counts",
    "histogram.Histogram.__setstate__": "histogram::test_pickle",
    "histogram.Histogram.add": "histogram::test_add",
    "histogram.Histogram.bin": "histogram::test_bin",
    "histogram.Histogram.from_dict": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.items": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.keys": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.max": "histogram::test_min_and_max",
    "histogram.Histogram.mean": "histogram::test_mean",
    "histogram.Histogram.median": "histogram::test_quantiles_and_median",
    "histogram.Histogram.min": "histogram::test_min_and_max",
    "histogram.Histogram.normalized": "histogram::test_total_and_normalized",
    "histogram.Histogram.quantile": "histogram::test_quantile",
    "histogram.Histogram.quantiles": "histogram::test_quantiles_and_median",
    "histogram.Histogram.standard_deviation": "histogram::test_variance_and_standard_deviation",
    "histogram.Histogram.total": "histogram::test_total_and_normalized",
    "histogram.Histogram.values": "histogram::test_container_is_like_a_dict",
    "histogram.Histogram.variance": "histogram::test_variance_and_standard_deviation",
    "histogram.UnhashableType": "histogram::test_unhashable_values_are_refused",
    "histogram.UnorderableElements": "histogram::test_values_without_order",
    # infinity
    "infinity.Infinity.__abs__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__add__": "infinity::test_arithmetic",
    "infinity.Infinity.__bool__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__div__": "infinity::test_old_names_of_division",
    "infinity.Infinity.__eq__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__float__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__floordiv__": "infinity::test_infinity_divided_and_rounded_down",
    "infinity.Infinity.__ge__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__gt__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__hash__": "infinity::test_equal_things_have_equal_hashes",
    "infinity.Infinity.__init__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__le__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__lt__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__mul__": "infinity::test_arithmetic",
    "infinity.Infinity.__ne__": "infinity::test_comparisons_with_times",
    "infinity.Infinity.__neg__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__nonzero__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__pos__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__pow__": "infinity::test_arithmetic",
    "infinity.Infinity.__radd__": "infinity::test_arithmetic",
    "infinity.Infinity.__rdiv__": "infinity::test_old_names_of_division",
    "infinity.Infinity.__repr__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__rfloordiv__": "infinity::test_division_of_infinity_that_rounds_down",
    "infinity.Infinity.__rmod__": "infinity::test_remainder",
    "infinity.Infinity.__rmul__": "infinity::test_arithmetic",
    "infinity.Infinity.__rpow__": "infinity::test_arithmetic",
    "infinity.Infinity.__rsub__": "infinity::test_arithmetic",
    "infinity.Infinity.__rtruediv__": "infinity::test_arithmetic",
    "infinity.Infinity.__str__": "infinity::test_signs_and_conversions",
    "infinity.Infinity.__sub__": "infinity::test_arithmetic",
    "infinity.Infinity.__truediv__": "infinity::test_arithmetic",
    "infinity.Infinity.timetuple": "infinity::test_timetuple",
    "infinity.is_infinite": "infinity::test_is_infinite",
    # plot
    "plot.plot": "misc::test_plot_options",
    # sorted_dict
    "sorted_dict.SortedDict.__bool__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__contains__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__delitem__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__eq__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__getitem__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__init__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__iter__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__len__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__repr__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.__setitem__": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.bisect_left": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.bisect_right": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.delete_range": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.irange": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.islice": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.items": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.keys": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.peekitem": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.update": "editing::TestSortedDictEdits",
    "sorted_dict.SortedDict.values": "editing::TestSortedDictEdits",
    # timeseries
    "timeseries.TimeSeries.__abs__": "operators::test_unary",
    "timeseries.TimeSeries.__add__": "operators::test_operator",
    "timeseries.TimeSeries.__and__": "operators::test_operator",
    "timeseries.TimeSeries.__bool__": "editing::TestEdits",
    "timeseries.TimeSeries.__contains__": "editing::TestEdits",
    "timeseries.TimeSeries.__delitem__": "editing::TestEdits",
    "timeseries.TimeSeries.__eq__": "editing::test_equality",
    "timeseries.TimeSeries.__float__": "editing::TestEdits",
    "timeseries.TimeSeries.__floordiv__": "operators::test_operator",
    "timeseries.TimeSeries.__ge__": "operators::test_operator",
    "timeseries.TimeSeries.__getitem__": "editing::test_get_previous",
    "timeseries.TimeSeries.__getstate__": "editing::TestEdits",
    "timeseries.TimeSeries.__gt__": "operators::test_operator",
    "timeseries.TimeSeries.__init__": "editing::test_constructor",
    "timeseries.TimeSeries.__int__": "editing::TestEdits",
    "timeseries.TimeSeries.__invert__": "operators::test_to_bool",
    "timeseries.TimeSeries.__iter__": "editing::TestEdits",
    "timeseries.TimeSeries.__le__": "operators::test_operator",
    "timeseries.TimeSeries.__len__": "editing::TestEdits",
    "timeseries.TimeSeries.__lt__": "operators::test_operator",
    "timeseries.TimeSeries.__mod__": "operators::test_operator",
    "timeseries.TimeSeries.__mul__": "operators::test_operator",
    "timeseries.TimeSeries.__neg__": "operators::test_unary",
    "timeseries.TimeSeries.__or__": "operators::test_operator",
    "timeseries.TimeSeries.__pos__": "operators::test_unary",
    "timeseries.TimeSeries.__pow__": "operators::test_operator",
    "timeseries.TimeSeries.__radd__": "operators::test_operator",
    "timeseries.TimeSeries.__rand__": "operators::test_operator",
    "timeseries.TimeSeries.__repr__": "editing::test_repr",
    "timeseries.TimeSeries.__rfloordiv__": "operators::test_operator",
    "timeseries.TimeSeries.__rmod__": "operators::test_operator",
    "timeseries.TimeSeries.__rmul__": "operators::test_operator",
    "timeseries.TimeSeries.__ror__": "operators::test_operator",
    "timeseries.TimeSeries.__rpow__": "operators::test_operator",
    "timeseries.TimeSeries.__rsub__": "operators::test_operator",
    "timeseries.TimeSeries.__rtruediv__": "operators::test_operator",
    "timeseries.TimeSeries.__rxor__": "operators::test_operator",
    "timeseries.TimeSeries.__setitem__": "editing::TestEdits",
    "timeseries.TimeSeries.__setstate__": "editing::TestEdits",
    "timeseries.TimeSeries.__str__": "editing::test_str",
    "timeseries.TimeSeries.__sub__": "operators::test_operator",
    "timeseries.TimeSeries.__truediv__": "operators::test_operator",
    "timeseries.TimeSeries.__xor__": "operators::test_operator",
    "timeseries.TimeSeries.all": "time::test_all_and_any",
    "timeseries.TimeSeries.any": "time::test_all_and_any",
    "timeseries.TimeSeries.bin": "time::test_bin",
    "timeseries.TimeSeries.compact": "editing::TestEdits",
    "timeseries.TimeSeries.count_by_value": "operators::test_count_by_value",
    "timeseries.TimeSeries.difference": "operators::test_named_methods",
    "timeseries.TimeSeries.distribution": "time::test_distribution",
    "timeseries.TimeSeries.distribution_by_day_of_week": "time::test_distribution_by_hour_of_day_and_day_of_week",
    "timeseries.TimeSeries.distribution_by_hour_of_day": "time::test_distribution_by_hour_of_day_and_day_of_week",
    "timeseries.TimeSeries.eq": "operators::test_eq_and_ne",
    "timeseries.TimeSeries.equals": "misc::test_equals",
    "timeseries.TimeSeries.exists": "editing::test_is_not_none",
    "timeseries.TimeSeries.first_item": "editing::test_items_by_index",
    "timeseries.TimeSeries.first_key": "editing::test_items_by_index",
    "timeseries.TimeSeries.first_value": "editing::test_items_by_index",
    "timeseries.TimeSeries.from_csv": "io::test_csv",
    "timeseries.TimeSeries.from_json": "io::test_json_round_trip",
    "timeseries.TimeSeries.ge": "operators::test_named_methods",
    "timeseries.TimeSeries.get": "editing::test_get_previous",
    "timeseries.TimeSeries.get_item_by_index": "editing::test_items_by_index",
    "timeseries.TimeSeries.gt": "operators::test_named_methods",
    "timeseries.TimeSeries.is_empty": "editing::TestEdits",
    "timeseries.TimeSeries.is_known": "editing::test_is_not_none",
    "timeseries.TimeSeries.is_not_none": "editing::test_is_not_none",
    "timeseries.TimeSeries.items": "editing::TestEdits",
    "timeseries.TimeSeries.iter_merge": "operators::test_iter_merge",
    "timeseries.TimeSeries.iter_merge_transitions": "operators::test_iter_merge_transitions",
    "timeseries.TimeSeries.iterintervals": "editing::test_iterintervals",
    "timeseries.TimeSeries.iterperiods": "time::test_iterperiods",
    "timeseries.TimeSeries.iter_transitions": "time::test_iter_transitions",
    "timeseries.TimeSeries.map": "operators::test_map",
    "timeseries.TimeSeries.rising_edges": "time::test_edges",
    "timeseries.TimeSeries.falling_edges": "time::test_edges",
    "timeseries.TimeSeries.last_item": "editing::test_items_by_index",
    "timeseries.TimeSeries.last_key": "editing::test_items_by_index",
    "timeseries.TimeSeries.last_value": "editing::test_items_by_index",
    "timeseries.TimeSeries.le": "operators::test_named_methods",
    "timeseries.TimeSeries.linear_interpolate": "time::test_scaled_time_and_linear_interpolate",
    "timeseries.TimeSeries.logical_and": "operators::test_named_methods",
    "timeseries.TimeSeries.logical_or": "operators::test_named_methods",
    "timeseries.TimeSeries.logical_xor": "operators::test_named_methods",
    "timeseries.TimeSeries.lt": "operators::test_named_methods",
    "timeseries.TimeSeries.mean": "time::test_mean",
    "timeseries.TimeSeries.measured_span": "time::test_measured_span",
    "timeseries.TimeSeries.merge": "operators::test_merge",
    "timeseries.TimeSeries.moving_average": "time::test_moving_average",
    "timeseries.TimeSeries.multiply": "operators::test_named_methods",
    "timeseries.TimeSeries.n_measurements": "editing::TestEdits",
    "timeseries.TimeSeries.n_points": "time::test_n_points",
    "timeseries.TimeSeries.ne": "operators::test_eq_and_ne",
    "timeseries.TimeSeries.operation": "operators::test_operation",
    "timeseries.TimeSeries.plot": "misc::test_plot_shows_the_data",
    "timeseries.TimeSeries.remove": "editing::TestEdits",
    "timeseries.TimeSeries.remove_points_from_interval": "editing::TestEdits",
    "timeseries.TimeSeries.sample": "time::test_sample",
    "timeseries.TimeSeries.sample_interval": "time::test_sample_interval",
    "timeseries.TimeSeries.scaled_time": "time::test_scaled_time_and_linear_interpolate",
    "timeseries.TimeSeries.set": "editing::TestEdits",
    "timeseries.TimeSeries.set_interval": "editing::TestEdits",
    "timeseries.TimeSeries.set_many": "editing::TestEdits",
    "timeseries.TimeSeries.shift": "operators::test_shift",
    "timeseries.TimeSeries.replace": "operators::test_replace",
    "timeseries.TimeSeries.slice": "time::test_slice",
    "timeseries.TimeSeries.sum": "operators::test_named_methods",
    "timeseries.TimeSeries.threshold": "operators::test_threshold",
    "timeseries.TimeSeries.to_bool": "operators::test_to_bool",
    "timeseries.TimeSeries.to_json": "io::test_json_round_trip",
    "timeseries.TimeSeries.unknown_intervals": "time::test_unknown_intervals_and_is_known",
    "timeseries.day_of_week": "time::test_hour_of_day_and_day_of_week",
    "timeseries.hour_of_day": "time::test_hour_of_day_and_day_of_week",
    # unknown
    "unknown.Unknown.__bool__": "misc::test_unknown",
    "unknown.Unknown.__copy__": "misc::test_unknown",
    "unknown.Unknown.__deepcopy__": "misc::test_unknown",
    "unknown.Unknown.__new__": "misc::test_unknown",
    "unknown.Unknown.__reduce__": "misc::test_unknown",
    "unknown.Unknown.__repr__": "misc::test_unknown",
    # utils
    "utils.bin_edges": "time::test_bin",
    "utils.parse_bin_size": "time::test_bin",
    "utils.divides_evenly": "time::test_bin",
    "utils.multiple_below": "time::test_bin_of_numbers",
    "utils.check_bin_width": "time::test_bin_of_numbers",
    "utils.check_ordered": "misc::test_check_ordered",
    "utils.check_time": "misc::test_check_ordered",
    "utils.convert_args_to_list": "misc::test_convert_args_to_list",
    "utils.datetime_floor": "time::test_datetime_floor",
    "utils.datetime_to_numpy": "time::test_bin",
    "utils.datetime_range": "time::test_datetime_range",
    "utils.datetime_shift": "time::test_datetime_shift",
    "utils.duration_to_number": "time::test_duration_to_number",
    "utils.fine": "misc::test_fine",
    "utils.floor_datetime": "time::test_datetime_floor",
    "utils.floor_same_type": "misc::test_floor_same_type",
    "utils.is_numpy_datetime": "time::test_time_midpoint",
    "utils.is_numpy_timedelta": "time::test_duration_to_number",
    "utils.is_same": "misc::test_is_same",
    "utils.numpy_duration": "time::test_sample_by_seconds",
    "utils.numpy_seconds": "time::test_duration_to_number",
    "utils.numpy_to_datetime": "time::test_bin",
    "utils.pairwise": "misc::test_pairwise",
    "utils.plain": "misc::test_plain",
    "utils.real_time": "misc::test_real_time_and_to_zone",
    "utils.time_midpoint": "time::test_time_midpoint",
    "utils.to_zone": "misc::test_real_time_and_to_zone",
    "utils.wall_time": "misc::test_wall_time",
    "utils.weekday_number": "time::test_weekday_number",
}


def is_public(name):
    is_operator = name.startswith("__") and name.endswith("__")
    return is_operator or not name.startswith("_")


def public_callables():
    """The name of every public function, class method and exception that
    is defined in the package.
    """
    for info in pkgutil.iter_modules(traces.__path__):
        module = importlib.import_module(f"traces.{info.name}")
        for name, value in vars(module).items():
            if (
                getattr(value, "__module__", None) != module.__name__
                or not is_public(name)
                or not callable(value)
            ):
                continue
            name = f"{info.name}.{name}"
            if not inspect.isclass(value) or issubclass(value, Exception):
                yield name
            else:
                yield from (
                    f"{name}.{method}" for method in public_methods(value)
                )


def public_methods(cls):
    for name, value in vars(cls).items():
        if is_public(name) and (
            inspect.isfunction(value)
            or isinstance(value, staticmethod | classmethod | property)
        ):
            yield name
    if cls is EventSeries:
        yield from FROM_LIST - set(vars(cls))


def is_property_test(test):
    if inspect.isclass(test):  # a machine that makes random changes
        return test.__module__ == RuleBasedStateMachine.__module__
    return hasattr(test, "hypothesis")


def test_every_public_function_is_covered():
    """COVERED has all public functions, and nothing that is gone."""
    names = set(public_callables())
    assert sorted(names - set(COVERED)) == [], "write a property test"
    assert sorted(set(COVERED) - names) == [], "these don't exist any more"


@pytest.mark.parametrize("where", sorted(set(COVERED.values())))
def test_the_property_test_exists(where):
    """Every test in COVERED exists, and draws its input at random."""
    file, name = where.split("::")
    module = importlib.import_module(
        f".test_model_{file}_external", __package__
    )
    assert is_property_test(getattr(module, name, None))
