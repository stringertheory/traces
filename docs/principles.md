# Principles

These principles decide how a `TimeSeries` behaves: what operators,
built-in functions and methods do with it, and what they return. They
are the rules for the 1.0 API. When a question about the API comes up,
the answer should follow from them. If it doesn't, a principle is
missing, and it should be added here first.

The examples show 1.0 behaviour. Some of it differs from 0.7; the list
at the end says where.

## 1. A TimeSeries is a record and a function

A TimeSeries is two things at once:

- a **record** of measurements: the times something was measured, the
  values measured, and a default for the time before the first one;
- the **function** the record defines: a value at every time, which is
  the most recent measured value (or the default, before the first
  one).

Some uses care mostly about the function, such as the state of a switch
or the office a person works in. Others care about the record too, such
as a voltage that was only read now and then. traces serves both, so
every operation answers a question about one or the other, and its
documentation says which.

To tell which, add a measurement that doesn't change the function, such
as one that repeats the value before it. If the answer can change, the
operation is about the record. If it can't, the operation is about the
function.

```python
a = TimeSeries({0: 1, 10: 2})
b = TimeSeries({0: 1, 5: 1, 10: 2})  # the measurement at 5 repeats 1

# About the function: the same answers
a[7], b[7]                   # 1, 1
a.mean(0, 20), b.mean(0, 20) # 1.5, 1.5
a.equals(b)                  # True

# About the record: different answers
len(a), len(b)               # 2, 3
a == b                       # False
```

Every kind of operation falls into one of these groups:

| Group                                      | Examples                                                                   | About                                     | Returns                                                                                        |
| ------------------------------------------ | -------------------------------------------------------------------------- | ----------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Questions about the record                 | `len`, `is_empty`, `t in ts`, `iter`, `==`, `repr`, `to_json`, `first_key` | record                                    | a plain value                                                                                  |
| Lookup                                     | `ts[t]`, `get`                                                             | function                                  | one value                                                                                      |
| Time by time, one series                   | `-ts`, `abs`, `~`, `to_bool`, `map`, `ts > 3`                              | function                                  | a TimeSeries                                                                                   |
| Time by time, several series or a constant | `a + b`, `a & b`, `a.eq(b)`, `operation`, `merge`                          | function                                  | a TimeSeries                                                                                   |
| Reductions over a time range               | `mean`, `distribution`, `all`, `any`, `equals`                             | function                                  | one value                                                                                      |
| New times                                  | `slice`, `sample`, `moving_average`, `bin`                                 | function                                  | a TimeSeries (`slice`), or results by time: a list of pairs, a dict (`bin`) or a pandas Series |
| Edits                                      | `ts[t] = v`, `set_many`, `del ts[t]`, `compact`                            | record                                    | nothing; the series changes                                                                    |
| Changes and intervals                      | `iterintervals`, `iterperiods`, `iter_transitions`                         | either, chosen by an option (principle 8) | intervals or changes                                                                           |

Note that `compact` changes the record and never the function: that's
what makes a measurement it removes one that "repeats the value".

The reference model checks this principle: every operation about the
function gives the same answer for `ts` and a compacted copy of it.

## 2. What Python does on its own describes the record

Python and other libraries call some methods without being asked: `if`
and `not` call `bool`; `x in some_list`, `list.index`, `assert a == b`
and test frameworks call `==`; loops call `iter`; debuggers call
`repr`. The code that calls them doesn't know it has a TimeSeries, so
they give the kind of answer any Python object gives, about the record.

```python
len(a)                 # 2: the number of measurements; the default isn't one
5 in a                 # False: is there a measurement at time 5?
for time, value in a:  # each measurement, in time order
    ...
```

With `a` and `b` from principle 1, which have the same value at all
times but different measurements:

```python
series = [a, b]
series.index(b)        # 1
```

`list.index` finds `b` by comparing it to each item with `==`. Because
`==` compares records, `a == b` is `False`, and it finds the right one.
If `==` compared values, `a == b` would be `True` and `index` would
return 0, which is `a`. If `==` worked time by time, it would return a
TimeSeries, which has no single `True` or `False` (principle 5), so
`index` would raise.

