"""Logical sparse payload model, not FPGA timing or energy."""
from collections import OrderedDict
import numpy as np
import pandas as pd


def coordinates(args):
    root = args.data_root
    path = root / 'paper_results/chunks/bins_gdf' / f'{args.patch}.csv'
    if not path.is_file():
        path = root / f'bins_{args.patch}.csv'
    return pd.read_csv(path, usecols=['array_row', 'array_col'])[['array_row', 'array_col']].to_numpy(dtype=np.int64)


def edge_order(bi, ci, xy, mode, tile=32):
    r, c = xy[bi].T
    if mode == 'cell':
        return np.lexsort((bi, c, r, ci))
    if mode == 'row':
        return np.lexsort((ci, bi, c, r))
    if mode == 'tile':
        if tile <= 0:
            raise ValueError('tile must be positive')
        r0, c0 = xy.min(axis=0)
        return np.lexsort((ci, bi, c, r, (c-c0) // tile, (r-r0) // tile))
    raise ValueError(mode)


def peak_active(x, bi, ci, order, n_cells):
    remaining = np.bincount(ci, minlength=n_cells)
    active = {}
    size = peak = peak_cells = 0
    for e in order:
        b, c = int(bi[e]), int(ci[e])
        row = active.setdefault(c, set())
        before = len(row)
        row.update(x.indices[x.indptr[b]:x.indptr[b+1]].tolist())
        size += len(row) - before
        peak = max(peak, size)
        peak_cells = max(peak_cells, len(active))
        remaining[c] -= 1
        if remaining[c] == 0:
            size -= len(active.pop(c))
    assert not active and size == 0 and not remaining.any()
    return dict(peak_entries=peak, peak_bytes=8*peak, peak_cells=peak_cells)


def traffic(x, bi, ci, order, budget, cache_bytes=0, finish=False):
    """LRU whole-cell partial rows, optional LRU input rows; payload only.

    Excludes mapping, pointers, weights, DMA alignment, metadata and controller
    overhead. Rejects oversized rows. finish=True frees completed cells early.
    """
    cap = (budget-cache_bytes)//8
    input_cap = cache_bytes//8
    if cap <= 0 or cache_bytes < 0:
        raise ValueError('Invalid memory budget')
    resident, cached, spilled = OrderedDict(), OrderedDict(), {}
    size = cache_size = reads = partial_read = partial_write = final_write = 0
    lengths = np.diff(x.indptr)
    remaining = np.bincount(ci)
    prev = -1
    for e in order:
        b, c = int(bi[e]), int(ci[e])
        n = int(lengths[b])
        if b != prev:
            if b in cached:
                cached.move_to_end(b)
            else:
                reads += n
                if input_cap and 0 < n <= input_cap:
                    while cache_size+n > input_cap:
                        _, count = cached.popitem(last=False)
                        cache_size -= count
                    cached[b] = n
                    cache_size += n
        prev = b
        if n:
            if c in resident:
                row = resident.pop(c)
                size -= len(row)
            elif c in spilled:
                row = spilled.pop(c)
                partial_read += len(row)
            else:
                row = set()
            row.update(x.indices[x.indptr[b]:x.indptr[b+1]].tolist())
            if len(row) > cap:
                raise ValueError(f'Cell {c} row requires {8*len(row)} B, budget {cap*8} B')
            while size+len(row) > cap:
                k, old = resident.popitem(last=False)
                size -= len(old)
                partial_write += len(old)
                spilled[k] = old
            resident[c] = row
            size += len(row)
        remaining[c] -= 1
        if finish and remaining[c] == 0:
            if c in resident:
                row = resident.pop(c)
                size -= len(row)
                final_write += len(row)
            elif c in spilled:
                row = spilled.pop(c)
                partial_write -= len(row)
                final_write += len(row)
    final_write += sum(map(len, resident.values()))
    for row in spilled.values():
        partial_write -= len(row)
        final_write += len(row)
    assert not remaining.any()
    return {k:8*v for k,v in dict(input_read=reads,partial_read=partial_read,
                 partial_write=partial_write,final_write=final_write,
                 total=reads+partial_read+partial_write+final_write).items()}
