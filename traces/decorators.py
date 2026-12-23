from functools import wraps
from itertools import filterfalse


def _is_none(obj):
    return obj is None


def ignorant(func):
    @wraps(func)
    def wrapper(iterable, *args, **kwargs):
        filtered = filterfalse(_is_none, iterable)
        return func(filtered, *args, **kwargs)

    return wrapper


def strict(func):
    @wraps(func)
    def wrapper(iterable, *args, **kwargs):
        # look at a list, because checking would use up an iterator
        values = list(iterable)
        if any(_is_none(value) for value in values):
            return None
        return func(values, *args, **kwargs)

    return wrapper
