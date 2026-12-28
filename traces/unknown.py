"""`UNKNOWN`, the value of a time series at a time when it isn't known."""

_BOOL_MESSAGE = (
    "UNKNOWN is neither true nor false.\n"
    "  To check for it:  value is UNKNOWN\n"
    "  To choose what an unknown value counts as, give the series a "
    "default, or use ts.is_known()"
)


class Unknown:
    """The type of `UNKNOWN`. There is only one of these.

    It equals itself, can be a dict key and survives copying and pickling.
    Anything else raises: `bool(UNKNOWN)`, `UNKNOWN + 1`, `UNKNOWN < 1`. The
    operations of traces carry it through instead, so that it never
    reaches code that doesn't expect it.
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self):
        return "UNKNOWN"

    def __bool__(self):
        raise TypeError(_BOOL_MESSAGE)

    def __reduce__(self):
        return "UNKNOWN"

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


UNKNOWN = Unknown()
