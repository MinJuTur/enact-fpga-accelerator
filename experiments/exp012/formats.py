"""Logical record layouts and the candidate arithmetic policies."""
from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import struct

import numpy as np


CONFIG = json.loads(Path(__file__).with_name("formats.json").read_text(encoding="utf-8"))
FORMATS = CONFIG["formats"]
CAPACITY = CONFIG["capacity"]


def rounded_bytes(bits):
    return (bits + 7) // 8


def align8(size):
    return (size + 7) // 8 * 8


@dataclass(frozen=True)
class Weight:
    q: int | float
    exact: bool
    rounded: bool
    original_zero: bool

    @property
    def active(self):
        return bool(self.q or self.exact or self.rounded)


@dataclass(frozen=True)
class Layout:
    mode: str = "F18"
    aligned_x: bool = False
    aligned_edges: bool = False

    def __post_init__(self):
        if self.mode not in FORMATS["value_modes"]:
            raise ValueError("Unknown value format")

    @property
    def spec(self):
        return FORMATS["value_modes"][self.mode]

    @property
    def fraction(self):
        return self.spec.get("fraction_bits")

    @property
    def value_bytes(self):
        return self.spec["external_value_bytes"]

    @property
    def state_bits(self):
        return self.spec["accumulator_bits"] + self.spec["overflow_bits"]

    @property
    def x_bytes(self):
        key = "aligned_entry_bytes" if self.aligned_x else "packed_entry_bytes"
        return FORMATS["x"][key]

    @property
    def edge_bytes(self):
        key = "aligned_edge_bytes" if self.aligned_edges or self.fraction is None else "fixed_packed_edge_bytes"
        return FORMATS["schedule"][key]

    def row_payload(self, n):
        return n * self.value_bytes

    def row_metadata(self, n):
        return FORMATS["spill"]["row_header_bytes"] + 4*n + (4*(n % 2) if self.mode == "F23" else 0)

    def accumulator(self, n):
        return CAPACITY["accumulator_row_descriptor_bytes"] + rounded_bytes(n * (32 + self.state_bits))

    def pe_width(self, usable_accumulator_bytes):
        bits = 32 + self.state_bits
        slots = max(0, (usable_accumulator_bytes - CAPACITY["accumulator_row_descriptor_bytes"]) * 8 // bits)
        addr = max(1, (max(1, slots) - 1).bit_length())
        return {"logical_slots": slots, "address_bits": addr,
                "word_bits": 16 + self.spec.get("weight_bits", self.fraction) + 4 + addr}

    def encode(self, weight):
        weight = float(weight)
        if not math.isfinite(weight) or not 0 <= weight <= 1:
            raise ValueError("weight outside [0, 1]")
        exact = weight == 1
        if exact:
            return Weight(0, True, False, False)
        if self.fraction is None:
            return Weight(float(np.float32(weight)), False, False, weight == 0)
        scale = 1 << self.fraction
        q = round(weight * scale)
        return Weight(0 if q == scale else q, False, q == scale, weight == 0)

    def product(self, count, weight):
        if not 0 <= count <= 65535 or int(count) != count:
            raise ValueError("count outside u16")
        if self.fraction is None:
            return float(np.float32(count * (1 if weight.exact else weight.q)))
        return int(count) * ((1 << self.fraction) if weight.exact or weight.rounded else weight.q)

    def accumulate(self, state, contribution):
        value, overflow = state
        if self.fraction is None:
            return float(np.float32(value + contribution)), False
        limit = (1 << self.spec["accumulator_bits"]) - 1
        value += contribution
        return min(value, limit), overflow or value > limit

    def pack(self, state):
        value, overflow = state
        if self.fraction is None:
            return struct.pack("<f", value)
        word = value | (int(overflow) << self.spec["accumulator_bits"])
        return word.to_bytes(self.value_bytes, "little")

    def unpack(self, raw):
        if len(raw) != self.value_bytes:
            raise ValueError("incorrect packed value width")
        if self.fraction is None:
            return struct.unpack("<f", raw)[0], False
        bits = self.spec["accumulator_bits"]
        word = int.from_bytes(raw, "little")
        if word >> self.state_bits:
            raise ValueError("nonzero reserved value bits")
        return word & ((1 << bits) - 1), bool(word >> bits)


@dataclass(frozen=True)
class Capacity:
    total: int
    cache: int
    accumulator: int
    staging: int | None = None
    fifo: int = 0
    io: int = 0
    control: int = 0
    pe: int = 0

    def __post_init__(self):
        if (self.accumulator <= 0 or min(self.cache, self.staging or 0, self.fifo, self.io, self.control, self.pe) < 0
                or self.cache + self.accumulator + self.reserve != self.total):
            raise ValueError("Invalid capacity partition")
        if self.staging is not None and (self.fifo < 16 or self.io < 16 or self.control < 128 or self.pe < 16):
            raise ValueError("Reserve cannot hold one transfer and required controller state")

    @property
    def reserve(self):
        return (self.staging or 0) + self.fifo + self.io + self.control + self.pe

    @classmethod
    def partition(cls, total, fraction, *, metadata, staging=None, fifo=None):
        reserve = CAPACITY["fixed_reserve_bytes"]
        fixed = (reserve["current_bin_staging"] if staging is None else staging,
                 reserve["output_fifo"] if fifo is None else fifo,
                 reserve["io_scratch"], reserve["control_address_last"], reserve["pe_pack_scratch"]) if metadata else ()
        ratio = Fraction(fraction)
        if not 0 <= ratio < 1:
            raise ValueError("Invalid cache fraction")
        usable = total - sum(fixed)
        cache = int(usable * ratio)
        return cls(total, cache, usable - cache, *fixed)


def direct_eligible(policy, *, ordered=False, reserved=False, exact_offsets=False,
                    compatible_layout=False, unique_final_version=False):
    """Check B3 ordered CSR prerequisites or the inactive direct-if-proven proposal."""
    if policy == "ordered_direct_csr":
        return ordered and reserved
    if policy == "direct_if_proven":
        return exact_offsets and compatible_layout and unique_final_version and reserved
    raise ValueError("Not a direct finalization policy")
