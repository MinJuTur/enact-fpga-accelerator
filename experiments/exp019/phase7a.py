"""Phase 7-A: run the bounded-index interface A on the development cohort and compare with preserved records."""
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

from .bounded_cell_index import BoundedCellKernel
from .integrated_host import audit, encode
from .integrated_kernel import INGRESS_BOUND
from .integrated_output import pack, unpack
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase3 import validate
from .phase5 import PRIOR, RAW, REPO, patch_inputs, read, save, verify_prepared

SOURCE = Path(__file__).parent
PROTOCOL = SOURCE / "phase7a_protocol.json"
OLD_DEV = RAW / "exp019-phase5/development-v2"
DEST = RAW / "exp019-phase7a"
PATCHES = ("patch_3_2", "patch_3_5", "patch_5_5", "patch_1_2")
PRIMARY = ((18, "B0", "M0", 4), (18, "C3", "M1", 4), (23, "B0", "M0", 8), (23, "C3", "M1", 8),
           (23, "B0", "M0", 5), (23, "C3", "M1", 5))
CONTROLS = ((18, "B0", "M1", 4), (23, "B0", "M1", 8), (23, "B0", "M1", 5))
REPLAY = (("patch_3_2", (18, "B0", "M0", 4)), ("patch_3_5", (23, "C3", "M1", 5)), ("patch_5_5", (23, "B0", "M0", 8)))
PEAK_KEYS = {"peak_accumulator", "peak_total_baseline_bytes", "peak_io_bytes"}
SOURCES = ("bounded_cell_index.py", "bounded_cell_drain.py", "phase7a.py", "phase7a_protocol.json",
           "integrated_kernel.py", "integrated_host.py", "integrated_output.py", "cost_model.py", "phase5.py")


def case_name(case, control):
    f, fmt, memory, width = case
    return f"{'bounded-control' if control else 'bounded'}-A-F{f}-{fmt}-{memory}-{width}B"


def old_name(case, control):
    f, fmt, memory, width = case
    return f"{'control' if control else 'baseline'}-A-F{f}-{fmt}-{memory}-{width}B"


def selected_cases():
    return [(c, False) for c in PRIMARY] + [(c, True) for c in CONTROLS]


def protocol_digest():
    return sha256(PROTOCOL.read_bytes()).hexdigest()


def fixed_structure_peak(result, detail):
    """Component peaks plus the full table, bitmap and index control, plus the 84 B ingress bound."""
    peak = result["peak"]
    others = sum(peak[k] for k in ("cache", "staging", "fifo", "io", "pe"))
    base_control = detail["base_control"]
    return others + base_control + detail["fixed_index_bytes"] + INGRESS_BOUND, others


