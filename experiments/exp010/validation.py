"""Input preparation and correctness checks for EXP-010."""
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
import shapely

from src.enact_data import load_counts, select_reference_features

from .assignment import assign, stage

ATOL = 1e-7


def input_paths(root, patch, counts):
    if not patch or Path(patch).name != patch or patch in {".", ".."}:
        raise ValueError("Expected a patch name")
    chunks = root / "paper_results" / "chunks"

    def csv(relative, flat):
        nested = chunks / relative / f"{patch}.csv"
        return nested if nested.is_file() else root / f"{flat}_{patch}.csv"

    return {
        "bins": csv("bins_gdf", "bins"),
        "cells": csv("cells_gdf", "cells"),
        "lookup": csv("weighted_by_area/cell_ix_lookup", "area_lookup"),
        "reference": csv("weighted_by_area/bin_to_cell_assign", "area_assign"),
        "counts": counts or root / f"{patch}_raw_counts.npz",
    }


def fingerprint(paths):
    result = {}
    for key, path in paths.items():
        with path.open("rb") as stream:
            result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def reference_features(paths):
    return pd.read_csv(paths["reference"], nrows=0, index_col=0).columns


def prepare(paths, features, timings):
    with stage(timings, "geometry_count_load"):
        bins = pd.read_csv(paths["bins"], dtype={"index": str})
        cells = pd.read_csv(paths["cells"], dtype={"id": str})
        for ids in (bins["index"], cells.id):
            if ids.isna().any() or not ids.is_unique:
                raise ValueError("Missing or duplicate geometry IDs")
        counts, names = load_counts(paths["counts"], bins["index"])
        if features is not None:
            counts = select_reference_features(counts, names, features)
            names = features
    return bins, cells, counts, names


def differences(actual, target):
    if actual.shape != target.shape:
        raise ValueError("Output shape mismatch")
    if not np.isfinite(actual.data).all() or not np.isfinite(target.data).all():
        raise ValueError("Nonfinite output")
    actual_nnz = actual.count_nonzero()
    target_nnz = target.count_nonzero()
    delta = abs(actual - target).data
    return {
        "shape": list(actual.shape),
        "actual_nnz": actual_nnz,
        "target_nnz": target_nnz,
        "actual_sum": float(actual.sum()),
        "target_sum": float(target.sum()),
        "max_abs_error": float(delta.max(initial=0)),
        "errors_above_atol": int(np.count_nonzero(delta > ATOL)),
    }


def edge_order(result):
    return np.lexsort((result.cells, result.bins))


def edge_counts(result, cell_count):
    return {
        label: np.bincount(result.cells[mask], minlength=cell_count)
        for label, mask in (("num_unique_bins", result.unique),
                            ("num_shared_bins", ~result.unique))
    }


def independent_output(bins, cells, counts):
    """Check scalar intersections from a cell-side spatial query.

    Accumulate directly into a dense vector per cell, using original feature
    positions throughout. The query orientation differs from the three adapters.
    """
    bg = shapely.from_wkt(bins.geometry.to_numpy())
    cg = shapely.from_wkt(cells.geometry.to_numpy())
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    degree = np.bincount(bi, minlength=len(bg))
    if not bi.size:
        return sparse.csr_matrix((len(cells), counts.shape[1]))
    divisor = bg[bi.min()].area
    order = np.lexsort((bi, ci))
    offsets = np.r_[0, np.cumsum(np.bincount(ci, minlength=len(cg)))]
    indptr = [0]
    indices = []
    data = []
    row = np.zeros(counts.shape[1], dtype=np.float64)
    for cell in range(len(cg)):
        row.fill(0)
        for bin_index in bi[order[offsets[cell]:offsets[cell + 1]]]:
            weight = (1.0 if degree[bin_index] == 1 else
                      cg[cell].intersection(bg[bin_index]).area / divisor)
            start, stop = counts.indptr[bin_index:bin_index + 2]
            row[counts.indices[start:stop]] += counts.data[start:stop] * weight
        nonzero = np.flatnonzero(row)
        indices.append(nonzero)
        data.append(row[nonzero])
        indptr.append(indptr[-1] + len(nonzero))
    return sparse.csr_matrix((np.concatenate(data), np.concatenate(indices), indptr),
                             shape=(len(cells), counts.shape[1]))


