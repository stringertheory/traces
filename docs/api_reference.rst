.. _api:

API Reference
=============

.. _timeseries:

TimeSeries
----------

In traces, a TimeSeries is similar to a dictionary that contains
measurements of something at different times. One difference is that
you can ask for the value at any time -- it doesn't need to be at a
measurement time. Let's say you're measuring the contents of a grocery
cart by the number of minutes within a shopping trip.

.. code:: python

    >>> cart = traces.TimeSeries()
    >>> cart[1.2] = {'broccoli'}
    >>> cart[1.7] = {'broccoli', 'apple'}
    >>> cart[2.2] = {'apple'}
    >>> cart[3.5] = {'apple', 'beets'}

If you want to know what's in the cart at 2 minutes, you can simply
get the value using :code:`cart[2]` and you'll see :code:`{'broccoli',
'apple'}`. If you ask for a time before the first measurement, you'll get
:code:`traces.UNKNOWN`, because nothing says what was in the cart then.

.. code:: python

    >>> cart[-1]
    UNKNOWN

If you do know, set the default when creating the TimeSeries:

.. code:: python

    >>> cart = traces.TimeSeries(default=set())
    >>> cart[-1]
    set()

In this case, it might also make sense to add the t=0 point as a
measurement with :code:`cart[0] = set()`.

A time series has a value at *all* times, and the default is its value
from the beginning of time until the first measurement. It isn't counted
as a measurement, but it is a value: that's why two time series with
different defaults aren't equal, and why an operation applies to the
defaults too:

.. code:: python

    >>> a = traces.TimeSeries({1: 10, 5: 20}, default=0)
    >>> b = traces.TimeSeries({1: 10, 5: 20}, default=3)
    >>> a == b
    False
    >>> a.equals(b, start=1)
    True
    >>> (a - b)[0]
    -3

Operators work time by time, and the result has a measurement wherever
either series has one. A constant is shorthand for a time series that
only has a default, so :code:`a + 1` has the same values as :code:`a +
traces.TimeSeries(default=1)`, and :code:`a > 12` is a series of True and
False. Where a value is :code:`UNKNOWN`, so is the result.

.. image:: _static/img/time_by_time.png
   :alt: Series a and b, a + b and a > b.

Questions about a stretch of time, like the mean, take a :code:`start` and
an :code:`end`. Without them they cover all of time, which has no mean,
so that raises an error that says what to do instead:

.. code:: python

    >>> a.mean(0, 10)
    14.0
    >>> a.mean(**a.measured_span())  # from the first to the last measurement
    10.0
    >>> traces.TimeSeries({1: 10, 5: 20}).mean(0, 10, unknown="exclude")
    15.555555555555555

A series has no single truth value, so :code:`if ts:` raises
:code:`TypeError`: use :code:`ts.is_empty()`, :code:`ts.all(start, end)`
or :code:`ts.any(start, end)`. :doc:`semantics` has all of the rules.

Visualizing Time Series
+++++++++++++++++++++++

The TimeSeries class provides a :code:`plot()` method for easy visualization of your data:

.. code:: python

    >>> ts = traces.TimeSeries()
    >>> ts[0] = 0
    >>> ts[1] = 2
    >>> ts[3] = 1
    >>> ts[5] = 0
    >>>
    >>> # Create a basic plot with default settings
    >>> fig, ax = ts.plot()

You can customize the plot appearance with various parameters:

.. code:: python

    >>> # Create a plot with linear interpolation and custom styling
    >>> fig, ax = ts.plot(
    ...     interpolate="linear",  # Use linear interpolation between points
    ...     figure_width=10,       # Set figure width in inches
    ...     linewidth=2,           # Set line thickness
    ...     marker="s",            # Use square markers
    ...     markersize=5,          # Set marker size
    ...     color="#FF5733"        # Use custom color
    ... )

The plot method returns matplotlib objects that you can further customize or save to a file:

.. code:: python

    >>> # Add title and labels
    >>> ax.set_title("My Time Series Data")
    >>> ax.set_xlabel("Time")
    >>> ax.set_ylabel("Value")
    >>>
    >>> # Save the plot to a file
    >>> fig.savefig("my_timeseries.png")

Where the value is :code:`UNKNOWN`, the plot has a gap.

.. autoclass:: traces.TimeSeries
    :members:

.. _histogram:

Histogram
---------

.. autoclass:: traces.Histogram
    :members:

.. _eventseries:

EventSeries
-----------

An EventSeries represents a sequence of events that occur at specific times.
Unlike TimeSeries which tracks measurements (values) over time, EventSeries
only tracks when events occur, without associated values.

.. code:: python

    >>> # Track website login events
    >>> logins = traces.EventSeries([
    ...     "2023-05-01 08:15",
    ...     "2023-05-01 09:30",
    ...     "2023-05-01 10:45",
    ...     "2023-05-01 12:00"
    ... ])

EventSeries is useful for analyzing:

* Event frequencies and patterns
* Time intervals between events
* Event counts within specific time ranges
* Active cases over time (like support tickets, hospital stays)

.. code:: python

    >>> # Count events in a time range
    >>> logins.events_between("2023-05-01 08:00", "2023-05-01 10:00")
    2

    >>> # Get cumulative count of events over time
    >>> cumulative = logins.cumulative_sum()
    >>> cumulative["2023-05-01 11:00"]
    3

.. autoclass:: traces.EventSeries
    :members:

.. _unknown:

UNKNOWN
-------

.. data:: traces.UNKNOWN

    The value of a series where it isn't known, and the default default.
    Operators give UNKNOWN where a value is UNKNOWN, and reductions raise
    over UNKNOWN time unless ``unknown="exclude"`` or
    ``unknown="propagate"``. ``bool(UNKNOWN)`` raises ``TypeError``.

    ``None`` and ``NaN`` are ordinary values, not unknown. If your data
    uses them (or a number like ``-999``) to mean "not known", say so once
    with :meth:`traces.TimeSeries.replace`:

    .. code:: python

        >>> ts = traces.TimeSeries({0: 1, 5: None, 8: 2})
        >>> ts.replace(None, traces.UNKNOWN)
        TimeSeries({0: 1, 5: UNKNOWN, 8: 2})
