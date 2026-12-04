"""Measure EXP-015 Host boundaries without timing device or research operations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
from statistics import median, pstdev
from time import perf_counter_ns

import numpy as np
import pandas as pd
import psutil
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import assign, stage
from experiments.exp010.validation import ATOL, differences
from experiments.exp010.run import write_csv
from experiments.exp012.run import provenance
from experiments.exp012.validation import array_hash, digest
from experiments.exp014.phase4 import csv_read
from .host import aggregate_cpu, encode_fpga, load_patch_inputs, prepare_patch
from .output_wire import SCALE, pack_output, unpack_output
from .validate import CSR_FIELDS, PATCH, RESULTS, require, validate

PATHS = ("A", "B", "FPGA_host")
DEVELOPMENT = (PATCH, "patch_3_5", "patch_5_5", "patch_1_2")
CSV_CHUNKSIZE = 256


def json_file(path, payload):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)
        stream.write("\n")


def cpu_hash(matrix):
    return {k: array_hash(a, dt) for k, a, dt in (
        ("indptr", matrix.indptr, "<u8"), ("indices", matrix.indices, "<u4"),
        ("values", matrix.data, "<f8"))}


def accounting(wall, stages):
    total = sum(stages.values())
    require(0 <= total <= wall, "Overlapping timers or invalid stage duration")
    return dict(wall_ns=wall, stage_sum_ns=total, unattributed_ns=wall - total)


def measure(path, root, patch, fixture, shape, csv_path, process, stages):
    rss_start = process.memory_info().rss
    started = perf_counter_ns()
    prep_ns = post_ns = None
    packet = None
    if path == "A":
        bins, cells, counts, _, _, cell_ids, _, names = load_patch_inputs(root, patch, stages)
        # The original adapter consumes the same canonical H5-derived count matrix as B.
        matrix = assign("A", bins, cells, counts, stages, inspect_areas=False).matrix
        with stage(stages, "canonical_output"):
            matrix.sum_duplicates()
            matrix.sort_indices()
            matrix.eliminate_zeros()
    else:
        prepared = prepare_patch(root, patch, stages)
        names, cell_ids = prepared.feature_names, prepared.cell_ids
        if path == "B":
            matrix = aggregate_cpu(prepared, stages)
        else:
            packet = encode_fpga(prepared, stages)
            prep_ns = perf_counter_ns() - started
            del prepared
            post_started = perf_counter_ns()
            matrix, overflow = unpack_output(fixture, shape, stages)
            post_ns = perf_counter_ns() - post_started
    core = accounting(prep_ns + post_ns if packet is not None else perf_counter_ns() - started, stages)
    dense = csv_elapsed = csv_bytes = None
    if csv_path is not None:
        if matrix.shape[0] * matrix.shape[1] * 16 > psutil.virtual_memory().available:
            raise MemoryError("Insufficient available RAM for dense output")
        if shutil.disk_usage(csv_path.parent).free < matrix.shape[0] * matrix.shape[1] * 8:
            raise OSError("Insufficient disk space for representative CSV")
        output_start = perf_counter_ns()
        with stage(stages, "dense_conversion"):
            dense_values = matrix.toarray()
        with stage(stages, "dataframe"):
            table = pd.DataFrame(dense_values, index=cell_ids, columns=names)
        dense_end = perf_counter_ns()
        with stage(stages, "csv_save"):
            with csv_path.open("x", encoding="utf-8", newline="") as stream:
                table.to_csv(stream, chunksize=CSV_CHUNKSIZE)
        csv_end = perf_counter_ns()
        if packet is None:
            dense, csv_elapsed = dense_end - started, csv_end - started
        else:
            dense = core["wall_ns"] + dense_end - output_start
            csv_elapsed = core["wall_ns"] + csv_end - output_start
        csv_bytes = csv_path.stat().st_size
        del dense_values, table
    mem = process.memory_info()
    row = dict(**core, prep_ns=prep_ns, post_ns=post_ns, dense_boundary_ns=dense,
               csv_boundary_ns=csv_elapsed, csv_bytes=csv_bytes, rss_start_bytes=rss_start,
               rss_after_bytes=mem.rss, process_peak_wset_bytes=getattr(mem, "peak_wset", None),
               dense_stage_sum_ns=None, dense_unattributed_ns=None,
               csv_stage_sum_ns=None, csv_unattributed_ns=None)
    if csv_path is not None:
        dense_stages = {k: v for k, v in stages.items() if k != "csv_save"}
        for key, elapsed, selected in (("dense", dense, dense_stages), ("csv", csv_elapsed, stages)):
            totals = accounting(elapsed, selected)
            row[f"{key}_stage_sum_ns"] = totals["stage_sum_ns"]
            row[f"{key}_unattributed_ns"] = totals["unattributed_ns"]
    return row, matrix, packet, names, cell_ids, overflow if packet is not None else None


def groups_summary(rows, stages):
    groups = {}
    for row in rows:
        if row["mode"] == "warmup":
            continue
        for key, value in row.items():
            if value is not None and key.endswith("_ns"):
                groups.setdefault((row["mode"], row["path"], key), []).append(value)
    for row in stages:
        if row["mode"] != "warmup":
            groups.setdefault((row["mode"], row["path"], row["stage"]), []).append(row["ns"])
    return [dict(mode=mode, path=path, metric=metric, n=len(vals),
                 median_ns=median(vals), min_ns=min(vals), max_ns=max(vals),
                 population_sd_ns=pstdev(vals))
            for (mode, path, metric), vals in sorted(groups.items())]


def run(args):
    process = psutil.Process()
    proof = {}
    rows, stages, checks = [], [], []
    research_start = perf_counter_ns()
    expected_b, result, feature_names, cell_ids = validate(args.data_root, proof, args.patch)
    shape = expected_b.shape
    fixture = pack_output(result, shape)
    stored = [r for r in csv_read(RESULTS / "final/system-inputs.csv")
              if r["patch"] == args.patch and r["primary"] == "True"]
    require(all(len(fixture) == int(r["output_csr_bytes"]) for r in stored), "Output byte ledger mismatch")
    decoded, flags = unpack_output(fixture, shape, {})
    recovered = (decoded.indptr, decoded.indices, (decoded.data * SCALE).astype(np.uint64), flags)
    hashes = {k: array_hash(a, dt) for k, a, dt in
              zip(CSR_FIELDS, recovered, ("<u8", "<u4", "<u8", "|u1"))}
    require(hashes == proof["csr"]["expected_sha256"], "Output codec round trip differs from F18 CSR")
    b_hash, fpga_hash = cpu_hash(expected_b), cpu_hash(decoded)
    proof["output_codec"] = dict(bytes=len(fixture), sha256=sha256(fixture).hexdigest(),
                                 csr_sha256=hashes, shape=list(shape), overflow_count=int(flags.sum()),
                                 header="local EX15CSR1, 64 B", wire_arrays=["<u8", "<u4", "<u4"],
                                 float64_vs_f18=differences(decoded, expected_b),
                                 fp64_only_nnz=(expected_b - expected_b.multiply(decoded != 0)).count_nonzero(),
                                 f18_only_nnz=(decoded - decoded.multiply(expected_b != 0)).count_nonzero())
    del result, decoded, flags, recovered
    proof["preflight_and_fixture_ns"] = perf_counter_ns() - research_start
    a_hash = None

    def execute(path, mode, block, order):
        nonlocal a_hash
        stage_ns = {}
        csv_path = args.output / f"output-{path}-{block}.csv" if mode == "csv" else None
        try:
            result = measure(path, args.data_root, args.patch, fixture, shape,
                             csv_path, process, stage_ns)
            row, matrix, packet, names, ids, overflow = result
            start = perf_counter_ns()
            require(names.equals(feature_names) and ids.equals(cell_ids) and matrix.shape == shape,
                    "Feature/cell ordinal mismatch")
            observed_hash = cpu_hash(matrix)
            if path == "A":
                if a_hash is None:
                    proof["cpu_a_vs_b"] = differences(matrix, expected_b)
                    proof["cpu_a_vs_b"]["atol"] = ATOL
                    require(proof["cpu_a_vs_b"]["errors_above_atol"] == 0, "CPU A differs from B")
                    a_hash = observed_hash
                expected_hash = a_hash
            elif path == "B":
                expected_hash = b_hash
            else:
                expected_hash = fpga_hash
                require(len(packet.data) == proof["packet"]["expected_bytes"]
                        and sha256(packet.data).hexdigest() == proof["packet"]["expected_sha256"]
                        and not proof["packet"]["fallback"], "Repeated C3 differs")
                require(array_hash(overflow, "|u1") == hashes["overflow"], "Repeated flags differ")
            require(expected_hash == observed_hash, "Repeated CSR differs")
            checks.append(dict(mode=mode, block=block, path=path, passed=True,
                               validation_ns=perf_counter_ns() - start))
            keys = dict(mode=mode, block=block, position=order, path=path)
            rows.append(dict(**keys, **row))
            stages.extend(dict(**keys, stage=name, ns=ns) for name, ns in stage_ns.items())
            print(f"{mode} {block} {path}: {row['wall_ns']/1e9:.4f} s canonical Host boundary", flush=True)
        finally:
            if csv_path is not None and csv_path.is_file():
                csv_path.unlink()

    try:
        for mode, count in (("warmup", 1), ("core", args.repeats), ("csv", args.csv_repeats)):
            for i in range(count):
                rotation = i if mode != "warmup" else 2
                order = PATHS[rotation % 3:] + PATHS[:rotation % 3]
                for position, path in enumerate(order, 1):
                    execute(path, mode, i+1, position)
    finally:
        if rows:
            write_csv(args.output / "timings.csv", rows)
            write_csv(args.output / "stages.csv", stages)
            write_csv(args.output / "summary.csv", groups_summary(rows, stages))
        proof["repeated_checks"] = checks
        json_file(args.output / "validation.json", proof)
    by_block = {(r["path"], r["block"]): r for r in rows if r["mode"] == "core"}
    block_budgets = [by_block["B", i]["wall_ns"] - by_block["FPGA_host", i]["prep_ns"]
                     - by_block["FPGA_host", i]["post_ns"] for i in range(1, args.repeats + 1)]
    def med(path, field):
        return median(r[field] for r in rows if r["mode"] == "core" and r["path"] == path)
    json_file(args.output / "break-even.json", dict(
        units="ns", blocked_difference_ns=block_budgets,
        median_blocked_difference_ns=median(block_budgets),
        difference_of_component_medians_ns=med("B", "wall_ns") - med("FPGA_host", "prep_ns")
        - med("FPGA_host", "post_ns"),
        cpu_w_build_ns=med_stage(stages, "B", "w_build"), cpu_spmm_ns=med_stage(stages, "B", "spmm"),
        fpga_encode_path_ns=sum(med_stage(stages, "FPGA_host", k) for k in
                                ("schedule", "linked_x", "quantization", "packet_encode")),
    ))


def med_stage(stages, path, name):
    return median(r["ns"] for r in stages if (r["mode"], r["path"], r["stage"]) == ("core", path, name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", choices=DEVELOPMENT, default=PATCH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--csv-repeats", type=int, default=0)
    args = parser.parse_args()
    if args.repeats < 3 or args.csv_repeats < 0:
        parser.error("Use at least three core repetitions and a nonnegative CSV count")
    args.output.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        environment = provenance()
        require(all(t["num_threads"] == 1 for t in environment["threads"]), "Expected single-thread pools")
        json_file(args.output / "manifest.json", dict(
            schema=1, patch=args.patch, paths=list(PATHS), repeats=args.repeats, warmups=1,
            csv_repeats=args.csv_repeats, csv_chunksize=CSV_CHUNKSIZE, env=environment,
            command=["python", "-B", "-m", "experiments.exp015.benchmark", "--data-root",
                     "<human_colorectal>", "--patch", args.patch, "--output", "<new-directory>",
                     "--repeats", str(args.repeats), "--csv-repeats", str(args.csv_repeats)],
            cache_policy="Unflushed OS cache, validation then warmup, reopen H5 each run",
            process_policy="One reused process, imports and preflight excluded, rotated path order",
            memory_policy="Process lifetime peak working set, RSS snapshots outside wall",
            sources={p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
            system_inputs_sha256=digest(RESULTS / "final/system-inputs.csv"),
            device_ns=None, dma_ns=None, pinned_copy_ns=None,
            partition_reference={"64": "same Host observations", "512": "same Host observations"},
        ))
        run(args)


if __name__ == "__main__":
    main()
