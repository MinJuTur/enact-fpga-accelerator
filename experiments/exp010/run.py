"""Validate and profile ENACT weighted-by-area assignment (EXP-010)."""
import argparse
import csv
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from time import perf_counter_ns

THREAD_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
KERNEL_STAGES = ("anndata_expansion", "sparse_multiply", "groupby_accumulation",
                 "w_build", "spmm")
MODULE = "experiments.exp010.run"
PACKAGES = ("numpy", "scipy", "pandas", "shapely", "geopandas",
            "anndata", "h5py", "psutil", "threadpoolctl")


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def git_metadata():
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    return {"git_commit": git("rev-parse", "HEAD"),
            "git_dirty": bool(git("status", "--porcelain"))}


def worker(args, paths):
    import pandas as pd
    import psutil
    from threadpoolctl import threadpool_info

    from .assignment import assign, stage
    from .validation import prepare, reference_features

    features = reference_features(paths) if args.gene_mode == "reference" else None
    args.output_root.mkdir(exist_ok=False)
    process = psutil.Process()
    rss_start = process.memory_info().rss
    timings = {}
    started = perf_counter_ns()
    bins, cells, counts, names = prepare(paths, features, timings)
    result = assign(args.worker, bins, cells, counts, timings, inspect_areas=False)
    without_output = perf_counter_ns() - started
    if result.matrix.shape[0] * result.matrix.shape[1] * 16 > psutil.virtual_memory().available:
        raise MemoryError("Insufficient available RAM for dense CSV output")
    with stage(timings, "dense_conversion"):
        table = pd.DataFrame(result.matrix.toarray(), columns=names)
    with stage(timings, "csv_save"):
        table.to_csv(args.output_root / "assignment.csv", chunksize=256)
    total = perf_counter_ns() - started
    peak = getattr(process.memory_info(), "peak_wset", None)
    pools = threadpool_info()
    if not pools or any(pool["num_threads"] != 1 for pool in pools):
        raise RuntimeError("Worker did not load one-thread BLAS pools")
    for pool in pools:
        pool.pop("filepath", None)
    stages = dict(timings)
    stages.update(kernel=sum(timings.get(key, 0) for key in KERNEL_STAGES),
                  assignment_without_output=without_output, assignment=total,
                  unattributed=total - sum(timings.values()))
    write_json(args.output_root / "worker.json", {
        "stages_ns": stages, "rss_start_bytes": rss_start, "peak_working_set_bytes": peak,
        "threadpools": pools,
    })


def summarize(results):
    grouped = {}
    for row in results:
        if not row["warmup"]:
            grouped.setdefault((row["method"], row["stage"]), []).append(row["elapsed_ns"])
    medians = {key: statistics.median(values) for key, values in grouped.items()}
    return [
        dict(method=method, stage=name, n=len(values), median_ns=medians[method, name],
             min_ns=min(values), max_ns=max(values),
             speedup_vs_a=(medians["A", name] / medians[method, name]
                           if medians.get(("A", name)) is not None
                           and medians[method, name] else None),
             speedup_vs_b=(medians["B", name] / medians[method, name]
                           if medians.get(("B", name)) is not None
                           and medians[method, name] else None))
        for (method, name), values in sorted(grouped.items())
    ]


def assignment_hashes(output_root, runs):
    from hashlib import file_digest

    entries = []
    for run_id, (method, warmup) in enumerate(runs, 1):
        path = output_root / f"{run_id:03d}-{method}" / "assignment.csv"
        with path.open("rb") as stream:
            sha256 = file_digest(stream, "sha256").hexdigest()
        entries.append(dict(run_id=run_id, method=method, warmup=warmup, sha256=sha256,
                            matches_first_run=not entries or sha256 == entries[0]["sha256"]))
    return {"all_outputs_identical": all(entry["matches_first_run"] for entry in entries),
            "runs": entries}


def benchmark(args):
    runs = [(method, warmup) for warmup, count in ((True, args.warmup),
                                                   (False, args.repeats))
            for _ in range(count) for method in args.methods]
    randomizer = random.Random(args.seed)
    split = args.warmup * len(args.methods)
    for region in (slice(0, split), slice(split, None)):
        group = runs[region]
        randomizer.shuffle(group)
        runs[region] = group

    results = []
    for index, (method, warmup) in enumerate(runs, 1):
        directory = args.output_root / f"{index:03d}-{method}"
        command = [sys.executable, "-m", MODULE, "--worker", method,
                   "--data-root", str(args.data_root), "--patch", args.patch,
                   "--gene-mode", args.gene_mode, "--output-root", str(directory)]
        if args.counts_npz:
            command.extend(["--counts-npz", str(args.counts_npz)])
        subprocess.run(command, check=True)
        report = json.loads((directory / "worker.json").read_text(encoding="utf-8"))
        for name, elapsed in report["stages_ns"].items():
            results.append(dict(method=method, patch=args.patch, gene_mode=args.gene_mode,
                                run_id=index, warmup=warmup, stage=name, elapsed_ns=elapsed,
                                rss_start_bytes=report["rss_start_bytes"],
                                peak_working_set_bytes=report["peak_working_set_bytes"]))
        write_csv(args.output_root / "timing_runs.csv", results)
    write_csv(args.output_root / "summary.csv", summarize(results))
    # Defer all hashing until after the last worker, so it cannot affect
    # any worker's timing, peak working set, or file-cache conditions.
    hashes = assignment_hashes(args.output_root, runs)
    write_json(args.output_root / "assignment_hashes.json", hashes)
    if not hashes["all_outputs_identical"]:
        print("Worker CSV bytes differ. See assignment_hashes.json.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--counts-npz", type=Path)
    parser.add_argument("--patch", default="patch_3_2")
    parser.add_argument("--gene-mode", choices=("reference", "full"), default="reference")
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--measure", action="store_true", help="Measure after accuracy passes")
    parser.add_argument("--methods", choices=("A", "B", "C"), nargs="+", default=list("ABC"))
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--worker", choices=("A", "B", "C"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.measure and (args.warmup < 1 or args.repeats < 3 or
                         len(set(args.methods)) != len(args.methods)):
        parser.error("Measurement requires >=1 warmup, >=3 repeats and distinct methods")
    for name in THREAD_ENV:
        os.environ[name] = "1"

    from .validation import fingerprint, input_paths, validate

    paths = input_paths(args.data_root, args.patch, args.counts_npz)
    if args.worker:
        worker(args, paths)
        return

    import psutil
    import shapely

    metadata = {
        **git_metadata(),
        "patch": args.patch, "gene_mode": args.gene_mode, "python": platform.python_version(),
        "platform": platform.platform(), "cpu": platform.processor(),
        "physical_cores": psutil.cpu_count(logical=False), "logical_cores": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total, "geos": shapely.geos_version_string,
        "packages": {name: version(name) for name in PACKAGES},
        "thread_environment": {name: os.environ[name] for name in THREAD_ENV},
        "input_sha256": fingerprint(paths if args.gene_mode == "reference" else
                                     {key: paths[key] for key in ("bins", "cells", "counts")}),
        "methods": args.methods, "measure": args.measure, "seed": args.seed,
        "warmup": args.warmup, "repeats": args.repeats,
    }
    args.output_root.mkdir(parents=True, exist_ok=False)
    write_json(args.output_root / "metadata.json", metadata)
    result = validate(paths, args.gene_mode)
    write_json(args.output_root / "validation.json", result)
    print(json.dumps(result, indent=2, allow_nan=False))
    if not result["passed"]:
        return 1
    if args.measure:
        benchmark(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