Iterating gives `(time, value)` pairs, because that's what people want
almost every time, while `in` checks times, like a dict. So `t in ts`
and `t in list(ts)` disagree.

A TimeSeries can be changed, so it can't be a dict key or in a set.

### Equality

`a == b` is `True` when the two have the same default and the same
measurements: the same times, with the same values.

That's the strictest kind of equality, on purpose. If `a == b` is
`True`, then you can use `b` anywhere you'd use `a` and nothing turns
out different: not `len`, not `list`, not `to_json`. If `==` only meant
"the same value at all times", `a == b` above would be `True`, a test
checking that would pass, and code later on would still see 2
measurements in one and 3 in the other.

The other kinds of equality are methods:

| Question                                        | Use                       | Returns                        |
| ----------------------------------------------- | ------------------------- | ------------------------------ |
| Is everything the same: default, times, values? | `a == b`                  | `True` or `False`              |
| Is the value the same at all times in a range?  | `a.equals(b, start, end)` | `True` or `False`              |
| When is the value the same?                     | `a.eq(b)`                 | a TimeSeries of `True`/`False` |

`equals` and `eq` take `tolerance=` for measured numbers, where values
that are only nearly the same should count as the same.

`!=` is always `not (a == b)`.

## 3. Operators you write work time by time

An operator that isn't one Python calls on its own (principle 2) gives
a new TimeSeries. Its value at each time comes from the values of the
inputs at that time.

```python
temp = TimeSeries({0: 20, 10: 25}, default=18)

temp + 1     # TimeSeries({0: 21, 10: 26}, default=19)
1 + temp     # the same
temp > 22    # TimeSeries({0: False, 10: True}, default=False)
-temp        # TimeSeries({0: -20, 10: -25}, default=-18)
~(temp > 22) # TimeSeries({0: True, 10: False}, default=True)
```

- **This covers** `+ - * / // % **`, unary `-`, `+` and `abs`, `~ & | ^`,
  and the comparisons `< <= > >=`. It doesn't cover `==` and `!=`
  (principle 2).
- **Every time-by-time comparison has a method too**, with the names
  from Python's `operator` module: `eq`, `ne`, `lt`, `le`, `gt`, `ge`.
  So `a.eq(b)` is the time-by-time version of `==`, and `a.lt(b)` is
  the same as `a < b`.
- **Defaults are values.** The default of the result comes from the
  defaults of the inputs, by the same rule as every other value.
- **A constant is a series with the same value at all times and no
  measurements.** So `temp + 1` has measurements exactly where `temp`
  has them. Anything that isn't a TimeSeries counts as a constant,
  except things that are a series themselves: a pandas `Series`, a
  dict, or a list of `(time, value)` pairs. Those raise, and the
  message says to make a TimeSeries of them first.
- **Operators never change times.** `ts + timedelta(hours=1)` adds an
  hour to each value. It doesn't move the series later in time. To do
  that, use the `shift` method.
- **When two series are combined**, the result has a measurement at
  every time either input has one.
- **If the calculation fails, the operator raises.** For example,
  `TimeSeries({0: "x"}) + 1` raises a `TypeError`. It doesn't hide the
  failure as a missing value.

`and`, `or` and `not` can't be changed by a class: Python always asks
for one `True`/`False` answer (principle 5). Use `&`, `|` and `~` to
combine series time by time.

## 4. Reducing a series to one value takes a time range

A mean, a distribution or an "is it always true?" is an answer about
some stretch of time. Every method that reduces a series to one value
takes `start` and `end`.

```python
ts = TimeSeries({0: 1, 10: 2}, default=0)

ts.mean(0, 20)       # 1.5
ts.all(0, 20)        # True: the value is truthy from 0 to 20
ts.any(0, 20)        # True: the value is truthy somewhere between 0 to 20
ts.equals(other)     # no range given: compares all time
ts.mean()            # error: a mean over all time doesn't exist
```

