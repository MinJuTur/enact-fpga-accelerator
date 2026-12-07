"""Unsigned fixed-point PE arithmetic for the sequential functional model."""
from dataclasses import dataclass
import math
from operator import index


def unsigned(value, bits):
    if isinstance(value, bool):
        raise ValueError("Expected an unsigned integer, not a flag")
    try:
        value = index(value)
    except TypeError as error:
        raise ValueError("Expected an unsigned integer") from error
    if not 0 <= value < 1 << bits:
        raise ValueError(f"Expected u{bits}")
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError("Expected bool flag")
    return value


@dataclass(frozen=True)
class Precision:
    fraction: int
    integer: int = 11

    def __post_init__(self):
        unsigned(self.fraction, 8)
        unsigned(self.integer, 8)
        if self.fraction not in (16, 18, 23) or self.integer not in (6, 11):
            raise ValueError("Expected F16/F18/F23 and I6/I11")

    @property
    def bits(self):
        return int(self.integer) + int(self.fraction)

    @property
    def maximum(self):
        return (1 << self.bits) - 1


@dataclass(frozen=True)
class Weight:
    q: int
    bypass: bool
    exact_unity: bool = False
    rounded_unity: bool = False


def quantize(weight, precision):
    weight = float(weight)
    if not math.isfinite(weight) or not 0 <= weight <= 1:
        raise ValueError("Expected finite weight in [0, 1]")
    scale = 1 << int(precision.fraction)
    q = round(weight * scale)
    bypass = q == scale
    return Weight(0 if bypass else q, bypass, weight == 1, bypass and weight != 1)


def product(count, q, bypass, precision):
    count = unsigned(count, 16)
    q = unsigned(q, precision.fraction)
    if flag(bypass):
        if q:
            raise ValueError("Bypass requires zero q payload")
        return count << int(precision.fraction)
    return count * q


def accumulate(state, contribution, precision):
    value, overflow = state
    total = unsigned(value, precision.bits) + unsigned(contribution, 16 + int(precision.fraction))
    flag(overflow)
    return min(total, precision.maximum), overflow or total > precision.maximum
