"""Host-only F18 output fixture using the existing CSR byte ledger."""
import struct

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp010.assignment import stage
from experiments.exp012.formats import FORMATS, Layout

# The ledger specifies header size, not the fields in it. This header is local.
HEADER = struct.Struct("<8sQQQ32x")
MAGIC = b"EX15CSR1"
F18 = Layout("F18")
BITS = F18.spec["accumulator_bits"]
MASK = (1 << BITS) - 1
SCALE = 1 << F18.fraction
assert HEADER.size == FORMATS["output"]["header_bytes"]


def pack_output(result, shape):
    cells, genes = shape
    ptr = np.asarray(result["indptr"], dtype="<u8")
    idx = np.asarray(result["indices"], dtype="<u4")
    values = np.asarray(result["values"], dtype="<u4")
    flags = np.asarray(result["overflow"], dtype="<u4")
    words = (values | (flags << BITS)).astype("<u4", copy=False)
    return b"".join((HEADER.pack(MAGIC, cells, genes, len(idx)), ptr.tobytes(),
                     idx.tobytes(), words.tobytes()))


def unpack_output(data, shape, timings):
    with stage(timings, "output_wire_parse"):
        if len(data) < HEADER.size:
            raise ValueError("Truncated CSR header")
        magic, cells, genes, nnz = HEADER.unpack_from(data)
        offset = HEADER.size + 8 * (cells + 1)
        if magic != MAGIC or (cells, genes) != shape or len(data) != offset + 8 * nnz:
            raise ValueError("CSR wire shape or length mismatch")
        ptr = np.frombuffer(data, "<u8", cells + 1, HEADER.size)
        idx = np.frombuffer(data, "<u4", nnz, offset)
        words = np.frombuffer(data, "<u4", nnz, offset + 4 * nnz)
    with stage(timings, "output_indices"):
        if (ptr[0] != 0 or ptr[-1] != nnz or np.any(ptr[1:] < ptr[:-1])
                or np.any(idx >= genes)):
            raise ValueError("Invalid CSR row pointer or gene index")
        dtype = np.int32 if max(cells, genes, nnz) <= np.iinfo(np.int32).max else np.int64
        ptr, idx = ptr.astype(dtype), idx.astype(dtype)
    with stage(timings, "output_values_and_flags"):
        q = words & MASK
        if np.any(words >> F18.state_bits) or np.any(q == 0):
            raise ValueError("Invalid F18 value word")
        overflow = (words >> BITS).astype(np.bool_)
        values = q.astype(np.float64)
        values /= SCALE
    with stage(timings, "output_csr"):
        matrix = csr_matrix((values, idx, ptr), shape=shape)
        if not matrix.has_canonical_format:
            raise ValueError("Noncanonical output CSR")
    return matrix, overflow