When `start` and `end` are left out, the range is all time. If the
method has no answer over all time, like a mean, it raises and says so.
It never picks a range from the measurements, such as "the first to
the last measurement". That range belongs to the record, and the answer
would fail the test in principle 1. Adding `{20: 2}` to `ts` above
repeats a value, but it would move "the last measurement" from 10 to
20, and change the mean from 1 to 1.5.

To use the range from the first to the last measurement, say so.
`ts.measured_span()` gives it, in the form every reduction accepts:

```python
ts.measured_span()               # {"start": 0, "end": 10}
ts.mean(**ts.measured_span())    # 1
```

The value of the last measurement doesn't count in that range, because
the range ends where it starts. Above, the mean is 1, and the 2 at
time 10 has no weight.

## 5. When there's no obvious answer, raise, and say what to do

If Python needs a single answer and there's more than one reasonable
meaning, traces raises instead of choosing. The message names the
choices, written so they can be copied.

```python
if ts:
    ...
```

```
TypeError: a TimeSeries has no single True or False value.
  To check for measurements:             not ts.is_empty()
  To check that it's true at all times:  ts.all(start, end)
  To check that it's ever true:          ts.any(start, end)
```

These raise in the same way:

- `bool(ts)`, `int(ts)` and `float(ts)`, so also `if ts`, `not ts` and
  `a and b`
- `bool(UNKNOWN)` (principle 6)
- a reduction over time where the value is unknown (principle 6)
- a reduction with no range, where there's no answer over all time
  (principle 4)
- a time that can't be put in order, like `None`, `NaN` or `NaT`
- data that can't be read as a series, like a whole pandas `DataFrame`

## 6. `UNKNOWN` is the only special value

**traces doesn't decide what your values mean. The one thing it knows
for itself is when it has no value, and `traces.UNKNOWN` is how it says
so.**

Three values are easy to mix up. Each has one meaning:

| Value     | Means                                                       | traces treats it                           |
| --------- | ----------------------------------------------------------- | ------------------------------------------ |
| `UNKNOWN` | the value isn't known                                       | specially, by the rules below              |
| `None`    | whatever your data means by it, often "known to be nothing" | as an ordinary value, the way Python does  |
| `NaN`     | a float that isn't a number, as from `0 / 0`                | as an ordinary number, the way Python does |

```python
office = TimeSeries({2020: "Main St", 2024: None})  # None: known, no office
office[2018]    # UNKNOWN: before the first measurement, nobody said
office[2025]    # None: somebody said there's no office
```

### Why `None` can't mean unknown

Either of these would be reason enough:

1. **`None` is already data.** "No office", "nobody logged in" and "no
   fault" are things you know. If traces read `None` as unknown, there
   would be no way left to say "known to be nothing".
2. **Python has already decided what `None` does, and that's wrong for
   unknown.** `bool(None)` is `False`, so `if door_open:` would treat
   "not known whether the door is open" as "closed". A value that isn't
   known is neither true nor false, so `bool(UNKNOWN)` raises.

Neither reason depends on how `default` is spelled: if every series
had to name its default, `None` would still be data, and still be
false.

`NaN` is ordinary for the same reasons. Arithmetic makes it (`0 / 0`,
`inf - inf`), so it's an answer, not a gap. numpy and pandas use it for
missing data because a float array can't hold anything else, but a
TimeSeries can hold any value. pandas itself added `pd.NA` for missing
data, a separate value whose truth value raises: the same answer.

### Where `UNKNOWN` comes from

Only from these, and never from `None` or `NaN` on their own:

1. **The default.** It's the value before the first measurement, and
   that usually isn't known, so `UNKNOWN` is the default for `default`.
   Give one when you know it: `default=0` for a count, or
   `default="off"` for a switch.
2. **A measurement.** That's how a gap is recorded:
   `TimeSeries({0: "on", 5: UNKNOWN, 8: "off"})` is offline from 5 to 8.
