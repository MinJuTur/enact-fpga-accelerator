"""Patch-level ENACT assignment adapters for EXP-010."""
from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter_ns

import anndata
import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import sparse
import shapely

from src.enact_data import aggregate


@dataclass
class Assignment:
    matrix: sparse.csr_matrix
    bins: np.ndarray
    cells: np.ndarray
    unique: np.ndarray
    weights: np.ndarray
    bin_areas: np.ndarray | None
    area_evaluations: int


@contextmanager
def stage(timings, name):
    start = perf_counter_ns()
    yield
    timings[name] = perf_counter_ns() - start


def decode(values, vectorized):
    geometry = (shapely.from_wkt(values.to_numpy()) if vectorized
                else values.map(shapely.from_wkt).to_numpy())
    if not (shapely.is_valid(geometry) & ~shapely.is_empty(geometry) &
            np.isin(shapely.get_type_id(geometry), [3, 6])).all():
        raise ValueError("Expected valid nonempty polygon or multipolygon geometries")
    return geometry


def assign(method, bins, cells, counts, timings, *, inspect_areas=True):
    if method not in {"A", "B", "C"}:
        raise ValueError(f"Unknown assignment method: {method}")
    vectorized = method == "C"
    if not vectorized:
        with stage(timings, "anndata_input"):
            adata = anndata.AnnData(
                counts, obs=pd.DataFrame(index=bins["index"]),
                var=pd.DataFrame(index=pd.RangeIndex(counts.shape[1]).astype(str)),
            )
    with stage(timings, "wkt_decode"):
        bg = decode(bins.geometry, vectorized)
        cg = decode(cells.geometry, vectorized)
        if not vectorized:
            left = gpd.GeoDataFrame(bins.drop(columns="geometry"), geometry=bg)
            right = gpd.GeoDataFrame(cells.drop(columns="geometry"), geometry=cg)
    with stage(timings, "spatial_join"):
        if vectorized:
            bi, ci = shapely.STRtree(cg).query(bg, predicate="intersects")
            unique = np.bincount(bi, minlength=len(bg))[bi] == 1
        else:
            joined = gpd.sjoin(left, right, how="left", predicate="intersects")
            joined = joined.loc[joined.index_right.notna()].copy()
            repeated = joined["index"].duplicated(keep=False)
            joined["unique_bin"] = ~repeated
            bi = joined.index.to_numpy(dtype=np.intp)
            ci = joined.index_right.to_numpy(dtype=np.intp)
            unique = joined.unique_bin.to_numpy()
    if not vectorized:
        with stage(timings, "anndata_expansion"):
            expanded = adata[bi].copy()
            expanded.obs["id"] = joined.id.to_numpy()
            filtered = adata[bi[unique]].copy()
            filtered.obs["id"] = joined.loc[unique, "id"].to_numpy()
            original_join = joined.copy()

    with stage(timings, "area_weight"):
        # Left join traverses bin rows in input order. STRtree edge ordering
        # within a bin is immaterial to the choice of denominator.
        selected = np.ones(len(bi), dtype=bool) if method == "A" else ~unique
        weights = np.ones(len(bi), dtype=np.float64)
        if bi.size:
            denominator = bg[bi.min() if vectorized else bi[0]].area
            if not np.isfinite(denominator) or denominator <= 0:
                raise ValueError("Invalid first connected bin area")
            if vectorized:
                areas = shapely.area(shapely.intersection(bg[bi[selected]], cg[ci[selected]]))
            else:
                edges = joined.loc[selected]
                areas = edges.apply(
                    lambda row: row.geometry.intersection(
                        right.at[row.index_right, "geometry"]
                    ).area,
                    axis=1,
                ).to_numpy() if len(edges) else np.empty(0)
            weights[selected] = areas / denominator
            if not np.isfinite(weights).all():
                raise ValueError("Nonfinite edge weight")
            weights[unique] = 1.0
        if not vectorized:
            joined["weight"] = weights
            expanded.obs["weight"] = joined.weight.tolist()

    shape = (len(cells), len(bins))
    if vectorized:
        with stage(timings, "w_build"):
            w = sparse.coo_matrix((weights, (ci, bi)), shape=shape).tocsr()
        with stage(timings, "spmm"):
            matrix = aggregate(w, counts)
    else:
        with stage(timings, "sparse_multiply"):
            expanded.X = expanded.X.multiply(expanded.obs.weight.to_numpy()[:, None]).tocsr()
        with stage(timings, "groupby_accumulation"):
            groups = expanded.obs.groupby("id", sort=True).indices
            sums = sparse.lil_matrix((len(groups), counts.shape[1]), dtype=np.float64)
            for row, positions in enumerate(groups.values()):
                sums[row] = expanded.X[positions].sum(axis=0)
            group_ids = pd.Index(groups.keys(), dtype=str)
            cell_adata = anndata.AnnData(
                sums.tocsr(), obs=pd.DataFrame({"id": group_ids}, index=group_ids),
                var=expanded.var,
            )
        with stage(timings, "output_alignment"):
            positions = pd.Index(cells.id).get_indexer(group_ids)
            entries = cell_adata.X.tocoo()
            matrix = sparse.csr_matrix(
                (entries.data, (positions[entries.row], entries.col)),
                shape=(len(cells), counts.shape[1]),
            )
            matrix.eliminate_zeros()
        del expanded, filtered, original_join

    return Assignment(matrix, bi, ci, unique, weights, shapely.area(bg) if inspect_areas else None, int(selected.sum()))
