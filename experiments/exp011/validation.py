"""Sparse comparison with ENACT reference rows and earlier patch_3_2 results."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
import shapely

from experiments.exp010.assignment import decode
from experiments.exp010.validation import ATOL, differences, edge_counts, independent_output


def compare_reference(paths, cells, result, features, matrix):
    lookup = pd.read_csv(paths["lookup"], index_col=0, dtype={"id": str})
    cell_ids = pd.Index(cells.id)
    positions = cell_ids.get_indexer(lookup.id)
    if (lookup.index.hasnans or not lookup.index.is_unique or lookup.id.isna().any()
            or not lookup.id.is_unique or (positions < 0).any()):
        raise ValueError("Invalid reference lookup IDs")
    present = cell_ids.isin(lookup.id)
    if not present[result.cells].all():
        raise ValueError("Reference omits connected cells")
    aligned = lookup.set_index("id").reindex(cell_ids, fill_value=0)
    for label, actual in edge_counts(result, len(cells)).items():
        if not np.array_equal(actual, aligned[label].to_numpy()):
            raise ValueError(f"Geometry/lookup mismatch for {label}")

    consumed = np.zeros(len(lookup), dtype=bool)
    summary = {
        "shape": list(matrix.shape), "actual_nnz": int(matrix.nnz), "target_nnz": 0,
        "actual_sum": float(matrix.sum()), "target_sum": 0.0, "max_abs_error": 0.0,
        "errors_above_atol": 0, "unconnected_cells_omitted": int((~present).sum()),
    }
    for frame in pd.read_csv(paths["reference"], index_col=0, chunksize=256):
        order = lookup.index.get_indexer(frame.index)
        if (frame.index.hasnans or not frame.index.is_unique or (order < 0).any()
                or consumed[order].any() or not features.equals(frame.columns)):
            raise ValueError("Reference CSV index or columns mismatch")
        values = frame.to_numpy(dtype=np.float64)
        if not np.isfinite(values).all() or np.any(values < 0):
            raise ValueError("Invalid reference expression")
        consumed[order] = True
        comparison = differences(matrix[positions[order]], sparse.csr_matrix(values))
        for field in ("target_nnz", "target_sum", "errors_above_atol"):
            summary[field] += comparison[field]
        summary["max_abs_error"] = max(summary["max_abs_error"], comparison["max_abs_error"])
    if not consumed.all():
        raise ValueError("Reference CSV rows missing from lookup")
    missing = matrix[~present]
    summary["errors_above_atol"] += int(np.count_nonzero(abs(missing.data) > ATOL))
    summary["max_abs_error"] = max(summary["max_abs_error"], float(abs(missing.data).max(initial=0)))
    return summary


def independent_sample(bins, cells, counts, matrix):
    bg = decode(bins.geometry, True)
    cg = decode(cells.geometry, True)
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    degree = np.bincount(bi, minlength=len(bg))
    divisor = bg[bi.min()].area if len(bi) else None
    selected = np.unique(np.linspace(0, len(cg) - 1, min(64, len(cg)), dtype=int))
    rows = []
    for index in selected:
        row = np.zeros(counts.shape[1], dtype=np.float64)
        for bin_index in np.sort(bi[ci == index]):
            weight = (1.0 if degree[bin_index] == 1 else
                      cg[index].intersection(bg[bin_index]).area / divisor)
            start, stop = counts.indptr[bin_index:bin_index + 2]
            row[counts.indices[start:stop]] += counts.data[start:stop] * weight
        rows.append(sparse.csr_matrix(row))
    target = sparse.vstack(rows, format="csr") if rows else sparse.csr_matrix((0, counts.shape[1]))
    return differences(matrix[selected], target) | {"sample_rows": len(selected)}


def validate_patch(patch, paths, bins, cells, counts, features, result, metrics, mode):
    comparisons = {}
    if mode == "reference":
        comparisons["enact_reference"] = compare_reference(
            paths, cells, result, features, result.matrix)
    elif patch == "patch_3_2":
        comparisons["independent_all_cells"] = differences(
            result.matrix, independent_output(bins, cells, counts))
    else:
        comparisons["independent_sample"] = independent_sample(bins, cells, counts, result.matrix)
    checks = {}
    if patch == "patch_3_2":
        baseline_path = (Path(__file__).resolve().parents[2]
                         / "results/exp010" / mode / "validation.json")
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        baseline_target = baseline["comparisons"]["C"]["vs_target"]
        expected = {
            "edges": baseline["edge_count"], "shared_edges": baseline["shared_edge_count"],
            "zero_weight_edges": baseline["zero_weight_edges"],
            "output_nnz": baseline_target["actual_nnz"],
            "contributions": 4_402_740 if mode == "full" else 135_075,
            "unique_bin_contributions": 3_496_031 if mode == "full" else 107_462,
        }
        if mode == "reference":
            expected["unity_contributions"] = 107_499
        checks = {key: {"expected": value, "actual": metrics[key],
                        "passed": metrics[key] == value} for key, value in expected.items()}
        checks["exp010_c_output_sum"] = {
            "expected": baseline_target["actual_sum"], "actual": metrics["output_sum"],
            "passed": bool(np.isclose(metrics["output_sum"], baseline_target["actual_sum"],
                                      atol=ATOL, rtol=0)),
        }
    return {
        "passed": all(row["errors_above_atol"] == 0 for row in comparisons.values())
        and all(check["passed"] for check in checks.values()),
        "comparisons": comparisons, "historical_checks": checks,
    }

