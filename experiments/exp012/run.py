"""Command line for the format-aware models and Legacy regression."""
import argparse
from dataclasses import asdict
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

import numpy as np
import psutil
from threadpoolctl import threadpool_info, threadpool_limits

from .formats import Capacity, Layout
from .key_slot import SlotScenario, simulate_key_slots
from .validation import compare_exp011, digest, input_signatures, patch_inputs, validate_csr
from .whole_cell import Scenario, simulate
from .workload import load_assignment_c, load_legacy, schedule


def provenance():
    root = Path(__file__).resolve().parents[2]

    def git(*args):
        return subprocess.check_output(["git", "-c", f"safe.directory={root.as_posix()}", *args], cwd=root)

    paths = sorted(Path(__file__).parent.glob("*.py")) + sorted(Path(__file__).parent.glob("*.json"))
    paths.extend(root / name for name in (
        "src/memory_model.py", "src/enact_data.py", "src/extract_counts.py",
        "experiments/exp010/assignment.py", "experiments/exp010/validation.py",
        "experiments/exp011/inputs.py",
    ))
    sources = {}
    for path in paths:
        rel = path.relative_to(root).as_posix()
        item = {"working_tree_sha256": digest(path)}
        if subprocess.run(["git", "-c", f"safe.directory={root.as_posix()}", "cat-file", "-e", f"HEAD:{rel}"],
                          cwd=root, capture_output=True).returncode == 0:
            blob = git("show", f"HEAD:{rel}")
            item["git_blob_sha256"] = sha256(blob).hexdigest()
            item["equals_git_blob_after_crlf_to_lf"] = path.read_bytes().replace(b"\r\n", b"\n") == blob
        sources[rel] = item
    threads = [{k: entry.get(k) for k in ("internal_api", "num_threads", "version")} for entry in threadpool_info()]
    return dict(git_head=git("rev-parse", "HEAD").decode().strip(),
                git_status=git("--no-optional-locks", "status", "--short", "--branch").decode().strip(),
                python=platform.python_version(), interpreter=Path(sys.executable).parent.parent.name,
                os=platform.platform(), cpu=platform.processor(), cores=psutil.cpu_count(logical=False),
                logical_cpus=psutil.cpu_count(), ram_bytes=psutil.virtual_memory().total, threads=threads,
                thread_environment={k: os.environ.get(k) for k in (
                    "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")},
                packages={name: version(name) for name in (
                    "numpy", "scipy", "pandas", "shapely", "h5py", "anndata", "geopandas", "psutil", "threadpoolctl")},
                source_hashes=sources, seed=None)


