"""EXP-015 Host preparation with separate CPU and FPGA production paths."""
from dataclasses import dataclass

import h5py
import numpy as np
import pandas as pd

from experiments.exp010.assignment import aggregate_c, spatial_edges_c, stage
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.workload import Schedule, Workload, canonical_counts, read_geometry, schedule
from experiments.exp014 import compressed, wire
from src.extract_counts import CountSource


@dataclass(frozen=True)
class PreparedPatch:
    work: Workload
    xy: np.ndarray
    bin_ids: pd.Index
    cell_ids: pd.Index
    feature_ids: pd.Index
    feature_names: pd.Index


@dataclass(frozen=True)
class EncodedPatch:
    data: bytes
    selected: compressed.Format
    sizes: dict
    order: Schedule


def load_patch_inputs(data_root, patch, timings, *, feature_count=18085):
    paths = {role: data_root / "paper_results/chunks" / ROLE_DIRS[role] / f"{patch}.csv"
             for role in ("bins", "cells")}
    with stage(timings, "geometry_csv"):
        bins, cells = read_geometry(paths)
    with stage(timings, "ordinal_mapping"):
        bin_ids, cell_ids = pd.Index(bins["index"]), pd.Index(cells.id)
        xy = bins[["array_row", "array_col"]].to_numpy()
        if not np.issubdtype(xy.dtype, np.number) or not np.isfinite(xy).all():
            raise ValueError("Expected finite numeric bin coordinates")
    with stage(timings, "h5_and_barcode_mapping"):
        with h5py.File(data_root / "input_files/filtered_feature_bc_matrix.h5", "r") as handle:
            source = CountSource(handle["matrix"])
            if (source.feature_count != feature_count or source.ids.hasnans
                    or source.names.hasnans or (source.ids == "").any()
                    or (source.names == "").any()):
                raise ValueError("Unexpected H5 feature dimension or missing feature metadata")
            counts = source.read_patch(bin_ids)
            feature_ids, feature_names = source.ids, source.names
        del source
    with stage(timings, "count_canonicalization"):
        if np.any(counts.data > 65535):
            raise ValueError("H5 count exceeds u16 before canonicalization")
        counts = canonical_counts(counts)
    return bins, cells, counts, xy, bin_ids, cell_ids, feature_ids, feature_names


def prepare_patch(data_root, patch, timings=None, *, feature_count=18085):
    timings = {} if timings is None else timings
    bins, cells, counts, xy, bin_ids, cell_ids, feature_ids, feature_names = load_patch_inputs(
        data_root, patch, timings, feature_count=feature_count)
    bi, ci, _, weights, _ = spatial_edges_c(bins, cells, timings)
    with stage(timings, "workload_contract"):
        work = Workload(counts, bi, ci, weights, len(cells))
    return PreparedPatch(work, xy, bin_ids, cell_ids, feature_ids, feature_names)


def aggregate_cpu(prepared, timings=None, *, canonicalizer=None):
    timings = {} if timings is None else timings
    work = prepared.work
    result = aggregate_c(work.bins, work.cells, work.weights, work.cell_count, work.counts, timings)
    with stage(timings, "canonical_output"):
        if canonicalizer is None:
            result.sum_duplicates()
            result.sort_indices()
            result.eliminate_zeros()
        else:
            canonicalizer(result)
    return result


def encode_fpga(prepared, timings=None, *, edge_builder=wire.prepare_edges, format_name="C3"):
    timings = {} if timings is None else timings
    work = prepared.work
    with stage(timings, "schedule"):
        order = schedule(work, xy=prepared.xy, mode="cell_cached")
    with stage(timings, "linked_x"):
        linked_x = wire.prepare_x(work)
    with stage(timings, "quantization"):
        edges = edge_builder(work, order, 18)
    packet = wire.Packet(18, work.counts.shape[0], work.cell_count,
                         work.counts.shape[1], *linked_x, edges)
    with stage(timings, "packet_encode"):
        data, selected, sizes = compressed.encode(packet, compressed.FORMATS[format_name])
    return EncodedPatch(data, selected, sizes, order)
