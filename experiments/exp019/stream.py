"""Compact contribution preparation and independent integer reference."""
from dataclasses import dataclass
from hashlib import sha256
from random import Random

import numpy as np

from .input_audit import product
from .reference import coefficient


def array_digest(array, dtype=None):
    data = np.ascontiguousarray(array, dtype=dtype)
    return sha256(memoryview(data)).hexdigest()


@dataclass
class Stream:
    cell: np.ndarray
    bin: np.ndarray
    gene: np.ndarray
    count: np.ndarray
    edge: np.ndarray
    keys: np.ndarray
    key_codes: np.ndarray


def from_edges(edges, x):
    order = np.lexsort((edges.bins, edges.cells))
    lengths = np.diff(x.indptr)[edges.bins[order]].astype(np.int64)
    edge = np.repeat(order.astype(np.uint32), lengths)
    cell = edges.cells[edge].astype(np.uint32)
    bin_ = edges.bins[edge].astype(np.uint32)
    offset = np.arange(len(edge)) - np.repeat(lengths.cumsum() - lengths, lengths)
    location = x.indptr[bin_] + offset
    gene, count = x.indices[location].astype(np.uint32), x.data[location].astype(np.uint16)
    codes = cell.astype(np.uint64) * x.shape[1] + gene
    key_codes, keys = np.unique(codes, return_inverse=True)
    return Stream(cell, bin_, gene, count, edge, keys.astype(np.uint32), key_codes)


def from_rows(rows, genes):
    cell, bin_, gene, count = (np.array([row[i] for row in rows], dtype)
                              for i, dtype in enumerate(("uint32", "uint32", "uint32", "uint16")))
    codes, keys = np.unique(cell.astype(np.uint64) * genes + gene, return_inverse=True)
    return Stream(cell, bin_, gene, count, np.arange(len(rows), dtype=np.uint32),
                  keys.astype(np.uint32), codes)


def permutation(data, name, seed):
    if name == "cell":
        order = np.lexsort((data.gene, data.bin, data.cell))
    elif name == "reverse":
        order = np.lexsort((data.gene, data.bin, data.cell))[::-1]
    elif name == "bin":
        order = np.lexsort((data.gene, data.cell, data.bin))
    elif name == "gene":
        order = np.lexsort((data.bin, data.cell, data.gene))
    elif name == "random":
        order = np.arange(len(data.keys), dtype=np.uint32)
        Random(seed).shuffle(order)
    else:
        raise ValueError(f"Unknown ordering {name}")
    return order.astype(np.uint32, copy=False)


def mark_and_verify(keys, order, key_count):
    size = len(keys)
    if len(order) != size or (size and order.max() >= size):
        raise ValueError("Invalid permutation bounds")
    if size and np.any(np.bincount(order, minlength=size) != 1):
        raise ValueError("Repeated or omitted contribution")
    ordered_keys = keys[order]
    positions = np.arange(size, dtype=np.int32)
    final = np.full(key_count, -1, dtype=np.int32)
    np.maximum.at(final, ordered_keys, positions)
    last = (final[ordered_keys] == positions).astype(np.uint8)
    if check_last(ordered_keys, last, key_count):
        raise ValueError("Invalid final occurrence marks")
    return last


def check_last(ordered_keys, last, key_count):
    # The independent check finds each key's FIRST position in reversed order.
    reverse = np.full(key_count, len(last), dtype=np.int32)
    positions = np.arange(len(last), dtype=np.int32)
    np.minimum.at(reverse, ordered_keys[::-1], positions)
    incorrect = last[::-1] != (reverse[ordered_keys[::-1]] == positions)
    return int(incorrect.sum()) if incorrect.any() or int(last.sum()) == key_count else -1


def exact_sums(edges, x, data, fraction, cell_count):
    # Even putting every contribution into one key cannot overflow int64.
    if len(data.keys) * int(x.data.max(initial=0)) * 2**fraction >= 2**63:
        raise ValueError("Conservative bound exceeds int64")
    x64 = x.astype(np.int64)
    q = np.fromiter((coefficient(w, fraction) for w in edges.weights), dtype=np.int64)
    matrix = product(edges, q, x64, cell_count)
    codes = np.repeat(np.arange(cell_count, dtype=np.uint64), np.diff(matrix.indptr))
    codes *= x.shape[1]
    codes += matrix.indices.astype(np.uint64)
    positions = np.searchsorted(data.key_codes, codes)
    if (np.any(positions >= len(data.key_codes)) or
            not np.array_equal(data.key_codes[positions], codes)):
        raise ValueError("Independent CSR has unexpected keys")
    sums = np.zeros(len(data.key_codes), dtype=np.uint64)
    sums[positions] = matrix.data
    return sums, matrix


def cap_sums(sums, bits):
    flag = np.uint64(1 << bits)
    cap = flag - np.uint64(1)
    return np.minimum(sums, cap) | np.where(sums > cap, flag, np.uint64(0))
