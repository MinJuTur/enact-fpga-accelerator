"""Phase 8-A: run the Phase 7-A bounded A kernel on the 54 sealed holdout A conditions (post-hoc verification).

The holdout results were known before this run. Nothing here changes the frozen Phase 7-A structure, the cache, the
slot count or the entry limit, and it is not an independent holdout evaluation.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from time import perf_counter_ns

import numpy as np
import psutil

from experiments.exp010.validation import fingerprint
from experiments.exp012.validation import independent_csr
from experiments.exp015.host import prepare_patch

from .bounded_cell_index import (BoundedCellIndex, BoundedCellKernel, EMPTY, MULTIPLIER)
from .evaluation_protocol import digest, runtime_case
from .integrated_host import audit, encode
from .integrated_kernel import INGRESS_BOUND
from .integrated_output import pack, unpack
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase3 import validate
from .phase5 import PRIOR, RAW, REPO, patch_inputs, read, save, verify_prepared
from .phase6b import matrix_rows, path_for, preflight

SOURCE = Path(__file__).parent
PROTOCOL = SOURCE / "phase8a_protocol.json"
DEST = RAW / "exp019-phase8a"
MAIN6B = RAW / "exp019-phase6b/frozen/main"
HOST6B = RAW / "exp019-phase6b/frozen/host"
PEAK_KEYS = {"peak_accumulator", "peak_total_baseline_bytes", "peak_io_bytes"}
REPLAY_CASES = ("patch_2_1-A-F18-B0-M0-4B", "patch_1_5-A-F23-C3-M1-5B", "patch_6_3-A-F23-B0-M0-8B",
                "patch_5_1-A-F18-C3-M1-4B")
PHASE7A_SOURCES = ("bounded_cell_drain.py", "bounded_cell_index.py", "phase7a.py", "phase7a_protocol.json",
                   "cell_cost_audit.py", "phase7a_report.py", "test_bounded_cell.py")
RUN_SOURCES = ("phase8a.py", "phase8a_fixtures.py", "phase8a_protocol.json", "bounded_cell_index.py",
               "bounded_cell_drain.py", "integrated_kernel.py", "integrated_host.py", "integrated_output.py",
               "cost_model.py", "phase5.py", "phase6b.py")


class ProbeHistogramIndex(BoundedCellIndex):
    """Same arithmetic as BoundedCellIndex.apply, additionally recording every probe length."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_hist = {}
        self.find_hist = {}

    def find(self, gene):
        slot, probes = super().find(gene)
        self.find_hist[probes] = self.find_hist.get(probes, 0) + 1
        return slot, probes

    def apply(self, row, weight):
        s = self.stats
        xs = row["count"].astype(np.int64)
        bypass = bool(weight.exact or weight.rounded)
        products = (xs << self.fraction) if bypass else xs * int(weight.q)
        keys, values, flags = self.keys, self.values, self.flags
        mask, shift, maximum = self.mask, self.shift, self.maximum
        hist = self.apply_hist
        probes_total = hits = inserts = longest = 0
        for gene, product in zip(row["gene"].tolist(), products.tolist()):
            if product == 0:
                continue
            slot = ((gene * MULTIPLIER) & 0xFFFFFFFF) >> shift
            probes = 1
            key = keys[slot]
            while key != gene and key != EMPTY:
                slot = (slot + 1) & mask
                probes += 1
                key = keys[slot]
            hist[probes] = hist.get(probes, 0) + 1
            probes_total += probes
            if probes > longest:
                longest = probes
            if key == EMPTY:
                if self.n >= self.max_entries:
                    raise AssertionError("Index entry limit exceeded after the spill pre-check")
                keys[slot] = gene
                value, flag = 0, False
                self.n += 1
                self.bitmap.set(gene)
                inserts += 1
            else:
                value, flag = values[slot], flags[slot]
                hits += 1
            total = value + product
            if total > maximum:
                values[slot], flags[slot] = maximum, True
            else:
                values[slot], flags[slot] = total, flag
        s["contributions"] += hits + inserts
        s["lookup_probes"] += probes_total
        s["hits"] += hits
        s["inserts"] += inserts
        s["bitmap_sets"] += inserts
        s["entry_writes"] += hits + inserts
        if longest > s["max_probe"]:
            s["max_probe"] = longest
        if self.n > s["peak_entries"]:
            s["peak_entries"] = self.n


