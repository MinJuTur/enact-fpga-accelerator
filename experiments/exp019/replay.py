"""Native sequential functional replay and per-key validation."""
import ctypes
from pathlib import Path
import subprocess

import numpy as np


STAT_NAMES = ("allocations", "releases", "reuses", "peak_resident", "peak_pending",
              "peak_spilled", "spills", "reloads", "physical_slots", "event_hash",
              "error_position", "remaining_resident", "remaining_spill", "completed")


def compile_kernel(compiler, output):
    source = Path(__file__).with_name("replay_kernel.cpp")
    subprocess.run([compiler, "-std=c++17", "-O3", "-Wall", "-Wextra", "-shared",
                    "-static", str(source), "-o", str(output)],
                   check=True)


class Replay:
    def __init__(self, path):
        self.library = ctypes.CDLL(str(path.resolve()))
        self.kernel = self.library.replay
        pointers = [np.ctypeslib.ndpointer(dtype=dtype, ndim=1, flags="C_CONTIGUOUS")
                    for dtype in ("uint32", "uint16", "uint32", "uint32", "uint8")]
        self.kernel.argtypes = pointers + [ctypes.c_uint32] * 5 + [
            np.ctypeslib.ndpointer(dtype=dtype, ndim=1, flags="C_CONTIGUOUS")
            for dtype in ("uint64", "uint32", "uint64")]
        self.kernel.restype = ctypes.c_int

    def run(self, keys, counts, q, order, last, key_count, fraction, integer, capacity):
        size = len(keys)
        if (any(len(x) != size for x in (counts, q, order, last)) or size >= 2**32
                or not 0 <= key_count < 2**31 or not 0 <= capacity < 2**32
                or fraction not in (16, 18, 23) or integer not in (6, 11)
                or (size and (keys.max() >= key_count or order.max() >= size or
                              q.max() > 1 << fraction or last.max() > 1))):
            raise ValueError("Invalid replay inputs")
        output = np.full(key_count, np.iinfo(np.uint64).max, dtype=np.uint64)
        emitted = np.empty(key_count, dtype=np.uint32)
        stats = np.zeros(len(STAT_NAMES), dtype=np.uint64)
        code = self.kernel(keys, counts, q, order, last, size, key_count, capacity, fraction,
                           fraction + integer, output, emitted, stats)
        metrics = dict(zip(STAT_NAMES, map(int, stats)))
        if code:
            raise ValueError(f"Replay error {code}: {metrics}")
        return output, emitted, metrics
