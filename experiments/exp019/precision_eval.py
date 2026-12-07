"""Independent sparse precision evaluation with exact integer bounds."""
import numpy as np
from scipy import sparse

from .input_audit import canonical
from .reference import coefficient


def multiply(edges, values, x, cells):
    w = sparse.csr_matrix((values, (edges.cells, edges.bins)), shape=(cells, x.shape[0]))
    return canonical(w @ x)


def coefficients(weights, fraction):
    return np.fromiter((coefficient(w, fraction) for w in weights), dtype=np.int64,
                       count=len(weights))


def fixed_matrix(edges, q, x64, cells, fraction, unit_bound):
    if int(unit_bound) * (1 << fraction) >= 2**63:
        raise ValueError("int64 bound exceeded")
    raw = multiply(edges, q, x64, cells)
    cap = (1 << (11 + fraction)) - 1
    overflow = int(np.count_nonzero(raw.data > cap))
    if overflow:
        np.minimum(raw.data, cap, out=raw.data)
    return raw, overflow


def statistics(reference, actual, cfg, diagnostics=False):
    if reference.shape != actual.shape:
        raise ValueError("Shape mismatch")
    a, b = reference.astype(np.float64, copy=False), actual.astype(np.float64, copy=False)
    ta, tb = np.asarray(a.sum(axis=1)).ravel(), np.asarray(b.sum(axis=1)).ravel()
    row_abs = abs(tb - ta)
    rel = np.divide(row_abs, ta, out=np.zeros_like(ta), where=ta > 0)
    anomalies = (ta == 0) & (tb > 0)
    fail = (rel > cfg["c2_limit"]) | anomalies
    diff = a - b
    abs_data = abs(diff.data)
    absolute = float(abs_data.sum())
    present = b.copy()
    present.data.fill(1)
    common = a.multiply(present)
    lost = canonical(a - common)
    max_lost = float(lost.data.max(initial=0))
    support_common = a.nnz - lost.nnz
    result = {
        "ref_nnz": a.nnz, "nnz": b.nnz, "changed_values": diff.nnz,
        "changed_cells": int(np.count_nonzero(np.diff(diff.indptr))),
        "max_abs": float(abs_data.max(initial=0)),
        "above_enact_atol": int(np.count_nonzero(abs_data > cfg["enact_atol"])),
        "mean_abs": absolute / max(1, a.shape[0] * a.shape[1]),
        "relative_l1": absolute / float(ta.sum()) if ta.sum() else (0.0 if not absolute else None),
        "lost": lost.nnz, "lost_fraction": lost.nnz / a.nnz if a.nnz else 0.0,
        "lost_max": max_lost, "lost_sum": float(lost.data.sum()), "gained": b.nnz - support_common,
        "c3_exceed": int(np.count_nonzero(lost.data > cfg["c3_limit"])),
        "max_cell_abs": float(row_abs.max(initial=0)), "max_cell_relative": float(rel.max(initial=0)),
        "c2_fail_cells": int(fail.sum()), "zero_reference_anomalies": int(anomalies.sum()),
        "c2": not fail.any(), "c3": max_lost <= cfg["c3_limit"],
        "ptr_equal": np.array_equal(a.indptr, b.indptr),
        "indices_equal": np.array_equal(a.indices, b.indices),
        "empty_rows": int(np.count_nonzero(np.diff(b.indptr) == 0)),
    }
    if diagnostics:
        rows = np.union1d(np.flatnonzero(fail), [int(np.argmax(rel))]) if len(rel) else []
        result["cell_cases"] = [{"cell": int(i), "reference_total": float(ta[i]),
                                 "candidate_total": float(tb[i]), "relative": float(rel[i]),
                                 "failed": bool(fail[i])} for i in rows]
        positions = np.flatnonzero(lost.data > cfg["c3_limit"])
        if lost.nnz:
            positions = np.union1d(positions, [int(lost.data.argmax())])
        result["loss_cases"] = [{"cell": int(np.searchsorted(lost.indptr, j, side="right") - 1),
                                 "gene": int(lost.indices[j]), "reference": float(lost.data[j])}
                                for j in positions]
    return result