class HistogramKernel(BoundedCellKernel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        old = self.cell_index
        self.cell_index = ProbeHistogramIndex(self.layout, slots=old.slots, max_entries=old.max_entries,
                                              genes=old.bitmap.genes)


def protocol_digest():
    return sha256(PROTOCOL.read_bytes()).hexdigest()


def phase7a_unchanged():
    expected = read(PRIOR / "phase7a/manifest.json")["new_sources"]
    return {n: digest(SOURCE / n) == expected[n] for n in PHASE7A_SOURCES if n in expected}


def fixed_structure(result, detail):
    peak = result["peak"]
    others = sum(peak[k] for k in ("cache", "staging", "fifo", "io", "pe"))
    return others + detail["base_control"] + detail["fixed_index_bytes"] + INGRESS_BOUND, others


def run_condition(prepared, row, references, protocol_inputs):
    case = runtime_case(row)
    _, _, f, fmt, memory, width = case
    patch = row["patch"]
    start = perf_counter_ns()
    data, order, _, prep_ns = encode(prepared, f, fmt)
    active = audit(data, prepared, order, f)
    if f not in references:
        reference = independent_csr(prepared.work, order, f"F{f}", "value")[0]
        historic = read(RAW / "exp019-phase2b/main" / patch / f"f{f}.json")
        hashes = validate(reference, reference)
        csr = json.loads(historic["csr"])
        equal([hashes[k] for k in ("indptr", "indices", "values")], [csr[k] for k in ("indptr", "indices", "data")],
              "Phase 2-B oracle")
        equal(int(np.count_nonzero(reference["overflow"])), historic["overflow"], "Phase 2-B overflow")
        references[f] = reference
    reference = references[f]
    kernel = HistogramKernel(data, f, width, memory)
    kernel_start = perf_counter_ns()
    result = kernel.run()
    kernel_ns = perf_counter_ns() - kernel_start
    demand = kernel.demands(result)
    shape = prepared.work.cell_count, prepared.work.counts.shape[1]
    demand["row_retire"] = shape[0]
    direct = validate(result["csr"], reference)
    payload = pack(result["csr"], shape, f, width)
    post_start = perf_counter_ns()
    restored = unpack(payload, shape, f, width)
    post_ns = perf_counter_ns() - post_start
    hashes = validate(restored, reference)
    equal(direct, hashes, "Direct and wire CSR")
    equal(demand["active_contributions"], active, "emitted active contributions")
    equal(demand["output_nnz"], len(restored["indices"]), "emitted output count")
    equal(len(payload), demand["d2h_bytes"], "actual D2H bytes")
    equal(sum(result["live"].values()), 0, "remaining state")
    equal(int(restored["overflow"].sum()), 0, "I11 overflow")
    ledger = kernel.index_ledger()
    if not kernel.spilled_cells:
        equal(ledger["inserts"], len(restored["indices"]), "Inserted entries equal output entries")
    ix = kernel.cell_index
    live_peak = result["peak"]["total"] + INGRESS_BOUND
    fixed_peak, others = fixed_structure(result, kernel.partition_detail)
    if fixed_peak > 65536 or live_peak > 65536 or result["peak"]["io"] + INGRESS_BOUND > kernel.config.capacity.io:
        raise ValueError("Bounded SRAM capacity exceeded")
    old = read(path_for(MAIN6B, row))
    equal(old["status"], "PASS", "Reference status")
    compare = {k: (demand[k], old["d"][k]) for k in old["d"] if k not in PEAK_KEYS and demand.get(k) != old["d"][k]}
    extra = dict(events=(result["events"], old["events"]), cache=(kernel.access_hash.hexdigest(), old["cache_sha256"]),
                 packet=(sha256(data).hexdigest(), old["packet_sha256"]),
                 output=(sha256(payload).hexdigest(), old["output_sha256"]), csr=(hashes, old["hashes"]),
                 overflow=(int(restored["overflow"].sum()), old["overflow"]))
    compare |= {k: (a, b) for k, (a, b) in extra.items() if a != b}
    if compare:
        raise ValueError("Reference ledger changed: " + ", ".join(sorted(compare)))
    record = dict(patch=patch, case_id=row["case_id"], row=row, case=["bounded", "A", f, fmt, memory, width], status="PASS",
                  hashes=hashes, d=demand, index=ledger, partition=kernel.partition_detail, peak=result["peak"],
                  live_peak=live_peak, fixed_structure_peak=fixed_peak, others_peak=others, reference_ledger_match=True,
                  compared_with_phase6b=["d"] + list(extra), packet_sha256=sha256(data).hexdigest(),
                  cache_sha256=kernel.access_hash.hexdigest(), output_sha256=sha256(payload).hexdigest(),
                  events=result["events"], overflow=0, empty_rows=int(np.count_nonzero(np.diff(restored["indptr"]) == 0)),
                  row_nnz_max=int(np.diff(restored["indptr"]).max(initial=0)), spilled_cells=len(kernel.spilled_cells),
                  apply_probe_histogram={str(k): v for k, v in sorted(ix.apply_hist.items())},
                  drain_probe_histogram={str(k): v for k, v in sorted(ix.find_hist.items())},
                  prep_ns=prep_ns, post_ns=post_ns, kernel_ns=kernel_ns, wall_ns=perf_counter_ns() - start,
                  process_peak_wset=psutil.Process().memory_info().peak_wset)
    return record


def run_patch(root, out, patch, only, protocol_inputs):
    rows = [r for r in matrix_rows() if r["patch"] == patch and r["interface"] == "A"]
    folder = out / patch
    folder.mkdir(parents=True, exist_ok=True)
    known = read(PRIOR / "phase2b/input-fingerprints.json")[patch]
    workload = {r["patch"]: r for r in __import__("csv").DictReader(open(PRIOR / "phase2b/input-audit.csv", encoding="utf-8"))}[patch]
    prepared, references = None, {}
    for row in rows:
        if only is not None and row["case_id"] not in only:
            continue
        path = folder / (row["case_id"] + ".json")
        if path.exists():
            continue
        if prepared is None:
            prepared = prepare_patch(root, patch)
            verify_prepared(prepared, known)
            w = prepared.work
            equal((w.cell_count, *w.counts.shape, len(w.cells)),
                  tuple(int(workload[k]) for k in ("geometry_cells", "bins", "features", "edges")), "Frozen geometry")
        try:
            record = run_condition(prepared, row, references, protocol_inputs)
            equal(record["d"]["raw_contributions"], int(workload["contributions"]), "Raw contribution count")
        except (ValueError, MemoryError, AssertionError) as error:
            save(folder / (row["case_id"] + ".failure.json"), dict(case=row["case_id"], status="FAIL", detail=str(error)))
            print(row["case_id"], "FAIL", str(error), flush=True)
            continue
        save(path, record)
        print(row["case_id"], record["status"], f"{record['wall_ns'] / 1e9:.0f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--replay", action="store_true", help="rerun the protocol's representative conditions")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(DEST.resolve()):
        parser.error("Use results/tmp/exp019-phase8a")
    protocol, rows = preflight(args.data_root)
    if not all(phase7a_unchanged().values()):
        raise ValueError("Phase 7-A sources changed")
    cfg = read(PROTOCOL)
    equal(sorted(cfg["replay_cases"]), sorted(REPLAY_CASES), "Replay set")
    git = ["git", "-c", f"safe.directory={REPO.as_posix()}"]
    h5 = fingerprint({"h5": args.data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    inputs = {p: patch_inputs(args.data_root, p, h5) for p in protocol["holdouts"]}
    for p in protocol["holdouts"]:
        equal(inputs[p], protocol["input_fingerprints"][p]["files"], "Holdout input fingerprint")
    manifest = dict(protocol_sha256=protocol_digest(), sources=fingerprint({n: SOURCE / n for n in RUN_SOURCES}),
                    phase7a_protocol_sha256=digest(SOURCE / "phase7a_protocol.json"), inputs=inputs,
                    python=platform.python_version(), threads=dict.fromkeys(THREADS, "1"),
                    head=subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip())
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "manifest.json"
    if target.exists():
        equal(read(target), manifest, "Resume manifest")
    else:
        save(target, manifest)
    only = set(REPLAY_CASES) if args.replay else None
    patches = [p for p in protocol["holdouts"] if only is None or any(c.startswith(p + "-") for c in only)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks = [pool.submit(run_patch, args.data_root, args.output, p, only, inputs[p]) for p in patches]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    main()
