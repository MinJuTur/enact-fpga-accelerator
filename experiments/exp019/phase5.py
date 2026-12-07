"""Run EXP-019 development cases and preserve resumable evidence."""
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
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import independent_csr
from experiments.exp015.host import prepare_patch

from .architecture_variants import DirtyKeyKernel, canonical_packed_order
from .input_audit import REPO, csr_hash
from .integrated_host import audit, encode
from .integrated_kernel import CellKernel, INGRESS_BOUND
from .integrated_output import pack, unpack
from .interface_kernel import KeyKernel
from .interface_output import canonical
from .key_last import prepare
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase3 import validate
from .stream import array_digest


SOURCE = Path(__file__).parent
PROTOCOL = SOURCE / "phase5_protocol.json"
PRIOR = REPO / "results/exp019"
RAW = REPO / "results/tmp"


def read(path):
    return json.loads(path.read_bytes())


def save(path, record):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, sort_keys=True, indent=2), encoding="utf-8")
    tmp.replace(path)


def cases(config):
    for policy in config["policies"]:
        for fraction, width in config["precision_width"]:
            for fmt, memory in config["baseline_formats"]:
                yield ("baseline", policy, fraction, fmt, memory, width)
            yield ("control", policy, fraction, *config["control_format"], width)
    for variant in config["variants"]:
        yield (variant, variant[0], *config["variant_case"])


def case_id(case):
    group, policy, f, fmt, memory, width = case
    return f"{group}-{policy}-F{f}-{fmt}-{memory}-{width}B"


def saved_phase4():
    evidence = read(PRIOR / "phase4/manifest.json")
    main = evidence["main"]
    equal(fingerprint({name: SOURCE / name for name in main["sources"]}), main["sources"], "Phase 4 sources")
    equal(read(RAW / "exp019-phase4/main/manifest.json"), main, "Phase 4 raw manifest")
    paths = list((RAW / "exp019-phase4/main").glob("full-*.json"))
    paths += list((RAW / "exp019-phase4/main").glob("smoke-*.json"))
    equal(len(paths), 36, "Phase 4 condition count")
    if any(read(path)["status"] != "PASS" for path in paths):
        raise ValueError("Invalid Phase 4 checkpoint")
    return fingerprint({path.name: path for path in paths})


def patch_inputs(root, patch, h5):
    files = {role: root / "paper_results/chunks" / directory / f"{patch}.csv"
             for role, directory in ROLE_DIRS.items()}
    return fingerprint(files) | {"h5": h5}


def verify_prepared(prepared, prior):
    work = prepared.work
    idx = np.lexsort((work.cells, work.bins))
    equal(csr_hash(work.counts, "<u2"), prior["x"], "X CSR")
    equal(array_digest(np.column_stack((work.bins[idx], work.cells[idx])), "<u4"),
          prior["g0_edges"], "G0-D0 edges")
    equal(array_digest(work.weights[idx], "<f8"), prior["g0_weights"], "G0-D0 weights")


def run_case(prepared, patch, case, references, config):
    group, policy, f, fmt, memory, width = case
    start = perf_counter_ns()
    data, order, _, prep_ns = encode(prepared, f, fmt)
    active = audit(data, prepared, order, f)
    if f not in references:
        reference = independent_csr(prepared.work, order, f"F{f}", "value")[0]
        historic = read(RAW / "exp019-phase2b/main" / patch / f"f{f}.json")
        hashes = validate(reference, reference)
        csr = json.loads(historic["csr"])
        equal([hashes[k] for k in ("indptr", "indices", "values")],
              [csr[k] for k in ("indptr", "indices", "data")], "Phase 2-B oracle")
        equal(int(np.count_nonzero(reference["overflow"])), historic["overflow"], "Phase 2-B overflow")
        references[f] = reference
    reference = references[f]
    sideband = None
    last = {}
    if policy == "A":
        kernel = CellKernel(data, f, width, memory)
    else:
        sideband, last = prepare(data)
        equal(last["active"], active, "issued last count")
        if group in config["variants"]:
            row = config["wide_row_entries"] if group == "C-wide" else None
            kernel = DirtyKeyKernel(data, sideband, f, width, memory, policy,
                                    prepared.work.counts.shape[1], row=row)
        else:
            kernel = KeyKernel(data, sideband, f, width, memory, policy)
    kernel_start = perf_counter_ns()
    result = kernel.run()
    kernel_ns = perf_counter_ns() - kernel_start
    demand = kernel.demands(result)
    shape = prepared.work.cell_count, prepared.work.counts.shape[1]
    demand["row_retire"] = shape[0]
    if policy == "B":
        payload = bytes(kernel.records)
        decoder = canonical_packed_order if group == "B" else canonical
        restore = lambda: decoder(payload, shape, f, width)
    else:
        payload = pack(result["csr"], shape, f, width)
        restore = lambda: (unpack(payload, shape, f, width), None)
    post_start = perf_counter_ns()
    restored, temp = restore()
    post_ns = perf_counter_ns() - post_start
    hashes = validate(restored, reference)
    equal(demand["active_contributions"], active, "emitted active contributions")
    equal(demand["output_nnz"], len(restored["indices"]), "emitted output count")
    equal(len(payload), demand["d2h_bytes"], "actual D2H bytes")
    equal(len(payload), demand["output"], "device output bytes")
    equal(sum(result["live"].values()), 0, "remaining state")
    peak = result["peak"]["total"] + INGRESS_BOUND
    if peak > config["budget_bytes"] or result["peak"]["io"] + INGRESS_BOUND > kernel.config.capacity.io:
        raise ValueError("Bounded SRAM capacity exceeded")
    return dict(patch=patch, case=case, status="PASS", hashes=hashes, d=demand,
                packet_sha256=sha256(data).hexdigest(), cache_sha256=kernel.access_hash.hexdigest(),
                last_sha256=sha256(sideband).hexdigest() if sideband is not None else None,
                output_sha256=sha256(payload).hexdigest(), stats=getattr(kernel, "stats", {}),
                partition=result["capacity"] | getattr(kernel, "partition", {}), peak=result["peak"],
                bounded_peak=peak, events=result["events"], last=last,
                row_nnz_max=int(np.diff(restored["indptr"]).max(initial=0)),
                empty_rows=int(np.count_nonzero(np.diff(restored["indptr"]) == 0)),
                overflow=int(restored["overflow"].sum()), host_post_arrays=temp,
                prep_ns=prep_ns + last.get("prepare_ns", 0), post_ns=post_ns, kernel_ns=kernel_ns,
                wall_ns=perf_counter_ns() - start,
                process_peak_wset=psutil.Process().memory_info().peak_wset)


