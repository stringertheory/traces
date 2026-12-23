"""This module is derived from the `infinity` package (at
https://pypi.org/project/infinity/ or
https://github.com/kvesteri/infinity), which is licensed under the BSD
3-Clause "New" or "Revised" License:

Copyright (c) 2014, Konsta Vesterinen
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice, this
  list of conditions and the following disclaimer in the documentation and/or
  other materials provided with the distribution.

* Neither the name of the {organization} nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""

import datetime
import numbers


def _is_nan(value):
    return bool(value != value)


def _is_refused(value):
    """Whether arithmetic with infinity has no result: for NaN, and for
    anything that isn't a number, time or duration.

    """
    supported = numbers.Number, Infinity, datetime.date, datetime.timedelta
    return not isinstance(value, supported) or _is_nan(value)


def _from_float(value):
    """Turn a float into an Infinity if it's infinite. Refuse NaN."""
    if _is_nan(value):
        return NotImplemented
    if value in (float("inf"), float("-inf")):
        return Infinity(value > 0)
    return value


class Infinity:
    def __init__(self, positive=True):
        self.positive = positive

    def __neg__(self):
        return Infinity(not self.positive)

    def __eq__(self, other):
        return (
            (
                isinstance(other, self.__class__)
                and other.positive == self.positive
            )
            or (self.positive and other == float("inf"))
            or (not self.positive and other == float("-inf"))
        )

    def __ne__(self, other):
        return not (self == other)

    def __gt__(self, other):
        return self.positive and self != other and not _is_nan(other)

    def __ge__(self, other):
        return (self.positive or self == other) and not _is_nan(other)

    def __lt__(self, other):
        return not self.positive and self != other and not _is_nan(other)

    def __le__(self, other):
        return (not self.positive or self == other) and not _is_nan(other)

    def __bool__(self):
        return True

    def __nonzero__(self):
        return True

    def __str__(self):
        return "%sinf" % ("" if self.positive else "-")

    def __float__(self):
        return float(str(self))

    def __add__(self, other):
        if _is_refused(other) or other == -self:
            return NotImplemented
        return self

    __radd__ = __add__

    def __sub__(self, other):
        if _is_refused(other) or other == self:
            return NotImplemented
        return self

    def __rsub__(self, other):
        if _is_refused(other) or other == self:
            return NotImplemented
        return -self

    def timetuple(self):
        return ()

    def __abs__(self):
        return self.__class__()

    def __pos__(self):
        return self

    def __truediv__(self, other):
        if _is_refused(other) or is_infinite(other):
            return NotImplemented
        if other == 0:
            msg = "division by zero"
            raise ZeroDivisionError(msg)
        return Infinity(self.positive == (other > 0))

    # a finite step never reaches the end, so rounding down changes nothing
    __floordiv__ = __truediv__

    def __rtruediv__(self, other):
        if _is_refused(other) or is_infinite(other):
            return NotImplemented
        return 0

    def __rfloordiv__(self, other):
        if _is_refused(other) or is_infinite(other):
            return NotImplemented
        # a quotient just below zero rounds down to -1
        return 0 if other == 0 or self.positive == (other > 0) else -1

    def __rmod__(self, other):
        if _is_refused(other) or is_infinite(other):
            return NotImplemented
        # consistent with the division above
        return self if self.__rfloordiv__(other) else other

    __div__ = __truediv__
    __rdiv__ = __rtruediv__

    def __repr__(self):
        return str(self)

    def __mul__(self, other):
        if _is_refused(other) or other == 0:
            return NotImplemented
        return Infinity(self.positive == (other > 0))

    __rmul__ = __mul__

    def __pow__(self, other):
        if _is_refused(other):
            return NotImplemented
        return _from_float(float(self) ** float(other))

    def __rpow__(self, other):
        if _is_refused(other):
            return NotImplemented
        return _from_float(float(other) ** float(self))

    def __hash__(self):
        # equal objects need equal hashes, and inf == float("inf")
        return hash(float(self))


inf = Infinity()


def is_infinite(value):
    return value == inf or value == -inf
