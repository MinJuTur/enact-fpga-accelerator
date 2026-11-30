"""Extract one patch from a local standard 10x H5 without loading all counts."""
import argparse
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from scipy import sparse


class CountSource:
    """Share H5 metadata and read patch counts in bounded consecutive slices."""

    def __init__(self, matrix):
        self.matrix = matrix
        self.barcodes = pd.Index(matrix['barcodes'].asstr()[:])
        self.feature_count, bin_count = map(int, matrix['shape'][:])
        self.names = pd.Index(matrix['features/name'].asstr()[:])
        self.ids = pd.Index(matrix['features/id'].asstr()[:])
        self.ptr = matrix['indptr'][:].astype(np.int64)
        if not self.barcodes.is_unique:
            raise ValueError('Duplicate H5 barcode')
        if (bin_count != len(self.barcodes) or len(self.ptr) != bin_count + 1
                or len(self.names) != self.feature_count or len(self.ids) != self.feature_count
                or self.ptr[0] != 0 or self.ptr[-1] != len(matrix['data'])
                or len(matrix['data']) != len(matrix['indices'])
                or np.any(self.ptr[1:] < self.ptr[:-1])):
            raise ValueError('H5 shape or sparse pointer mismatch')

    def positions(self, bins):
        if not bins.is_unique or bins.hasnans:
            raise ValueError('Missing or duplicate patch barcode')
        pos = self.barcodes.get_indexer(bins)
        if np.any(pos < 0):
            raise ValueError(f'{np.count_nonzero(pos < 0)} patch barcodes missing in H5')
        return pos

    def read_sorted(self, pos):
        lengths = self.ptr[pos + 1] - self.ptr[pos]
        outptr = np.concatenate(([0], np.cumsum(lengths, dtype=np.int64)))
        data = np.empty(outptr[-1], dtype=self.matrix['data'].dtype)
        indices = np.empty(outptr[-1], dtype=self.matrix['indices'].dtype)
        start = 0
        while start < len(pos):
            end = min(start + 10_000, int(np.searchsorted(pos, pos[start] + 50_000)))
            lo, hi = self.ptr[pos[start]], self.ptr[pos[end - 1] + 1]
            d, ix = self.matrix['data'][lo:hi], self.matrix['indices'][lo:hi]
            for j in range(start, end):
                sl = slice(self.ptr[pos[j]] - lo, self.ptr[pos[j] + 1] - lo)
                dst = slice(outptr[j], outptr[j + 1])
                data[dst], indices[dst] = d[sl], ix[sl]
            start = end
        if np.any((indices < 0) | (indices >= self.feature_count)):
            raise ValueError('H5 count index out of bounds')
        return data, indices, outptr

    def read_patch(self, bins):
        pos = self.positions(bins)
        order = pos.argsort()
        data, indices, ptr = self.read_sorted(pos[order])
        return sparse.csr_matrix(
            (data, indices, ptr), shape=(len(pos), self.feature_count),
        )[order.argsort()]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-root', type=Path, required=True)
    p.add_argument('--patch', default='patch_3_2')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    root = args.data_root
    bins = pd.Index(pd.read_csv(root / 'paper_results/chunks/bins_gdf' / f'{args.patch}.csv',
                                usecols=['index'], dtype={'index': str})['index'])
    with h5py.File(root / 'input_files/filtered_feature_bc_matrix.h5', 'r') as h:
        matrix = h['matrix']
        source = CountSource(matrix)
        pos = np.sort(source.positions(bins))
        data, indices, ptr = source.read_sorted(pos)
        types = (matrix['features/feature_type'].asstr()[:].astype(str)
                 if 'feature_type' in matrix['features'] else np.full(source.feature_count, 'unknown'))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output, barcodes=source.barcodes[pos].to_numpy(dtype=str), data=data,
                        indices=indices.astype(np.int32), indptr=ptr,
                        shape=np.array([len(pos), source.feature_count]),
                        feature_names=source.names.to_numpy(dtype=str),
                        feature_ids=source.ids.to_numpy(dtype=str), feature_types=types)
    print(f'Extracted {len(pos)} bins, {len(data)} stored entries')


if __name__ == '__main__':
    main()