def reference_output(paths, cells, names, connected_cells):
    lookup = pd.read_csv(paths["lookup"], index_col=0, dtype={"id": str})
    reference = pd.read_csv(paths["reference"], index_col=0)
    cell_ids = pd.Index(cells.id)
    positions = cell_ids.get_indexer(lookup.id)
    if (not lookup.index.is_unique or not lookup.id.is_unique or
            lookup.id.isna().any() or np.any(positions < 0) or
            not reference.index.is_unique or set(lookup.index) != set(reference.index) or
            not names.equals(reference.columns)):
        raise ValueError("Cell or feature IDs do not match the reference")
    present = cell_ids.isin(lookup.id)
    if not present[connected_cells].all():
        raise ValueError("Reference omits cells with spatial connections")
    # ENACT groupby omits cells with no spatial edges. Align those rows
    # to the adapter's geometry order as structural zeros.
    entries = sparse.coo_matrix(reference.loc[lookup.index].to_numpy(dtype=np.float64))
    aligned = sparse.csr_matrix(
        (entries.data, (positions[entries.row], entries.col)),
        shape=(len(cells), len(names)),
    )
    aligned_lookup = lookup.set_index("id").reindex(cell_ids, fill_value=0)
    return aligned, aligned_lookup, int((~present).sum())


def validate(paths, mode):
    features = reference_features(paths) if mode == "reference" else None
    bins, cells, counts, names = prepare(paths, features, {})
    runs = {method: assign(method, bins, cells, counts, {}) for method in "ABC"}
    anchor = runs["A"]
    order_a = edge_order(anchor)
    area = anchor.bin_areas
    if not np.isfinite(area).all() or np.any(area <= 0):
        raise ValueError("Invalid bin area")
    target, lookup, reference_missing = (
        reference_output(paths, cells, names, anchor.cells) if mode == "reference"
        else (independent_output(bins, cells, counts), None, None)
    )
    comparisons = {}
    for method, run in runs.items():
        order = edge_order(run)
        for field in ("bins", "cells", "unique"):
            if not np.array_equal(getattr(anchor, field)[order_a], getattr(run, field)[order]):
                raise ValueError(f"{method}: {field} mismatch")
        weight_error = abs(anchor.weights[order_a] - run.weights[order]).max(initial=0)
        if weight_error > ATOL:
            raise ValueError(f"{method}: weight mismatch ({weight_error})")
        if lookup is not None:
            for label, values in edge_counts(run, len(cells)).items():
                if not np.array_equal(values, lookup[label].to_numpy()):
                    raise ValueError(f"{method}: lookup mismatch for {label}")
        comparisons[method] = {
            "max_weight_error_vs_a": float(weight_error),
            "area_evaluations": run.area_evaluations,
            "vs_a": differences(run.matrix, anchor.matrix),
            "vs_target": differences(run.matrix, target),
        }
    comparisons["B_vs_C"] = differences(runs["B"].matrix, runs["C"].matrix)
    shared = ~anchor.unique
    area_error = (float(np.ptp(area)) if area.size else 0.0)
    divisor = area[anchor.bins.min()] if anchor.bins.size else None
    per_bin_weight_error = (float(abs(anchor.weights[shared] -
                                      anchor.weights[shared] * divisor /
                                      area[anchor.bins[shared]]).max(initial=0))
                            if shared.any() else 0.0)
    passed = (comparisons["B_vs_C"]["errors_above_atol"] == 0 and
              all(comparisons[method][key]["errors_above_atol"] == 0
                  for method in "ABC"
                  for key in ("vs_a", "vs_target")))
    return {
        "passed": passed, "atol": ATOL, "gene_mode": mode,
        "unconnected_cells_omitted_by_reference": reference_missing,
        "edge_count": len(anchor.bins), "shared_edge_count": int(shared.sum()),
        "zero_weight_edges": int(np.count_nonzero(anchor.weights == 0)),
        "first_connected_bin_area": float(divisor) if divisor is not None else None,
        "max_bin_area_difference": area_error,
        "bin_areas_equal_within_atol": area_error <= ATOL,
        "max_weight_difference_vs_per_bin_denominator": per_bin_weight_error,
        "comparisons": comparisons,
    }
