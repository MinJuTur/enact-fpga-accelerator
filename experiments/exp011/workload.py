"""Compute EXP-011 workload and payload summaries from sparse patch assignment."""
from collections import defaultdict
from itertools import combinations

import numpy as np
import shapely


def distribution(values):
    if not len(values):
        return dict.fromkeys(("min", "median", "p90", "p95", "p99", "max", "mean", "cv"))
    minimum, median, p90, p95, p99, maximum = np.quantile(values, [0, .5, .9, .95, .99, 1])
    mean = float(np.mean(values))
    return dict(min=float(minimum), median=float(median), p90=float(p90),
                p95=float(p95), p99=float(p99), max=float(maximum), mean=mean,
                cv=float(np.std(values) / mean) if mean else None)


def ratio(numerator, denominator):
    return float(numerator / denominator) if denominator else None


def locality(cells, edge_bins, edge_cells, degree, entries, primary_entry_bytes=6):
    shared = degree[edge_bins] > 1
    by_bin = np.flatnonzero(shared)
    order = by_bin[np.argsort(edge_bins[by_bin], kind="stable")]
    boundaries = np.flatnonzero(np.diff(edge_bins[order])) + 1
    pairs = defaultdict(lambda: [0, 0])
    if order.size:
        for group in np.split(order, boundaries):
            payload = int(entries[edge_bins[group[0]]]) * primary_entry_bytes
            for pair in combinations(sorted(edge_cells[group].tolist()), 2):
                pairs[pair][0] += 1
                pairs[pair][1] += payload

    if not pairs:
        distances = weights = occurrences = np.empty(0)
    else:
        centroids = shapely.get_coordinates(shapely.centroid(shapely.from_wkt(cells.geometry.to_numpy())))
        left, right = np.asarray(list(pairs)).T
        distances = np.linalg.norm(centroids[left] - centroids[right], axis=1)
        occurrences, weights = np.asarray(list(pairs.values())).T
    weight_total = int(weights.sum())
    weighted = {}
    if weight_total:
        order = np.argsort(distances)
        cumulative = np.cumsum(weights[order])
        for name, fraction in (("median", .5), ("p90", .9), ("p95", .95), ("p99", .99)):
            weighted[name] = float(distances[order[np.searchsorted(cumulative, fraction * weight_total)]])
    return {
        "pairs": len(pairs), "pair_bin_occurrences": int(occurrences.sum()),
        "pair_payload_bytes_4_2": weight_total,
    }, {
        "shared_cell_pair_distance": distribution(distances),
        "shared_cell_pair_distance_payload_weighted": weighted,
        "shared_bins_per_cell_pair": distribution(occurrences),
        "shared_payload_bytes_per_cell_pair": distribution(weights),
    }