3. **An answer that depends on one.** `ts + 1` at a time where `ts` is
   `UNKNOWN`, a reduction asked to give `UNKNOWN` instead of raising, or
   a mean of no known time at all.

### What `UNKNOWN` does

| Where                                                  | What happens                                                                                                         |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| Time by time (`ts + 1`, `a < b`, `operation`, `merge`) | `UNKNOWN` wherever an input is, and your function isn't called                                                       |
| `&`, `\|`, `all`, `any`                                | `UNKNOWN` only if the answer depends on it: `False & UNKNOWN` is `False`                                             |
| Reductions (`mean`, `distribution`, ...)               | raise, and name the choices: `unknown="exclude"` or `unknown="propagate"`                                            |
| Comparing whole series (`==`, `equals`)                | `UNKNOWN` matches `UNKNOWN`: both series say "not known" there                                                       |
| The object itself                                      | `UNKNOWN == UNKNOWN`, it can be a dict key, and it pickles as itself; anything else, `bool` and `+` included, raises |

Time by time, the result can say where it's unknown, so operators carry
`UNKNOWN` through:

```python
on = TimeSeries({0: True, 5: UNKNOWN, 8: False})
on.to_bool()    # keeps UNKNOWN from 5 to 8 (and before 0)
on & True       # True, UNKNOWN, False
on & False      # False at all times: the answer doesn't depend on the unknown
```

A single value can't say which part of the time was unknown, so a
reduction raises instead, and says how to choose:

```
ValueError: mean() from 0 to 20: the value is UNKNOWN for a total of 3,
the first time from 5 to 8.
  To leave the unknown time out:      ts.mean(0, 20, unknown="exclude")
  To get UNKNOWN back instead:        ts.mean(0, 20, unknown="propagate")
  To see where the value is unknown:  ts.unknown_intervals(0, 20)
```

`merge` takes the same option. Its default is `"propagate"`, because
its result is a series; with `"exclude"`, the function gets only the
known values:

```python
TimeSeries.merge([a, b], operation=sum)                     # UNKNOWN where either is
TimeSeries.merge([a, b], operation=sum, unknown="exclude")  # the sum of the known ones
```

`a == b` and `a.equals(b)` ask whether two series say the same thing,
and two that both say "not known" at a time do. `a.eq(b)` compares the
values at each time, so it's `UNKNOWN` wherever either one is.

The object raises for anything but `==` and hashing, so that it can't
spread through code that doesn't expect it. It's traces' operations that carry it
through, not the object.

### `None` and `NaN`, exactly

They do what Python does with them:

- `None + 1` and `None < 1` raise a `TypeError`. `bool(None)` is
  `False`, so `to_bool` and `~` give `False` and `True` for it. In a
  distribution, time at `None` counts under `None`, like time at
  `"Main St"`.
- `NaN + 1` is `NaN`, so the mean of a series with `NaN` in it is
  `NaN`, and `NaN < 1` is `False`.
- Where traces asks whether two values are the same (`==`, `equals`,
  `eq`, `compact`, `replace`), `NaN` matches `NaN`. Two measurements of
  `NaN` say the same thing, even though `nan == nan` is `False`.
- `None` and `NaN` can't be times. Times have to be put in order, and a value
  that can be ordered can be compared with itself: `None <= None`
  raises, and `nan <= nan` is `False`. The same goes for `NaT`, complex
  numbers and anything else that can't be compared with itself, and
  for sets, which are only partly ordered. That also keeps `None` free
  for its job in `start` and `end`, where it means no limit.

### Data that marks unknown values its own way

Data from files, sensors or pandas often uses `None`, `NaN` or a number
like `-999` for "not known". Say what it means once, where it comes
in:

```python
ts = TimeSeries(readings).replace(None, UNKNOWN)
ts.replace(-999, UNKNOWN)   # or NaN, or any other value
ts.replace(UNKNOWN, 0)      # the other way: fill unknown time with 0
```

If you forget, the error says so:

