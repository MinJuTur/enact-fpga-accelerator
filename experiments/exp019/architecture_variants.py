"""Bounded Phase 5 alternatives; Phase 4 classes remain unchanged."""
import numpy as np

from .integrated_kernel import capacity
from .interface_kernel import EMPTY, SLOT_BYTES, KeyKernel, partition
from .interface_output import HEADER, MAGIC


class DirtyLookup:
    """Keep a one-bit marker per 32 genes and clear only marked blocks."""

    def __init__(self, table):
        self.table = table
        self.bitmap = bytearray((len(table) + 255) // 256)
        self.bytes_written = 0
        self.bitmap_reads = 0
        self.bitmap_writes = len(self.bitmap)

    def __getitem__(self, gene):
        return self.table[gene]

    def __setitem__(self, gene, location):
        self.table[gene] = location
        block = gene // 32
        index, bit = divmod(block, 8)
        self.bitmap_reads += 1
        self.bitmap[index] |= 1 << bit
        self.bitmap_writes += 1

    def fill(self, location):
        if location != EMPTY:
            raise ValueError("Unexpected dense reset")
        self.bitmap_reads += len(self.bitmap)
        for index, bits in enumerate(self.bitmap):
            if not bits:
                continue
            for bit in range(8):
                if bits & (1 << bit):
                    first = (index * 8 + bit) * 32
                    view = self.table[first:first + 32]
                    view.fill(location)
                    self.bytes_written += view.nbytes
            self.bitmap[index] = 0
            self.bitmap_writes += 1


class DirtyKeyKernel(KeyKernel):
    def __init__(self, data, sideband, fraction, width, memory, policy, genes, *, row=None):
        base = capacity(memory)
        _, info = partition(memory, policy, genes, row_override=row)
        slots = (base.accumulator - info["lookup"] - info["control_add"] - info["row"] - 80) // SLOT_BYTES
        super().__init__(data, sideband, fraction, width, memory, policy, slots=slots, row=row)
        self.lookup = DirtyLookup(self.lookup)
        if len(self.lookup.bitmap) > 80:
            raise ValueError("Dirty lookup exceeds bitmap reservation")
        self.partition["bitmap_reserve"] = 80
        self.partition["unused"] -= 80
        self.stats["lookup_reset_bytes"] = self.partition["lookup"]

    def finalize(self, cell):
        before = self.lookup.bytes_written
        super().finalize(cell)
        self.stats["lookup_reset_bytes"] += self.lookup.bytes_written - before - self.partition["lookup"]

    def drain(self):
        super().drain()
        self.stats["bitmap_reads"] = self.lookup.bitmap_reads
        self.stats["bitmap_writes"] = self.lookup.bitmap_writes


def canonical_packed_order(data, shape, fraction, width):
    """Sort vectorized u64 coordinates while retaining the Phase 4 wire."""
    if len(data) < HEADER.size or width not in {4, 5, 8}:
        raise ValueError("Invalid key record size")
    magic, f, w, cells, genes, n = HEADER.unpack_from(data)
    if (magic, f, w, cells, genes) != (MAGIC, fraction, width, *shape):
        raise ValueError("Key stream shape or precision mismatch")
    if len(data) != HEADER.size + n * (8 + width) or any(data[10:16]) or any(data[40:64]):
        raise ValueError("Invalid key record length or padding")
    dtype = np.dtype([("cell", "<u4"), ("gene", "<u4"), ("state", "u1", (width,))])
    records = np.frombuffer(data, dtype=dtype, offset=HEADER.size)
    if np.any(records["cell"] >= cells) or np.any(records["gene"] >= genes):
        raise ValueError("Invalid key coordinate")
    key = (records["cell"].astype(np.uint64) << 32) | records["gene"]
    order = np.argsort(key)
    ordered = key[order]
    if np.any(ordered[1:] == ordered[:-1]):
        raise ValueError("Duplicate key output")
    row = (ordered >> 32).astype(np.int64)
    idx = ordered.astype(np.uint32)
    state = np.zeros((n, 8), dtype=np.uint8)
    state[:, :width] = records["state"][order]
    words = state.view("<u8").ravel()
    bits = fraction + 11
    values = words & ((1 << bits) - 1)
    if np.any(words >> (bits + 1)) or np.any(values == 0):
        raise ValueError("Invalid state padding or zero key")
    ptr = np.r_[0, np.bincount(row, minlength=cells).cumsum()]
    temp = sum(a.nbytes for a in (key, order, ordered, row, idx, state, values, ptr)) + n * width
    return dict(indptr=ptr, indices=idx, values=values, overflow=(words >> bits).astype(bool)), temp
