"""Shared patch loader for ENACT weighted-by-area reproduction (float64)."""
import argparse
import json
import platform
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import scipy
from scipy import sparse
import shapely


def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--data-root', type=Path, required=True,
                   help='human_colorectal directory or extracted ENACT_sample directory')
    p.add_argument('--patch', default='patch_3_2')
    p.add_argument('--counts-npz', type=Path, help='CSR NPZ from extract_enact_patch.py')
    p.add_argument('--output', type=Path, help='Optional local JSON summary')
    return p


def load_patch(args):
    root, patch = args.data_root, args.patch
    chunks = root / 'paper_results' / 'chunks'
    def path(relative, flat):
        p = chunks / relative / f'{patch}.csv'
        return p if p.is_file() else root / f'{flat}_{patch}.csv'
    bins = pd.read_csv(path('bins_gdf', 'bins'), usecols=['index', 'array_row', 'array_col', 'geometry'])
    cells = pd.read_csv(path('cells_gdf', 'cells'), usecols=['id', 'geometry'])
    lookup = pd.read_csv(path('weighted_by_area/cell_ix_lookup', 'area_lookup'), index_col=0)
    ref = pd.read_csv(path('weighted_by_area/bin_to_cell_assign', 'area_assign'), index_col=0)
    if not bins['index'].is_unique or not cells.id.is_unique or not lookup.id.is_unique:
        raise ValueError('Duplicate bin or cell ID')
    if set(cells.id) != set(lookup.id) or not ref.index.is_unique or set(ref.index) != set(lookup.index):
        raise ValueError('Cell/reference index mismatch')
    cells = cells.set_index('id').loc[lookup.id].reset_index()
    ref = ref.loc[lookup.index]
    bg = shapely.from_wkt(bins.geometry.to_numpy())
    cg = shapely.from_wkt(cells.geometry.to_numpy())
    if not np.all(shapely.is_valid(bg)) or not np.all(shapely.is_valid(cg)):
        raise ValueError('Invalid polygon; investigate before reproducing')
    bi, ci = shapely.STRtree(cg).query(bg, predicate='intersects')
    degree = np.bincount(bi, minlength=len(bins))
    unique = degree[bi] == 1
    weights = np.ones(len(bi), dtype=np.float64)
    weights[~unique] = shapely.area(shapely.intersection(bg[bi[~unique]], cg[ci[~unique]])) / shapely.area(bg[bi[~unique]])
    for mask, col in [(unique, 'num_unique_bins'), (~unique, 'num_shared_bins')]:
        actual = np.bincount(ci[mask], minlength=len(cells))
        if not np.array_equal(actual, lookup[col].to_numpy()):
            raise ValueError(f'Geometry/ENACT lookup mismatch: {col}')
    npz = args.counts_npz or root / f'{patch}_raw_counts.npz'
    x, names = load_counts(npz, bins['index'])
    xr = select_reference_features(x, names, ref.columns)
    w = sparse.coo_matrix((weights, (ci, bi)), shape=(len(cells), len(bins))).tocsr()
    return x, xr, w, degree, bi, ci, weights, ref


def load_counts(npz, bin_ids):
    with np.load(npz, allow_pickle=False) as z:
        barcodes = pd.Index(z['barcodes'].astype(str))
        names = pd.Index(z['feature_names'].astype(str))
        if not barcodes.is_unique:
            raise ValueError('Ambiguous barcode')
        if set(barcodes) != set(bin_ids):
            raise ValueError('NPZ and geometry barcode sets differ')
        x = sparse.csr_matrix((z['data'], z['indices'], z['indptr']), shape=tuple(z['shape']))
        x.check_format(full_check=True)
        if (x.shape != (len(barcodes), len(names)) or
                not np.isfinite(x.data).all() or np.any(x.data < 0)):
            raise ValueError('Invalid count matrix')
        x = x[barcodes.get_indexer(bin_ids)].astype(np.float64)
    x.sum_duplicates()
    x.eliminate_zeros()
    return x, names


def select_reference_features(x, names, columns):
    duplicates = names[names.duplicated(keep=False)]
    if set(duplicates) & set(columns):
        raise ValueError('Ambiguous reference gene name')
    # Full matrix keeps distinct feature positions, even for repeated symbols.
    cols = names.get_indexer_for(columns)
    if np.any(cols < 0):
        raise ValueError('Reference gene not found in original features')
    return x[:, cols].tocsr()


def aggregate(w, x):
    y = (w @ x).tocsr()
    y.eliminate_zeros()
    return y


def report(args, metrics):
    try:
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        sha = None
    result = dict(patch=args.patch, git_commit=sha, python=platform.python_version(),
                  numpy=np.__version__, scipy=scipy.__version__, pandas=pd.__version__,
                  shapely=shapely.__version__, platform=platform.platform(), **metrics)
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    print(payload)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + '\n', encoding='utf-8')