```
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
  traces treats None as an ordinary value, not as unknown.
  If None means the value isn't known, replace it first:  ts.replace(None, traces.UNKNOWN)
```

The only operations that look for `UNKNOWN` are the ones that ask
about it: `is_known()` (a TimeSeries of `True`/`False`),
`unknown_intervals(start, end)`, and `replace`.

## 7. One option, one name, one meaning

Options belong to a kind of operation. To decide which ones a method
needs, compare it with other methods that answer the same kind of
question.

1. **Consistency.** Give the same choice the same name and meaning
   everywhere. For example, `compact=True` leaves out repeated values
   whether you're merging series or iterating over periods.
2. **Completeness.** Offer the same choices wherever they matter. If a
   method repeats a calculation, ask which options affect each answer.
   For example, `sample` is a series of lookups, so it takes the same
   `interpolate` option as `get`.
3. **Minimality.** For each option, give an example where changing it
   changes the answer in a way that makes sense for the method. A
   repeated measurement can appear in `iter_transitions(compact=False)`.
   It can never be a rising edge, so `rising_edges` has no `compact`
   option.

```python
ts = TimeSeries({0: 0, 10: 10})
ts.sample(5, 0, 10)                        # [(0, 0), (5, 0), (10, 10)]
ts.sample(5, 0, 10, interpolate="linear")  # [(0, 0), (5, 5.0), (10, 10)]
```

Each sample agrees with `ts.get(t, interpolate=...)` at that time.
The first call keeps both zeros because the caller asked for a sample
every five units of time. Dropping the second zero would leave a hole
in the grid.

| Option                         | Meaning                                                                                |
| ------------------------------ | -------------------------------------------------------------------------------------- |
| `start`, `end`                 | the time range, usually including `start` and excluding `end`                          |
| `include_start`, `include_end` | whether the instant at exactly `start` or `end` counts, where it can change the answer |
| `mask`                         | a series that selects the stretches of time where its value is truthy                  |
| `compact`                      | `True`: leave out measurements that only repeat the value before them                  |
| `unknown`                      | what to do with unknown values or time: `"raise"`, `"exclude"`, `"propagate"`          |
| `interpolate`                  | `"previous"` or `"linear"` (principle 9)                                               |
| `default`                      | the value before the first measurement                                                 |
| `tolerance`                    | how far apart two numbers can be and still count as the same                           |

A new method uses these names before inventing others.

## 8. A default follows the method's name, and otherwise keeps information

When a method could answer a question about either the record or the
function, it has an option for it (usually `compact`, principle 7).
Its default comes from:

1. **The method's name, when the name says.** A "transition" is a
   change, so `iter_transitions` reports only real changes by default.
   `compact=False` also reports measurements where the value stayed the
   same.
2. **Otherwise, the choice that keeps information.** You can always
   remove information later, but you can't get it back. So `merge` and
   `iterperiods` default to `compact=False`, and operators keep every
   measurement time.

```python
a = TimeSeries({0: 1, 5: 1, 10: 2})
b = TimeSeries({0: 0, 3: 0})

a + b                   # measurements at 0, 3, 5 and 10
a.sum(b, compact=True)  # measurements at 0 and 10
list(a.iter_transitions())                # the changes at 0 (from UNKNOWN) and 10
list(a.iter_transitions(compact=False))   # also the measurement at 5
```

The syntax shortcut, like `a + b`, does what the method does by
default. One result of this: a calculation can give the right values
with extra measurements. `(a + b) - b` has the same values as `a`, but
measurements at `b`'s times too, so `(a + b) - b == a` is `False`. To
compare the values of calculated series, use `equals`.

## 9. Interpolation is "previous", unless a call asks for "linear"

Everything in traces takes the value at a time to be the most recent
measured value. Linear interpolation, a straight line between
measurements, is an option on the methods that can answer it exactly:
`get`, `sample`, `mean` and `moving_average`. A distribution has no
exact answer for a straight line, so `distribution`, `bin` and
`distribution_by_*` only take steps.

