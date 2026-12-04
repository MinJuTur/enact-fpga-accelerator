"""Phase 2C Host candidates with the existing numeric and wire contracts."""
import numpy as np

from experiments.exp014.wire import EDGE


def prepare_edges_vectorized(work, schedule, fraction):
    if fraction not in (18, 23):
        raise ValueError("Unsupported edge precision")
    order = schedule.order
    # Advanced indexing supplies a private, writable work array.
    scaled = work.weights[order].astype(np.float64, copy=False)
    if not (scaled.min(initial=0.0) >= 0.0 and scaled.max(initial=0.0) <= 1.0):
        raise ValueError("weight outside [0, 1]")
    exact = scaled == 1.0
    scale = 1 << fraction
    scaled *= scale
    np.rint(scaled, out=scaled)
    unity = scaled == scale
    words = scaled.astype(np.uint32)
    del scaled
    words[unity] = 0
    np.logical_xor(unity, exact, out=unity)
    np.bitwise_or(words, np.uint32(1 << 24), out=words, where=exact)
    np.bitwise_or(words, np.uint32(2 << 24), out=words, where=unity)
    np.bitwise_or(words, np.uint32(4 << 24), out=words, where=schedule.last)
    edges = np.empty(len(order), EDGE)
    edges["bin"] = work.bins[order]
    edges["cell"] = work.cells[order]
    edges["word"] = words
    return edges


def canonicalize_product(matrix):
    """Canonicalize the CSR returned by aggregate(), which removes explicit zeros."""
    matrix.sort_indices()
    if not matrix.has_canonical_format:
        # Sorting preserves duplicates. Combining them can create explicit zeros.
        matrix.sum_duplicates()
        matrix.eliminate_zeros()
