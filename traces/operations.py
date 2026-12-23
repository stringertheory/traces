from functools import wraps

from .decorators import ignorant, strict


@ignorant
def ignorant_sum(*args, **kwargs):
    return sum(*args, **kwargs)


@strict
def strict_sum(*args, **kwargs):
    return sum(*args, **kwargs)


def unknown_if_none(func):
    """Make a function of two values return None if either one is None."""

    @wraps(func)
    def wrapper(x, y):
        if x is None or y is None:
            return None
        return func(x, y)

    return wrapper