```python
ts = TimeSeries({0: 0, 10: 10})
ts[5]                            # 0
ts.get(5, interpolate="linear")  # 5
ts.mean(0, 10, interpolate="linear")  # 5
```

It isn't a setting on the series, and operators and `ts[t]` never
interpolate linearly. Most calculations on straight lines don't give
straight lines (`a * b` gives curves), so a series that "is linear"
couldn't stay linear through them.

`compact` only knows "previous", so it can remove measurements that
linear interpolation needs. In `{0: 0, 1: 0, 2: 2}`, the measurement
at 1 repeats a value, but without it the value at 0.5 by linear
interpolation changes from 0 to 0.5. That's one more reason nothing
compacts unless asked to.

## Deciding a new method or a change

Ask in order:

1. Is it about the record or the function? Apply the test in
   principle 1, and put it in a group from the table.
2. Does Python call it on its own? Then it gives a plain answer about
   the record (principle 2).
3. Is it an operator? Then it works time by time, defaults included
   (principle 3).
4. Does it reduce the series to one value? Then it takes `start` and
   `end`, and raises when there's no answer over all time (principle 4).
5. Is there more than one reasonable meaning? Then it raises and the
   message names the choices (principle 5).
6. What does it do with `UNKNOWN`? Time by time it carries it through,
   reductions raise, and comparisons of series match it. `None` and
   `NaN` get no special treatment (principle 6).
7. Which choices does it share with similar methods? Use the same
   names and meanings, and give an example where each choice matters
   (principle 7).
8. Could it be about either the record or the function? Add the option
   and choose the default by principle 8.
9. Does it depend on values between measurements? Then "previous",
   with `interpolate="linear"` only where the answer is exact
   (principle 9).

## Changes from 0.7

These principles change some behaviour from 0.7.0, and from the
unreleased work in pull request #298:

- `bool(ts)` raises, so `if ts:` does too. Use `is_empty`, `all` or
  `any`.
- `ts[t]` before the first measurement is `UNKNOWN`, not `None`,
  unless a default is given.
- `None` is an ordinary value: `None + 1` raises instead of giving
  `None`, and the error suggests `ts.replace(None, UNKNOWN)`.
- `ignorant_sum` and `strict_sum` are replaced by
  `merge(..., operation=sum, unknown="exclude")` and
  `merge(..., operation=sum)`.
- `merge` defaults to `compact=False`.
- A reduction without `start` and `end` uses all time, not the first to
  the last measurement, so `ts.mean()` raises.
- A reduction over time where the value is unknown raises.
- `t in ts` checks for a measurement at time `t`.
- `< <= > >=` work time by time, and `eq`, `ne`, `lt`, `le`, `gt`, `ge`,
  `all`, `any`, `is_known`, `unknown_intervals`, `measured_span`,
  `shift`, `replace`, `map`, `iter_transitions`, `rising_edges` and
  `falling_edges` are new.
- `a == b` counts `NaN` as the same as `NaN`.
- `None`, complex numbers and sets can't be times.
- `bin` returns a plain `dict`, and takes the size of the bins as one
  argument (`"6 hours"`) or a list of their edges. Counts that don't
  divide the next larger unit evenly raise.
- `bin` gives the distribution in each bin, without `transform`.
- `include_start` and `include_end` on `iter_transitions`, the edges,
  `remove_points_from_interval`, `events_between`, `sample` and
  `moving_average`, and `include_end` on `all`, `any` and `equals`.
- `iter_merge_transitions` defaults to `compact=True`, like
  `iter_transitions`.
- Distributions give durations; `normalized=` is removed, and
  `.normalized()` gives fractions.
- `threshold`, `to_bool(invert=...)` and `n_points(normalized=...)` are
  removed, and `merge` takes `unknown` only with an `operation`.
- `moving_average` has no `pandas` option; it returns a list, like
  `sample`.
- `rebin` and `bin(smaller=...)` are removed: `bin` takes one pass over
  the data, so adding up smaller bins doesn't save much.
