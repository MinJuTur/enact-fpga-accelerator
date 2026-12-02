"""Replay the F18 X access path for both budgets without rerunning aggregation."""
import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp012.formats import Capacity
from experiments.exp012.validation import digest, input_signatures, patch_inputs
from experiments.exp012.whole_cell import WholeCell
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from .phase2 import ROOT


def delta_row_bytes(work):
    pointers = work.counts.indptr
    genes = work.counts.indices
    sizes = np.diff(pointers)
    # Two count bytes per entry, two bytes for the first index, then delta or escape.
    out = 2*sizes + 2*(sizes > 0) + np.maximum(sizes-1, 0)
    large = np.flatnonzero(np.diff(genes) > 255)+1
    rows = np.searchsorted(pointers, large, side="right")-1
    np.add.at(out, rows[large != pointers[rows]], 2)
    return out


class CacheReplay(WholeCell):
    def row_accesses(self, sizes, active):
        misses = np.zeros(len(sizes), dtype=np.int64)
        for e in self.schedule.order:
            b = int(self.work.bins[e])
            if self.staged != b and active[e] and b not in self.cache:
                misses[b] += 1
            self.input_row(b, int(sizes[b]), bool(active[e]))
        return misses


def replay(data_root, directory):
    details = json.loads((directory/"workload-details.json").read_text())
    run = dict(source_sha256=digest(Path(__file__)), patches={})
    with (ROOT/"results/exp013/final/condition-manifest.csv").open(newline="", encoding="utf-8") as stream:
        archive = [r for r in csv.DictReader(stream) if r["dataset"] == "development"
                   and r["policy"] == "cell_cached" and r["arithmetic"] == "value" and r["status"] == "ok"]
    for patch, evidence in details.items():
        if patch_inputs(data_root, patch) != evidence["fingerprints"]:
            raise ValueError("Replay input fingerprint differs")
        scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root, patch=patch))
        work = scopes["all"]
        order = schedule(work, xy=xy, mode="cell_cached")
        if input_signatures(work, order) != evidence["signatures"]:
            raise ValueError("Replay input or schedule differs")
        sizes = np.diff(work.counts.indptr)
        x2 = delta_row_bytes(work)
        stats = evidence["modes"]["18"]["statistics"]
        linked_rows = np.unique(work.bins)
        histogram = stats["gene_delta"]["histogram"]
        large = sum(n for d, n in histogram.items() if int(d) > 255)
        expected = (2*stats["linked_nnz"] + 2*stats["first_gene"]["n"]
                    + stats["gene_delta"]["n"] + 2*large)
        if int(x2[linked_rows].sum()) != expected:
            raise ValueError("X2 row-size projection differs from workload totals")
        refs = {int(r["budget_kib"]): r for r in archive if r["patch"] == patch}
        first = next(iter(refs.values()))
        fixed_keys = ("schedule_control_b", "address_index_b", "output_b")
        if any(int(r["peak_accumulator"]) > 47952 or any(int(r[k]) != 0 for k in
               ("partial_read_b", "partial_write_b", "output_reorder_b"))
               or any(first[k] != r[k] for k in fixed_keys) for r in refs.values()):
            raise ValueError("Cannot project budget-independent B3 ledger")
        fixed = sum(int(first[k]) for k in fixed_keys)
        run["patches"][patch] = {}
        for budget in (64, 512):
            config = baseline_config(Capacity.partition(budget*1024, "1/4", metadata=True), "value")
            model = CacheReplay(work, order, config)
            active = [config.layout.encode(w).active for w in work.weights]
            misses = model.row_accesses(sizes, active)
            payload, pointer = int(misses @ sizes)*6, int(misses.sum())*16
            if payload != model.ledger.size("input_read") or pointer != model.ledger.size("x_pointer_read"):
                raise ValueError("Miss replay disagrees with B3 ledger")
            kernel = fixed+payload+pointer
            if budget in refs:
                ref = refs[budget]
                if (payload, pointer, kernel) != tuple(int(ref[k]) for k in
                        ("x_payload_b", "x_pointer_b", "kernel_dram_b")):
                    raise ValueError("Replay differs from archived F18 budget")
            run["patches"][patch][str(budget)] = dict(
                source="EXP-013 value ledger + F18 X replay" if budget in refs else
                "F18 X replay + fixed terms from opposite-budget EXP-013 value",
                kernel_dram_b=kernel, x_payload_b=payload, x_pointer_b=pointer,
                x2_payload_b=int(misses @ x2), schedule_control_b=int(first["schedule_control_b"]),
                pcie_d2h=int(first["pcie_d2h"]), dma_dma_readback=int(first["dma_dma_readback"]),
                x_misses=int(misses.sum()))
        print(f"{patch}: 64/512 KiB F18 X cache replay passed", flush=True)
    with (directory/"cache-replay.json").open("x", encoding="utf-8") as f:
        json.dump(run, f, indent=2)
        f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        replay(args.data_root, args.directory)


if __name__ == "__main__":
    main()
