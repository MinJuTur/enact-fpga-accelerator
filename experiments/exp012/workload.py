"""Prepare a patch once and reuse deterministic schedules across configurations."""
from dataclasses import dataclass

import h5py
import numpy as np
import pandas as pd

from experiments.exp010.assignment import assign
from experiments.exp011.inputs import ROLE_DIRS
from src.enact_data import load_patch, select_reference_features
from src.extract_counts import CountSource
from src.memory_model import coordinates, edge_order

from .validation import identity_hash


@dataclass(frozen=True)
class Workload:
    counts: object
    bins: np.ndarray
    cells: np.ndarray
    weights: np.ndarray
    cell_count: int
    source: str = "assignment_c"
    identities: dict | None = None

    def __post_init__(self):
        self.counts.check_format(full_check=True)
        if (not self.counts.has_canonical_format or
                not np.isfinite(self.counts.data).all() or
                np.any((self.counts.data <= 0) | (self.counts.data > 65535)) or
                np.any(self.counts.data != np.floor(self.counts.data))):
            raise ValueError("Expected canonical CSR with positive u16 counts")
        if (not (len(self.bins) == len(self.cells) == len(self.weights)) or
                not np.isfinite(self.weights).all() or np.any(self.weights < 0) or
                np.any((self.bins < 0) | (self.bins >= self.counts.shape[0])) or
                self.cell_count < 0 or np.any((self.cells < 0) | (self.cells >= self.cell_count))):
            raise ValueError("Invalid workload edge ordinals")


@dataclass(frozen=True)
class Schedule:
    order: np.ndarray
    last: np.ndarray


def schedule(work, order=None, *, xy=None, mode="row"):
    if xy is not None:
        base = "cell" if mode == "cell_cached" else mode
        tile = int(base[4:]) if base.startswith("tile") else 32
        order = edge_order(work.bins, work.cells, xy, "tile" if base.startswith("tile") else base, tile)
    if order is None:
        order = np.arange(len(work.bins))
    order = np.asarray(order, dtype=np.int64)
    if not np.array_equal(np.sort(order), np.arange(len(work.bins))):
        raise ValueError("Schedule must be an edge permutation")
    last_slot = np.full(work.cell_count, -1, dtype=np.int64)
    np.maximum.at(last_slot, work.cells[order], np.arange(len(order)))
    return Schedule(order, last_slot[work.cells[order]] == np.arange(len(order)))


def select_counts(counts, names, columns):
    result = select_reference_features(counts, names, columns)
    result.sort_indices()
    return result


def load_legacy(args):
    full, reference, w, _, bins, cells, weights, _ = load_patch(args)
    if not np.all(weights > 0):
        raise ValueError("Legacy support requires positive weights")
    reference.sort_indices()
    return {name: Workload(counts, bins, cells, weights, w.shape[0], "legacy")
            for name, counts in (("all", full), ("reference", reference))}, coordinates(args)


def read_geometry(paths):
    bins = pd.read_csv(paths["bins"], usecols=["index", "geometry", "array_row", "array_col"],
                       dtype={"index": str})
    cells = pd.read_csv(paths["cells"], usecols=["id", "geometry"], dtype={"id": str})
    if cells.id.isna().any() or not cells.id.is_unique:
        raise ValueError("Missing or duplicate geometry cell ID")
    return bins, cells


def canonical_counts(counts):
    counts.check_format(full_check=True)
    if not np.issubdtype(counts.dtype, np.integer) or np.any(counts.data < 0):
        raise ValueError("Expected nonnegative integer H5 counts")
    if not counts.has_canonical_format:
        counts = counts.astype(np.int64)
        counts.sum_duplicates()
    counts.eliminate_zeros()
    return counts


def load_assignment_c(args):
    root = args.data_root
    paths = {role: root / "paper_results/chunks" / folder / f"{args.patch}.csv"
             for role, folder in ROLE_DIRS.items()}
    bins, cells = read_geometry(paths)
    columns = pd.read_csv(paths["reference"], index_col=0, nrows=0).columns
    with h5py.File(root / "input_files/filtered_feature_bc_matrix.h5", "r") as handle:
        source = CountSource(handle["matrix"])
        counts = canonical_counts(source.read_patch(pd.Index(bins["index"])))
        reference = select_counts(counts, source.names, columns)
        reference_positions = source.names.get_indexer_for(columns)
        identities = dict(bin_ids=identity_hash(bins["index"]), cell_ids=identity_hash(cells.id))
        features = {
            "all": zip(range(len(source.names)), source.ids, source.names),
            "reference": ((int(i), source.ids[i], source.names[i]) for i in reference_positions),
        }
        identity_by_scope = {name: identities | {"feature_position_id_name": identity_hash(entries)}
                             for name, entries in features.items()}
    result = assign("C", bins, cells, counts, {}, inspect_areas=False)
    workloads = {name: Workload(x, result.bins, result.cells, result.weights, len(cells),
                                identities=identity_by_scope[name])
                 for name, x in (("all", counts), ("reference", reference))}
    return workloads, bins[["array_row", "array_col"]].to_numpy()