def run_patch(root, out, patch, selected, config, inputs, reuse):
    prior = read(PRIOR / "phase2b/input-fingerprints.json")[patch]
    equal(inputs, prior["files"], "Raw input fingerprints")
    folder = out / patch
    folder.mkdir(exist_ok=True)
    if all((folder / (case_id(c) + ".json")).exists() for c in selected):
        return
    prepared = None
    references = {}
    for case in selected:
        name = case_id(case)
        path = folder / (name + ".json")
        if path.exists():
            continue
        try:
            if reuse and patch == "patch_3_2" and case[0] == "baseline":
                previous = read(RAW / "exp019-phase4/main" / f"full-{name.removeprefix('baseline-')}.json")
                record = previous | dict(patch=patch, case=case, evidence="retained Phase 4")
            else:
                if prepared is None:
                    prepared = prepare_patch(root, patch)
                    verify_prepared(prepared, prior)
                record = run_case(prepared, patch, case, references, config)
        except (ValueError, MemoryError) as error:
            save(folder / (name + ".failure.json"), dict(case=case, patch=patch, status="FAIL",
                                                        detail=str(error)))
            print(patch, name, "FAIL", str(error), flush=True)
            continue
        save(path, record)
        print(patch, name, record["status"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--representative", action="store_true")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(RAW.resolve() / "exp019-phase5"):
        parser.error("Use results/tmp/exp019-phase5 for raw checkpoints")
    equal(platform.python_version(), "3.11.9", "Python")
    equal({name: os.getenv(name) for name in THREADS}, dict.fromkeys(THREADS, "1"), "Threads")
    equal(fingerprint({"reference": REF})["reference"], REF_HASH, "Reference digest")
    cfg = read(PROTOCOL)
    old = saved_phase4()
    h5 = fingerprint({"h5": args.data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    inputs = {patch: patch_inputs(args.data_root, patch, h5) for patch in cfg["patches"]}
    equal(inputs["patch_3_2"], read(PRIOR / "phase4/manifest.json")["main"]["input"], "Phase 4 raw input")
    sources = fingerprint({p.name: p for p in SOURCE.glob("*.py")
                           if p.name in {"phase5.py", "architecture_variants.py"}
                           or p.name.startswith(("interface_", "integrated_", "key_last"))})
    sources["phase5_protocol.json"] = sha256(PROTOCOL.read_bytes()).hexdigest()
    manifest = dict(protocol=sources["phase5_protocol.json"], sources=sources, inputs=inputs,
                    phase4_checkpoints=old, python=platform.python_version(), threads=dict.fromkeys(THREADS, "1"),
                    head=subprocess.check_output(["git", "-c", f"safe.directory={REPO.as_posix()}",
                                                  "rev-parse", "HEAD"], text=True).strip(),
                    representative=args.representative)
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "manifest.json"
    if target.exists():
        equal(manifest, read(target), "Resume manifest")
    else:
        save(target, manifest)
    patches = cfg["patches"][:1] if args.representative else cfg["patches"]
    selected = list(cases(cfg))
    if args.representative:
        names = {"baseline-A-F18-B0-M0-4B", "baseline-B-F18-B0-M0-4B",
                 "baseline-C-F23-C3-M1-5B", "C-wide-C-F18-B0-M0-4B"}
        selected = [case for case in selected if case_id(case) in names]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks = [pool.submit(run_patch, args.data_root, args.output, patch, selected, cfg,
                             inputs[patch], not args.representative) for patch in patches]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    main()