def run_case(prepared, patch, case, control, references, project):
    f, fmt, memory, width = case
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
    kernel = BoundedCellKernel(data, f, width, memory, project_sorted=project)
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
    ledger = kernel.index_ledger()
    if not kernel.spilled_cells:
        equal(ledger["inserts"], len(restored["indices"]), "Inserted entries equal output entries")
    live_peak = result["peak"]["total"] + INGRESS_BOUND
    fixed_peak, others = fixed_structure_peak(result, kernel.partition_detail)
    if fixed_peak > 65536 or live_peak > 65536 or result["peak"]["io"] + INGRESS_BOUND > kernel.config.capacity.io:
        raise ValueError("Bounded SRAM capacity exceeded")
    old = read(OLD_DEV / patch / (old_name(case, control) + ".json"))
    compare = {k: (demand[k], old["d"][k]) for k in old["d"] if k not in PEAK_KEYS and demand.get(k) != old["d"][k]}
    extra = dict(events=(result["events"], old.get("events")), cache=(kernel.access_hash.hexdigest(), old.get("cache_sha256")),
                 packet=(sha256(data).hexdigest(), old["packet_sha256"]), output=(sha256(payload).hexdigest(), old["output_sha256"]),
                 csr=(hashes, old["hashes"]))
    compare |= {k: (a, b) for k, (a, b) in extra.items() if b is not None and a != b}
    compared = ["d"] + [k for k, (a, b) in extra.items() if b is not None]
    if compare:
        raise ValueError("Reference ledger changed: " + ", ".join(sorted(compare)))
    return dict(patch=patch, case=[("bounded-control" if control else "bounded"), "A", f, fmt, memory, width],
                status="PASS", hashes=hashes, d=demand, index=ledger, partition=kernel.partition_detail,
                peak=result["peak"], live_peak=live_peak, fixed_structure_peak=fixed_peak, others_peak=others,
                reference_ledger_match=True, compared_with_phase5=compared, packet_sha256=sha256(data).hexdigest(),
                cache_sha256=kernel.access_hash.hexdigest(), output_sha256=sha256(payload).hexdigest(),
                events=result["events"], overflow=int(restored["overflow"].sum()),
                empty_rows=int(np.count_nonzero(np.diff(restored["indptr"]) == 0)),
                row_nnz_max=int(np.diff(restored["indptr"]).max(initial=0)),
                spilled_cells=len(kernel.spilled_cells), prep_ns=prep_ns, post_ns=post_ns, kernel_ns=kernel_ns,
                wall_ns=perf_counter_ns() - start, process_peak_wset=psutil.Process().memory_info().peak_wset)


def run_patch(root, out, patch, inputs, only):
    folder = out / patch
    folder.mkdir(parents=True, exist_ok=True)
    prior = read(PRIOR / "phase2b/input-fingerprints.json")[patch]
    equal(inputs, prior["files"], "Raw input fingerprints")
    prepared, references = None, {}
    for case, control in selected_cases():
        name = case_name(case, control)
        path = folder / (name + ".json")
        if only is not None and (patch, case) not in only:
            continue
        if path.exists():
            continue
        if prepared is None:
            prepared = prepare_patch(root, patch)
            verify_prepared(prepared, prior)
        project = patch == "patch_3_2" and case == (18, "B0", "M0", 4) and not control
        try:
            record = run_case(prepared, patch, case, control, references, project)
        except (ValueError, MemoryError, AssertionError) as error:
            save(folder / (name + ".failure.json"), dict(case=name, patch=patch, status="FAIL", detail=str(error)))
            print(patch, name, "FAIL", str(error), flush=True)
            continue
        save(path, record)
        print(patch, name, record["status"], f"{record['wall_ns'] / 1e9:.0f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--replay", action="store_true", help="rerun the three representative conditions")
    parser.add_argument("--only-patch", default=None)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(DEST.resolve()):
        parser.error("Use results/tmp/exp019-phase7a")
    equal(platform.python_version(), "3.11.9", "Python")
    equal({name: os.getenv(name) for name in THREADS}, dict.fromkeys(THREADS, "1"), "Threads")
    equal(fingerprint({"reference": REF})["reference"], REF_HASH, "Reference digest")
    h5 = fingerprint({"h5": args.data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    inputs = {p: patch_inputs(args.data_root, p, h5) for p in PATCHES}
    git = ["git", "-c", f"safe.directory={REPO.as_posix()}"]
    manifest = dict(protocol_sha256=protocol_digest(), sources=fingerprint({n: SOURCE / n for n in SOURCES}),
                    inputs=inputs, python=platform.python_version(), threads=dict.fromkeys(THREADS, "1"),
                    head=subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip())
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "manifest.json"
    if target.exists():
        equal(read(target), manifest, "Resume manifest")
    else:
        save(target, manifest)
    patches = [args.only_patch] if args.only_patch else list(PATCHES)
    only = set(REPLAY) if args.replay else None
    patches = [p for p in patches if only is None or any(p == r[0] for r in only)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks = [pool.submit(run_patch, args.data_root, args.output, p, inputs[p], only) for p in patches]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    main()
