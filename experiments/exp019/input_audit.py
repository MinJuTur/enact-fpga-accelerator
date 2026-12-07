"""Compare Phase 1-A input rules without implementing a PE controller."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
import platform
import subprocess
from time import perf_counter

import h5py
import numpy as np
import pandas as pd
import psutil
import scipy
from scipy import sparse
import shapely

from experiments.exp010.assignment import decode, spatial_edges_c
from experiments.exp010.validation import ATOL, fingerprint
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import identity_hash
from experiments.exp012.workload import Workload, canonical_counts, read_geometry, schedule
from src.extract_counts import CountSource


FRACTIONS = (16, 18, 23)
PATCHES = ("patch_3_2", "patch_1_4", "patch_1_1")
RULES = ("G0-D0", "G0-D1", "G1-D0", "G1-D1")
REPO = Path(__file__).resolve().parents[2]
WORD = np.dtype([("cell", "<u4"), ("bin", "<u4"), ("gene", "<u4"),
                 ("count", "<u2"), ("q", "<u4")])


@dataclass(frozen=True)
class Edges:
    bins: np.ndarray
    cells: np.ndarray
    weights: np.ndarray
    degree: np.ndarray
    keep: np.ndarray


def build_rule(bins, cells, areas, bin_areas, *, positive, per_bin):
    """Use the original G0 anchor for D0 in both geometry arms."""
    keep = areas > 0 if positive else np.ones(len(areas), dtype=bool)
    bi, ci = bins[keep], cells[keep]
    degree = np.bincount(bi, minlength=len(bin_areas))
    weights = np.ones(len(bi))
    shared = degree[bi] > 1
    if len(bi):
        divisor = bin_areas[bi[shared]] if per_bin else bin_areas[bins.min()]
        weights[shared] = areas[keep][shared] / divisor
    outside = ~np.isfinite(weights) | (weights < 0) | (weights > 1)
    if outside.any():
        raise ValueError(f"{outside.sum()} weights outside [0,1]; "
                         f"range {weights.min()}..{weights.max()}")
    return Edges(bi, ci, weights, degree, keep)


def canonical(matrix):
    matrix = matrix.tocsr()
    matrix.sum_duplicates()
    matrix.sort_indices()
    matrix.eliminate_zeros()
    return matrix


def csr_hash(matrix, dtype):
    arrays = (np.asarray(matrix.shape, dtype="<u8"), matrix.indptr.astype("<u8"),
              matrix.indices.astype("<u4"), matrix.data.astype(dtype))
    hashes = [sha256(memoryview(array)).hexdigest() for array in arrays]
    return dict(zip(("shape", "indptr", "indices", "data"), hashes))


def product(edges, values, x, cell_count):
    w = sparse.csr_matrix((values, (edges.cells, edges.bins)),
                          shape=(cell_count, x.shape[0]))
    return canonical(w @ x)


def compare(actual, target):
    delta = canonical(actual - target)
    errors = abs(delta.data)
    same_support = (np.array_equal(actual.indptr, target.indptr)
                    and np.array_equal(actual.indices, target.indices))
    support_difference = 0
    if not same_support:
        support_difference = (actual.astype(bool) != target.astype(bool)).nnz
    totals = np.asarray(target.sum(axis=1)).ravel()
    row_delta = abs(np.asarray(actual.sum(axis=1)).ravel() - totals)
    nonzero = totals != 0
    mass = float(abs(target.data).sum())
    return {
        "actual_nnz": actual.nnz, "target_nnz": target.nnz,
        "indptr_equal": np.array_equal(actual.indptr, target.indptr),
        "indices_equal": np.array_equal(actual.indices, target.indices),
        "support_symmetric_difference": support_difference,
        "changed_values": delta.nnz, "changed_cells": int(np.count_nonzero(np.diff(delta.indptr))),
        "above_atol": int(np.count_nonzero(errors > ATOL)),
        "max_abs": float(errors.max(initial=0)),
        "relative_l1": float(errors.sum() / mass) if mass else (0.0 if not delta.nnz else None),
        "max_row_total_abs": float(row_delta.max(initial=0)),
        "max_row_total_relative_nonzero": float((row_delta[nonzero] / totals[nonzero]).max(initial=0)),
        "zero_target_rows_with_total_delta": int(np.count_nonzero(row_delta[~nonzero])),
    }


def quantize(weights, fraction):
    """Return the effective multiplier, including 2**F for either unity case."""
    return np.rint(weights * (1 << fraction)).astype(np.int64)


def stream_hashes(edges, order, x, quantized):
    """Hash complete little-endian records with bounded vectorized expansion."""
    hashes = {(f, scope): sha256() for f in quantized for scope in ("all", "effective")}
    lengths = np.diff(x.indptr)
    for start in range(0, len(order), 4096):
        batch = order[start:start + 4096]
        sizes = lengths[edges.bins[batch]].astype(np.int64)
        expanded = np.repeat(batch, sizes)
        offsets = np.arange(len(expanded)) - np.repeat(sizes.cumsum() - sizes, sizes)
        loc = x.indptr[edges.bins[expanded]] + offsets
        words = np.empty(len(expanded), dtype=WORD)
        words["cell"], words["bin"] = edges.cells[expanded], edges.bins[expanded]
        words["gene"], words["count"] = x.indices[loc], x.data[loc]
        for fraction, q in quantized.items():
            words["q"] = q[expanded]
            hashes[fraction, "all"].update(memoryview(words))
            hashes[fraction, "effective"].update(memoryview(words[words["q"] != 0]))
    return {f"f{f}_{scope}": digest.hexdigest() for (f, scope), digest in hashes.items()}


def read_target(paths, names, cell_ids):
    lookup = pd.read_csv(paths["lookup"], index_col=0, dtype={"id": str})
    positions = cell_ids.get_indexer(lookup.id)
    if (lookup.index.hasnans or lookup.id.isna().any() or not lookup.index.is_unique
            or not lookup.id.is_unique or (positions < 0).any()):
        raise ValueError("Invalid ENACT lookup")
    columns = pd.read_csv(paths["reference"], nrows=0, index_col=0).columns
    if (not columns.is_unique or columns.isin(names[names.duplicated(keep=False)]).any()
            or not columns.isin(names).all() or len(columns) != 1089):
        raise ValueError("Invalid ENACT feature mapping")
    selected = names.get_indexer_for(columns)
    seen = np.zeros(len(lookup), dtype=bool)
    chunks, row_positions = [], []
    for frame in pd.read_csv(paths["reference"], index_col=0, chunksize=256,
                             float_precision="round_trip"):
        order = lookup.index.get_indexer(frame.index)
        values = frame.to_numpy(dtype=np.float64)
        if ((order < 0).any() or not frame.index.is_unique or seen[order].any()
                or not frame.columns.equals(columns) or not np.isfinite(values).all()
                or (values < 0).any()):
            raise ValueError("Invalid ENACT expression rows")
        seen[order] = True
        chunks.append(sparse.csr_matrix(values))
        row_positions.append(positions[order])
    if not seen.all():
        raise ValueError("ENACT reference misses lookup rows")
    entries = sparse.vstack(chunks, format="coo")
    target = sparse.csr_matrix((entries.data, (np.concatenate(row_positions)[entries.row],
                                               entries.col)),
                               shape=(len(cell_ids), len(columns)))
    return (canonical(target), lookup.set_index("id").reindex(cell_ids, fill_value=0),
            selected, cell_ids.isin(lookup.id))


def per_cell_counts(edges, cell_count):
    unique = edges.degree[edges.bins] == 1
    return {name: np.bincount(edges.cells[mask], minlength=cell_count)
            for name, mask in (("num_unique_bins", unique), ("num_shared_bins", ~unique))}


def audit_patch(root, patch, h5_digest):
    start = perf_counter()
    paths = {role: root / "paper_results/chunks" / folder / f"{patch}.csv"
             for role, folder in ROLE_DIRS.items()}
    hashes = fingerprint(paths)
    bin_frame, cell_frame = read_geometry(paths)
    bin_ids, cell_ids = pd.Index(bin_frame["index"]), pd.Index(cell_frame.id)
    xy = bin_frame[["array_row", "array_col"]].to_numpy()
    if not np.isfinite(xy).all():
        raise ValueError("Nonfinite bin coordinates")
    with h5py.File(root / "input_files/filtered_feature_bc_matrix.h5", "r") as handle:
        source = CountSource(handle["matrix"])
        h5_positions = source.positions(bin_ids)
        raw = source.read_patch(bin_ids)
        raw_info = {"shape": list(raw.shape), "nnz": raw.nnz, "dtype": str(raw.dtype),
                    "stored_index_dtype": str(source.matrix["indices"].dtype)}
        names, ids = source.names, source.ids
    del source
    if (len(names) != 18085 or names.hasnans or ids.hasnans
            or (names == "").any() or (ids == "").any()):
        raise ValueError("Invalid H5 feature metadata")
    x = canonical_counts(raw.copy())
    del raw
    if x.data.max(initial=0) > 65535:
        raise ValueError("Canonical count exceeds u16")
    target, lookup, selected, reference_cells = read_target(paths, names, cell_ids)

    # Independent cell-side query and all-edge areas. Verify the G0-D0
    # reproduction against the production bin-side query below.
    bg, cg = decode(bin_frame.geometry, True), decode(cell_frame.geometry, True)
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    order = np.lexsort((ci, bi))
    bi, ci = bi[order], ci[order]
    if np.any((np.diff(bi) == 0) & (np.diff(ci) == 0)):
        raise ValueError("Duplicate spatial edge")
    areas = shapely.area(shapely.intersection(bg[bi], cg[ci]))
    bin_areas = shapely.area(bg)
    invalid_areas = ~np.isfinite(bin_areas) | (bin_areas <= 0)
    invalid_intersections = ~np.isfinite(areas) | (areas < 0)
    if invalid_areas.any() or invalid_intersections.any():
        raise ValueError(f"Invalid areas: {invalid_areas.sum()} bins, "
                         f"{invalid_intersections.sum()} intersections")
    old_b, old_c, old_unique, old_weights, _ = spatial_edges_c(bin_frame, cell_frame, {})
    old_order = np.lexsort((old_c, old_b))
    if not (np.array_equal(bi, old_b[old_order]) and np.array_equal(ci, old_c[old_order])):
        raise ValueError("Independent spatial query differs from Assignment C")
    del bg, cg
    conditions, matrices, rules = {}, {}, {}
    x64 = x.astype(np.int64)
    for label in RULES:
        edges = build_rule(bi, ci, areas, bin_areas, positive=label.startswith("G1"),
                           per_bin=label.endswith("D1"))
        if label == "G0-D0":
            if not (np.array_equal(edges.weights, old_weights[old_order])
                    and np.array_equal(edges.degree[bi] == 1, old_unique[old_order])):
                raise ValueError("Independent G0-D0 weights/degree differ from Assignment C")
        work = Workload(x, edges.bins, edges.cells, edges.weights, len(cell_ids))
        b3 = schedule(work, xy=xy, mode="cell_cached").order
        cell_first = np.lexsort((edges.bins, edges.cells))
        counts = per_cell_counts(edges, len(cell_ids))
        y = product(edges, edges.weights, x, len(cell_ids))
        unit = product(edges, np.ones(len(edges.bins), dtype=np.int64), x64, len(cell_ids))
        lengths = np.diff(x.indptr)[edges.bins]
        qs = {f: quantize(edges.weights, f) for f in FRACTIONS}
        row = {
            "edges": len(edges.bins), "linked_bins": int(np.count_nonzero(edges.degree)),
            "single_bins": int(np.count_nonzero(edges.degree == 1)),
            "shared_bins": int(np.count_nonzero(edges.degree > 1)),
            "zero_area_edges": int(np.count_nonzero(areas[edges.keep] == 0)),
            "positive_area_edges": int(np.count_nonzero(areas[edges.keep] > 0)),
            "unconnected_cells": int(np.count_nonzero(counts["num_unique_bins"] + counts["num_shared_bins"] == 0)),
            "connected_cells_outside_reference": int(np.count_nonzero(
                (counts["num_unique_bins"] + counts["num_shared_bins"] > 0) & ~reference_cells)),
            "empty_full_rows": int(np.count_nonzero(np.diff(y.indptr) == 0)),
            "empty_reference_projection_rows": int(np.count_nonzero(np.diff(canonical(y[:, selected]).indptr) == 0)),
            "weights_min": float(edges.weights.min()) if len(edges.bins) else None,
            "weights_max": float(edges.weights.max(initial=0)), "weights_sum": float(edges.weights.sum()),
            "weights_zero": int(np.count_nonzero(edges.weights == 0)),
            "weights_one": int(np.count_nonzero(edges.weights == 1)),
            "weights_min_positive_shared": float(np.min(
                edges.weights[(edges.degree[edges.bins] > 1) & (edges.weights > 0)], initial=np.inf))
                if np.any((edges.degree[edges.bins] > 1) & (edges.weights > 0)) else None,
            "contributions_all": int(lengths.sum()), "keys_all": unit.nnz,
            "unit_upper_bound": int(unit.data.max(initial=0)),
            "b3_vs_cell_first_edge_positions": int(np.count_nonzero(b3 != cell_first)),
            "edge_sha256": sha256(np.column_stack((edges.bins, edges.cells)).astype("<u4")).hexdigest(),
            "weight_sha256": sha256(edges.weights.astype("<f8")).hexdigest(),
            "b3_edge_order_sha256": sha256(b3.astype("<u8")).hexdigest(),
            "cell_first_edge_order_sha256": sha256(cell_first.astype("<u8")).hexdigest(),
            "cell_degree_counts": {name: {"different_rows": int(np.count_nonzero(values != lookup[name])),
                                         "sha256": sha256(values.astype("<u8")).hexdigest()}
                                   for name, values in counts.items()},
            "full_csr": csr_hash(y, "<f8"), "reference_projection_csr": csr_hash(canonical(y[:, selected]), "<f8"),
            "vs_enact": compare(canonical(y[:, selected]), target),
            "stream_cell_first": stream_hashes(edges, cell_first, x, qs),
            "stream_b3": stream_hashes(edges, b3, x, qs),
            "quantization": {},
        }
        for f, q in qs.items():
            quantized = product(edges, q, x64, len(cell_ids))
            exact = edges.weights == 1
            rounded = (q == 1 << f) & ~exact
            row["quantization"][f] = {
                "zero_edges": int(np.count_nonzero(q == 0)),
                "zero_contributions": int(lengths[q == 0].sum()),
                "effective_contributions": int(lengths[q != 0].sum()),
                "positive_keys": quantized.nnz, "zero_keys": unit.nnz - quantized.nnz,
                "exact_unity_edges": int(exact.sum()), "rounded_unity_edges": int(rounded.sum()),
                "exact_unity_contributions": int(lengths[exact].sum()),
                "rounded_unity_contributions": int(lengths[rounded].sum()),
                "half_tie_edges": int(np.count_nonzero(np.modf(edges.weights * (1 << f))[0] == 0.5)),
                "sum_csr": csr_hash(quantized, "<u8"),
            }
            del quantized
        del unit
        conditions[label], matrices[label], rules[label] = row, y, edges

    pairs = {}
    for left, right in combinations(RULES, 2):
        a, b = rules[left], rules[right]
        common = a.keep & b.keep
        wa, wb = a.weights[common[a.keep]], b.weights[common[b.keep]]
        delta = abs(wa - wb)
        labels_a, labels_b = np.minimum(a.degree, 2), np.minimum(b.degree, 2)
        baseline = matrices[left]
        pairs[f"{left}__{right}"] = {
            "left_only_edges": int(np.count_nonzero(a.keep & ~b.keep)),
            "right_only_edges": int(np.count_nonzero(b.keep & ~a.keep)),
            "common_edges": int(common.sum()),
            "bin_degree_changed": int(np.count_nonzero(a.degree != b.degree)),
            "bin_class_changed_including_disconnected": int(np.count_nonzero(labels_a != labels_b)),
            "single_shared_swaps": int(np.count_nonzero((labels_a * labels_b == 2) & (labels_a != labels_b))),
            "weight_changed_common": int(np.count_nonzero(delta)),
            "weight_max_abs_common": float(delta.max(initial=0)),
            "q_changed_common": {f: int(np.count_nonzero(quantize(wa, f) != quantize(wb, f)))
                                 for f in FRACTIONS},
            "per_cell_count_diff": {key: int(np.count_nonzero(values != per_cell_counts(b, len(cell_ids))[key]))
                                    for key, values in per_cell_counts(a, len(cell_ids)).items()},
            "full": compare(matrices[right], baseline),
            "reference_projection": compare(canonical(matrices[right][:, selected]),
                                            canonical(baseline[:, selected])),
        }
    historical = pd.read_csv(REPO / "results/exp011/all/patch_manifest.csv").set_index("patch").loc[patch]
    return {
        "patch": patch, "input": {
            "raw_x": raw_info, "x_nnz": x.nnz, "x_dtype": str(x.dtype),
            "count_max": int(x.data.max(initial=0)), "x_csr": csr_hash(x, "<u2"),
            "cell_count_geometry": len(cell_ids), "cell_count_reference": int(reference_cells.sum()),
            "reference_features": len(selected),
            "duplicate_symbol_groups": int(names[names.duplicated(keep=False)].nunique()),
            "duplicate_symbol_positions": int(names.duplicated(keep=False).sum()),
            "id_hashes": {"bins": identity_hash(bin_ids), "cells": identity_hash(cell_ids),
                          "feature_ordinal_id_name": identity_hash(zip(range(len(names)), ids, names)),
                          "reference_ordinals": sha256(selected.astype("<u4")).hexdigest(),
                          "barcode_h5_positions": sha256(h5_positions.astype("<u8")).hexdigest()},
            "file_sha256": hashes | {"h5": h5_digest},
            "exp011_file_matches": {key: value == historical[f"{key}_sha256"] for key, value in hashes.items()},
            "reference_csr": csr_hash(target, "<f8"),
            "reference_empty_rows_in_lookup": int(np.count_nonzero((np.diff(target.indptr) == 0) & reference_cells)),
        },
        "geometry": {"bin_area_min": float(bin_areas.min()), "bin_area_max": float(bin_areas.max()),
                     "bin_area_distinct": len(np.unique(bin_areas)),
                     "bin_area_span": float(np.ptp(bin_areas)),
                     "d0_area": float(bin_areas[bi.min()]) if len(bi) else None,
                     "g1_first_linked_bin_same_as_g0": bool(np.any(areas > 0)
                                                           and bi[areas > 0].min() == bi.min()),
                     "invalid_bin_areas": 0, "invalid_intersections": 0, "production_g0d0_exact": True},
        "conditions": conditions, "pairs": pairs,
        "wall_seconds": perf_counter() - start,
        "process_peak_working_set_bytes": getattr(psutil.Process().memory_info(), "peak_wset", None),
    }


def write_json(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write("\n")


def git(*args):
    return subprocess.check_output(["git", "-c", f"safe.directory={REPO.as_posix()}", *args],
                                   cwd=REPO, text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", choices=PATCHES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    local = (REPO / "results/tmp").resolve()
    if not args.output.resolve().is_relative_to(local):
        parser.error("--output must be under results/tmp")
    args.output.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    try:
        h5 = args.data_root / "input_files/filtered_feature_bc_matrix.h5"
        h5_digest = fingerprint({"h5": h5})["h5"]
        result = audit_patch(args.data_root, args.patch, h5_digest)
        historical_h5 = json.loads((REPO / "results/exp011/all/metadata.json").read_text(
            encoding="utf-8"))["h5_sha256"]
        result["input"]["exp011_h5_matches"] = h5_digest == historical_h5
        write_json(args.output / "audit.json", result)
        tracked = git("status", "--porcelain", "--untracked-files=no")
        write_json(args.output / "manifest.json", {
            "command": "python -B -m experiments.exp019.input_audit --data-root <local> "
                       f"--patch {args.patch} --output <new-local-directory>",
            "commit": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "tracked_changes": tracked.splitlines(),
            "source_sha256": fingerprint({"input_audit": Path(__file__)}),
            "python": platform.python_version(), "platform": platform.platform(),
            "numpy": np.__version__, "scipy": scipy.__version__, "pandas": pd.__version__,
            "shapely": shapely.__version__, "geos": shapely.geos_version_string,
            "h5py": h5py.__version__, "psutil": psutil.__version__,
            "threads": {name: os.environ.get(name) for name in
                        ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
            "logical_cpu_count": psutil.cpu_count(), "ram_bytes": psutil.virtual_memory().total,
            "seed": None, "wall_seconds_including_h5_hash": perf_counter() - start,
        })
        print(f"{args.patch}: audit written ({perf_counter() - start:.2f} s)")
    except (ValueError, MemoryError, OSError, shapely.GEOSException) as error:
        write_json(args.output / "failure.json",
                   {"patch": args.patch, "type": type(error).__name__, "message": str(error)})
        raise


if __name__ == "__main__":
    main()