def characterize(cells, counts, result):
    edge_bins, edge_cells, weights = result.bins, result.cells, result.weights
    bins, features = counts.shape
    cell_count = len(cells)
    edges = len(edge_bins)
    edge_order = np.lexsort((edge_cells, edge_bins))
    if edges > 1 and np.any((np.diff(edge_bins[edge_order]) == 0)
                            & (np.diff(edge_cells[edge_order]) == 0)):
        raise ValueError("Duplicate geometry edge")
    if not np.isfinite(weights).all() or np.any(weights < 0):
        raise ValueError("Invalid geometry edge weight")
    degree = np.bincount(edge_bins, minlength=bins)
    connected, shared = degree > 0, degree > 1
    entries = np.diff(counts.indptr).astype(np.int64)
    incident_entries = entries[edge_bins]
    total = int(incident_entries.sum())
    unique_entries = int(incident_entries[result.unique].sum())
    unity_entries = int(incident_entries[weights == 1].sum())
    zero_entries = int(incident_entries[weights == 0].sum())
    nonzero_entries = total - zero_entries
    # H5 counts are positive integers on their canonical support. Their product
    # with any positive finite float64 weight cannot underflow to zero.
    area = result.bin_areas
    if not np.isfinite(area).all() or np.any(area <= 0):
        raise ValueError("Invalid bin area")
    divisor = float(area[edge_bins.min()]) if edges else None
    shared_edges = ~result.unique
    denominator_delta = (float(np.max(abs(weights[shared_edges] -
                              weights[shared_edges] * divisor / area[edge_bins[shared_edges]])))
                         if shared_edges.any() else 0.0)

    output = result.matrix
    if not np.isfinite(output.data).all() or np.any(output.data < 0):
        raise ValueError("Invalid sparse output")
    cell_work = np.zeros(cell_count, dtype=np.int64)
    np.add.at(cell_work, edge_cells, incident_entries)
    once = int(entries[connected].sum())
    savings = int(((degree[connected] - 1) * entries[connected]).sum())
    row_totals = np.asarray(counts.sum(axis=1)).ravel()
    expected_sum = float(np.dot(weights, row_totals[edge_bins]))
    output_sum = float(output.sum())
    if (once + savings != total or int(cell_work.sum()) != total
            or output.nnz > nonzero_entries
            or not np.isclose(output_sum, expected_sum, rtol=1e-12, atol=1e-7)):
        raise ValueError("Workload or weighted output conservation failed")
    metrics = {
        "bins": bins, "cells": cell_count, "features": features, "edges": edges,
        "degree_0_bins": int((degree == 0).sum()), "degree_1_bins": int((degree == 1).sum()),
        "degree_2_bins": int((degree == 2).sum()), "degree_3_plus_bins": int((degree >= 3).sum()),
        "degree_max": int(degree.max(initial=0)),
        "linked_bins": int(connected.sum()), "shared_bins": int(shared.sum()),
        "shared_edges": int(shared_edges.sum()),
        "connection_rate": ratio(connected.sum(), bins),
        "shared_bin_fraction_linked": ratio(shared.sum(), connected.sum()),
        "shared_bin_fraction_all": ratio(shared.sum(), bins),
        "shared_edge_fraction": ratio(shared_edges.sum(), edges),
        "input_nnz": int(counts.nnz), "input_density": ratio(counts.nnz, bins * features),
        "contributions": total, "nonzero_float64_contributions": nonzero_entries,
        "contributions_per_cell": ratio(total, cell_count),
        "zero_weight_edges": int((weights == 0).sum()), "zero_weight_contributions": zero_entries,
        "unity_edges": int((weights == 1).sum()), "unity_contributions": unity_entries,
        "unity_edge_fraction": ratio((weights == 1).sum(), edges),
        "unity_contribution_fraction": ratio(unity_entries, total),
        "unique_bin_edges": int(result.unique.sum()), "unique_bin_contributions": unique_entries,
        "unique_bin_contribution_fraction": ratio(unique_entries, total),
        "max_canonical_count": int(counts.data.max(initial=0)),
        "count_fits_u16": bool(counts.data.max(initial=0) <= 65535),
        "first_connected_bin_area": divisor,
        "max_bin_area_difference": float(np.ptp(area)) if bins else None,
        "max_weight_delta_per_bin_denominator": denominator_delta,
        "output_nnz": int(output.nnz), "output_density": ratio(output.nnz, cell_count * features),
        "output_sum": output_sum, "weighted_input_sum": expected_sum,
        "output_dense_f64_bytes": cell_count * features * 8,
        "output_dense_f32_bytes": cell_count * features * 4,
        "output_csr_bytes": output.data.nbytes + output.indices.nbytes + output.indptr.nbytes,
        "output_data_dtype": str(output.data.dtype), "output_index_dtype": str(output.indices.dtype),
        "output_indptr_dtype": str(output.indptr.dtype),
        "input_count_dtype": str(counts.data.dtype), "input_index_dtype": str(counts.indices.dtype),
        "ideal_saved_fraction": ratio(savings, total), "replay_to_once_ratio": ratio(total, once),
    }
    for label, width in (("4_2", 6), ("4_4", 8),
                         ("csr_entries", counts.data.itemsize + counts.indices.itemsize)):
        metrics[f"payload_once_{label}_bytes"] = once * width
        metrics[f"payload_replay_{label}_bytes"] = total * width
        metrics[f"payload_saved_{label}_bytes"] = savings * width
    distributions = {
        "input_row_nnz_all": distribution(entries),
        "input_row_nnz_linked": distribution(entries[connected]),
        "input_row_nnz_shared": distribution(entries[shared]),
        "cell_work": distribution(cell_work),
        "cell_degree": distribution(np.bincount(edge_cells, minlength=cell_count)),
        "output_row_nnz": distribution(np.diff(output.indptr)),
    }
    pair_metrics, pair_distributions = locality(cells, edge_bins, edge_cells, degree, entries)
    return metrics | pair_metrics, distributions | pair_distributions

