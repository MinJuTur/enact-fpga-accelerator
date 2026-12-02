"""Deterministic, bounded candidate generation for the EXP-013 models."""
from collections import Counter
from dataclasses import dataclass

import numpy as np

from experiments.exp012.validation import input_signatures
from experiments.exp012.workload import schedule


GROUP_HEADER = 16  # u64 first edge offset, u32 edge count, u32 member count
MEMBER_BYTES = 4   # u32 cell ordinal in the group schedule
MEMBER_STATE = 8   # ordinal plus u32 pending edge count
POLICIES = ("cell_cached", "fixed2", "fixed4", "fixed8", "fixed16",
            "spatial", "shared_count", "shared_bytes", "adaptive")


@dataclass(frozen=True)
class Plan:
    policy: str
    groups: tuple
    ordered: bool

    @property
    def metadata(self):
        return sum(GROUP_HEADER + MEMBER_BYTES * len(group) for group in self.groups)


class Prepared:
    """Read-only patch inputs and sparse topology shared across configurations."""

    def __init__(self, work, xy):
        self.work = work
        xy = np.asarray(xy)
        if xy.shape != (work.counts.shape[0], 2) or not np.isfinite(xy).all():
            raise ValueError("Expected one finite coordinate pair per bin")
        if work.source != "assignment_c" or np.any(work.weights > 1):
            raise ValueError("Expected Assignment C with weights in [0, 1]")
        self.baseline = schedule(work, xy=xy, mode="cell_cached")
        self.canonical = schedule(work)
        self.signatures = input_signatures(work, self.baseline)
        self.sizes = np.diff(work.counts.indptr)
        self.by_cell = [[] for _ in range(work.cell_count)]
        self.by_bin = {}
        bins_by_cell = [set() for _ in self.by_cell]
        for edge, (bin_id, cell) in enumerate(zip(work.bins, work.cells)):
            b, c = int(bin_id), int(cell)
            self.by_cell[c].append(edge)
            self.by_bin.setdefault(b, set()).add(c)
            bins_by_cell[c].add(b)
        self.centers = [tuple(xy[sorted(bins)].mean(axis=0)) if bins else None
                        for bins in bins_by_cell]
        self.bin_rank = np.empty(work.counts.shape[0], dtype=np.int64)
        self.bin_rank[np.lexsort((np.arange(len(xy)), xy[:, 1], xy[:, 0]))] = np.arange(len(xy))

    def ordered_edges(self, group):
        return sorted((edge for c in group for edge in self.by_cell[c]),
                      key=lambda e: (self.bin_rank[self.work.bins[e]], self.work.cells[e], e))


class Footprint:
    """Conservative spill-free bound, independent of the computed output."""

    def __init__(self, prepared, config):
        work, layout = prepared.work, config.layout
        self.layout = layout
        self.active = (tuple(layout.encode(w).active for w in work.weights)
                       if config.arithmetic == "value" else work.weights > 0)
        self.row_nnz = [
            min(work.counts.shape[1], sum(int(prepared.sizes[work.bins[e]])
                                         for e in edges if self.active[e]))
            for edges in prepared.by_cell
        ]
        self.row_bytes = [layout.accumulator(n) if n else 0 for n in self.row_nnz]
        self.bin_counts = [Counter(int(work.bins[e]) for e in edges) for edges in prepared.by_cell]
        self.read_bins = [{int(work.bins[e]) for e in edges if self.active[e]}
                          for edges in prepared.by_cell]

    def required(self, group):
        fanout = Counter()
        for cell in group:
            fanout.update(self.bin_counts[cell])
        return (GROUP_HEADER + MEMBER_STATE * len(group)
                + self.layout.edge_bytes * max(fanout.values(), default=0)
                + sum(self.row_bytes[c] for c in group))


def build_plan(prepared, footprint, policy, accumulator, *, max_group=16, lookahead=32):
    """All policies use the first lookahead unassigned ordinals from each seed onward."""
    if policy == "cell_cached":
        return Plan(policy, (), True)
    if policy not in POLICIES or policy == "adaptive" or not 1 <= max_group <= 16 or lookahead < max_group:
        raise ValueError("Invalid candidate policy or search bounds")
    fixed = policy.startswith("fixed")
    limit = min(max_group, int(policy[5:])) if fixed else max_group
    groups = []
    # A forward buffer contains the lowest remaining ordinals; replenish after each group.
    unseen = iter(range(prepared.work.cell_count))
    pool = []
    while True:
        while len(pool) < lookahead and (cell := next(unseen, None)) is not None:
            pool.append(cell)
        if not pool:
            break
        seed = pool[0]
        group = [seed]
        if footprint.row_bytes[seed] > accumulator:
            return None
        remaining = set(pool[1:])
        shared_bins = footprint.read_bins[seed].copy()
        while remaining and len(group) < limit:
            if fixed:
                candidates = [min(remaining)]
            elif policy == "spatial":
                center = prepared.centers[seed]
                if center is None:
                    break
                candidates = sorted((c for c in remaining if prepared.centers[c] is not None),
                                    key=lambda c: (sum((a-b)**2 for a, b in
                                                       zip(center, prepared.centers[c])), c))
            else:
                scores = Counter()
                for b in sorted(shared_bins):
                    score = 1 if policy == "shared_count" else 16 + int(prepared.sizes[b])*footprint.layout.x_bytes
                    # Bound high-degree bins by probing the smaller side of the intersection.
                    for c in prepared.by_bin[b] & remaining:
                        if b in footprint.read_bins[c]:
                            scores[c] += score
                candidates = sorted(scores, key=lambda c: (-scores[c], c))
            chosen = next((c for c in candidates
                           if footprint.required((*group, c)) <= accumulator), None)
            if chosen is None:
                break
            group.append(chosen)
            shared_bins.update(footprint.read_bins[chosen])
            remaining.remove(chosen)
        # A singleton can use the ungrouped datapath only when the whole plan falls back.
        groups.append(tuple(sorted(group)))
        selected = set(group)
        pool = [c for c in pool if c not in selected]
    if all(len(g) == 1 for g in groups):
        return Plan("cell_cached", (), True)
    if any(footprint.required(g) > accumulator for g in groups):
        return None
    ordered = all(a[-1] < b[0] for a, b in zip(groups, groups[1:]))
    return Plan(policy, tuple(groups), ordered)