def regress(args):
    if args.patch != "patch_3_2":
        raise ValueError("Phase 1 reference applies to patch_3_2")
    phase1 = args.phase1
    saved = json.loads((phase1 / "input-validation.json").read_text(encoding="utf-8"))
    prefixes = dict(bins="bins", cells="cells", reference="area_assign", lookup="area_lookup")
    hashes = {name: digest(args.data_root / f"{prefix}_{args.patch}.csv") for name, prefix in prefixes.items()}
    hashes["npz"] = digest(args.counts_npz or args.data_root / f"{args.patch}_raw_counts.npz")
    if hashes != saved["sample_sha256"]:
        raise ValueError("Input SHA-256 differs from Phase 1")
    target = phase1 / "confirmed/exp005.json"
    expected = json.loads(target.read_text(encoding="utf-8"))["results"]
    workloads, xy = load_legacy(args)
    rows = []
    for scope, work in workloads.items():
        orders = {mode: schedule(work, xy=xy, mode=mode) for mode in ("row", "tile32", "cell")}
        for target_row in expected[scope]:
            mode, budget, cache = (target_row[k] for k in ("mode", "budget_kib", "cache_bytes"))
            config = Scenario("B0", Capacity(budget*1024, cache, budget*1024 - cache))
            result = simulate(work, orders["cell" if mode == "cell_cached" else mode], config)
            actual = result.get("traffic", {})
            differences = {k: {"expected": target_row[k], "actual": actual.get(k)}
                           for k in ("input_read", "partial_read", "partial_write", "final_write", "total")
                           if actual.get(k) != target_row[k]}
            print(f"{scope} {budget} KiB {mode}: {'FAIL' if differences else 'PASS'}", flush=True)
            rows.append(dict(scope=scope, mode=mode, budget_kib=budget, cache_bytes=cache,
                             status=result["status"], traffic=actual, differences=differences,
                             capacity_checks=result["capacity_checks"], peak=result["peak"]))
    keys = {(r["scope"], r["budget_kib"], r["mode"]) for r in rows}
    expected_keys = {(scope, budget, mode) for scope, budgets in (
        ("all", (64, 256, 512)), ("reference", (4, 8, 16, 32)))
        for budget in budgets for mode in ("row", "tile32", "cell", "cell_cached")}
    passed = (len(rows) == 28 and keys == expected_keys and
              all(not r["differences"] and r["cache_bytes"] ==
                  (r["budget_kib"]*256 if r["mode"] == "cell_cached" else 0) for r in rows))
    return dict(passed=passed, patch=args.patch, sample_sha256=hashes, reference_sha256=digest(target), rows=rows,
                command="python -B -m experiments.exp012.run --stage B0 --phase1 <phase1> --data-root <sample> --output <new-json>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("B0", "B1", "B2", "B3", "C"), required=True)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--patch", default="patch_3_2")
    parser.add_argument("--counts-npz", type=Path)
    parser.add_argument("--phase1", type=Path, help="Run the 28-condition B0 regression")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scope", choices=("all", "reference"), default="all")
    parser.add_argument("--schedule", choices=("row", "tile16", "tile32", "tile64", "cell", "cell_cached"), default="row")
    parser.add_argument("--budget-kib", type=int, default=64)
    parser.add_argument("--cache-fraction")
    parser.add_argument("--format", choices=("F18", "F23", "FP32"), default="F18")
    parser.add_argument("--aligned-x", action="store_true")
    parser.add_argument("--aligned-edges", action="store_true")
    parser.add_argument("--finish-early", action="store_true")
    parser.add_argument("--full-x", action="store_true")
    parser.add_argument("--value", action="store_true")
    parser.add_argument("--legacy-widths", action="store_true")
    parser.add_argument("--x-width", type=int)
    parser.add_argument("--partial-width", type=int)
    parser.add_argument("--output-width", type=int)
    parser.add_argument("--staging-bytes", type=int)
    parser.add_argument("--fifo-bytes", type=int)
    parser.add_argument("--ablation", choices=("B2a", "B2b", "B2c"))
    parser.add_argument("--finalization", choices=("temp_rows_then_csr", "ordered_direct_csr", "host_symbolic_scatter"))
    parser.add_argument("--slot-policy", choices=("fifo", "lru"))
    parser.add_argument("--fixed-slots", type=int)
    args = parser.parse_args()
    if args.phase1 and args.stage != "B0":
        parser.error("--phase1 requires B0")
    if args.counts_npz and args.stage != "B0":
        parser.error("--counts-npz requires B0")
    if args.output.exists():
        parser.error("Output already exists")
    with threadpool_limits(limits=1):
        if args.phase1:
            result = regress(args)
        else:
            fraction = args.cache_fraction or ("1/4" if args.schedule == "cell_cached" else "0")
            physical = args.stage in {"B2", "B3", "C"} and args.ablation not in {"B2a", "B2b"}
            try:
                if not physical and (args.staging_bytes is not None or args.fifo_bytes is not None):
                    raise ValueError("Reserve knobs require B2c or B3")
                cap = Capacity.partition(args.budget_kib*1024, fraction, metadata=physical,
                                         staging=args.staging_bytes, fifo=args.fifo_bytes)
                layout = Layout(args.format, args.aligned_x, args.aligned_edges)
                arithmetic = "value" if args.value else "support"
                if args.stage == "C":
                    if (args.ablation or args.legacy_widths or any(v is not None for v in
                            (args.x_width, args.partial_width, args.output_width)) or
                            args.finalization not in (None, "host_symbolic_scatter")):
                        raise ValueError("Model C requires its slot layout and host_symbolic_scatter")
                    config = SlotScenario(cap, layout, args.slot_policy or "fifo", args.finish_early,
                                          arithmetic, not args.full_x, args.fixed_slots)
                else:
                    if args.slot_policy is not None or args.fixed_slots is not None:
                        raise ValueError("Slot settings require Model C")
                    config = Scenario(args.stage, cap, layout, args.finish_early, not args.full_x,
                                      arithmetic, args.legacy_widths, args.x_width, args.partial_width,
                                      args.output_width, args.ablation, args.finalization or "temp_rows_then_csr")
                result = run_patch(args, config)
            except ValueError as exc:
                parser.error(str(exc))
            if isinstance(config, SlotScenario):
                details = dict(finalization="host_symbolic_scatter", slot_layout=config.slots)
                pe = config.slots
            else:
                pe = layout.pe_width(cap.accumulator)
                details = {
                              "effective_ablation": args.ablation or {
                                  "B0": "B0", "B1": "B1", "B2": "B2c", "B3": "B3b" if config.finish else "B3a"
                              }[config.stage],
                              "finalization": config.finalization if config.explicit else "legacy_reclassify",
                              "effective_entry_bytes": dict(x=config.x_bytes, partial=config.partial_bytes,
                                                            output=config.output_bytes, schedule=layout.edge_bytes)
                }
            result.update(stage=args.stage, patch=args.patch, scope=args.scope, schedule=args.schedule,
                          format=args.format, pe=pe, configuration=asdict(config) | details | {
                              "arithmetic_mode": config.arithmetic, "x_placement": "linked" if config.linked else "full",
                              "cache_fraction_of_usable_requested": str(Fraction(fraction))
                          })
        result["provenance"] = provenance()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return 0 if result.get("passed", result.get("status") == "ok") else 1


def run_patch(args, config):
    key_slots = isinstance(config, SlotScenario)
    assignment_c = key_slots or config.stage != "B0"
    files = patch_inputs(args.data_root, args.patch) if assignment_c else None
    loader = load_assignment_c if assignment_c else load_legacy
    workloads, xy = loader(args)
    work = workloads[args.scope]
    order = schedule(work, xy=xy, mode=args.schedule)
    evidence = input_signatures(work, order)
    if assignment_c:
        evidence["source_files"] = files
        evidence["exp011"] = compare_exp011(work, args.patch, args.scope, evidence)
    result = (simulate_key_slots(work, order, config) if key_slots else
              simulate(work, order, config, capture_csr=assignment_c))
    result["input_validation"] = evidence
    if "csr" in result:
        validation = validate_csr(work, order, config, result.pop("csr"))
        validation["statistics_match"] = result["arithmetic_statistics"] == validation["reference_statistics"]
        validation["passed"] &= validation["statistics_match"]
        if config.arithmetic == "support":
            validation["matches_exp011_float64_nnz"] = (
                validation["output_nnz"] == evidence["exp011"]["expected_float64_output_nnz"])
            validation["passed"] &= validation["matches_exp011_float64_nnz"]
        result["output_validation"] = validation
        result["output_nnz"] = validation["output_nnz"]
        result["passed"] = validation["passed"]
    return result


if __name__ == "__main__":
    raise SystemExit(main())
