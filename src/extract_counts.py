"""Extract one patch from a local standard 10x H5, without loading the full count matrix."""
import argparse
from pathlib import Path

import h5py
import numpy as np
import pandas as pd


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-root', type=Path, required=True)
    p.add_argument('--patch', default='patch_3_2')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    root = args.data_root
    bins = pd.Index(pd.read_csv(root / 'paper_results/chunks/bins_gdf' / f'{args.patch}.csv', usecols=['index'])['index'])
    if not bins.is_unique:
        raise ValueError('Duplicate patch barcode')
    with h5py.File(root / 'input_files/filtered_feature_bc_matrix.h5', 'r') as h:
        m = h['matrix']
        barcodes = pd.Index(m['barcodes'].asstr()[:])
        if not barcodes.is_unique:
            raise ValueError('Duplicate H5 barcode')
        pos = barcodes.get_indexer(bins)
        if np.any(pos < 0):
            raise ValueError(f'{np.count_nonzero(pos < 0)} patch barcodes missing in H5')
        pos.sort()
        n_genes, n_bins = map(int, m['shape'][:])
        if n_bins != len(barcodes):
            raise ValueError('H5 shape mismatch')
        names = m['features/name'].asstr()[:].astype(str)
        ids = m['features/id'].asstr()[:].astype(str)
        types = m['features/feature_type'].asstr()[:].astype(str) if 'feature_type' in m['features'] else np.full(n_genes, 'unknown')
        ptr = m['indptr'][:].astype(np.int64)
        lengths = ptr[pos+1] - ptr[pos]
        outptr = np.concatenate(([0], np.cumsum(lengths, dtype=np.int64)))
        data = np.empty(outptr[-1], dtype=m['data'].dtype)
        indices = np.empty(outptr[-1], dtype=np.int32)
        start = 0
        while start < len(pos):
            end = min(start+10000, int(np.searchsorted(pos, pos[start]+50000)))
            lo, hi = ptr[pos[start]], ptr[pos[end-1]+1]
            d, ix = m['data'][lo:hi], m['indices'][lo:hi]
            for j in range(start, end):
                sl = slice(ptr[pos[j]]-lo, ptr[pos[j]+1]-lo)
                dst = slice(outptr[j], outptr[j+1])
                data[dst], indices[dst] = d[sl], ix[sl]
            start = end
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output, barcodes=barcodes[pos].to_numpy(dtype=str), data=data,
                        indices=indices, indptr=outptr, shape=np.array([len(pos), n_genes]),
                        feature_names=names, feature_ids=ids, feature_types=types)
    print(f'Extracted {len(pos)} bins, {len(data)} stored entries')


if __name__ == '__main__':
    main()
