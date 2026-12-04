"""Benchmark CPU and FPGA Host processing on a shared, validated prepared input."""
import argparse
import cProfile
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import pstats
from statistics import median, pstdev
from time import perf_counter_ns

import numpy as np
import psutil
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import aggregate_c, assign, stage
from experiments.exp010.run import write_csv
from experiments.exp010.validation import ATOL, differences
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.run import provenance
from experiments.exp012.validation import array_hash, digest, identity_hash, input_signatures
from experiments.exp012.workload import read_geometry, schedule
from experiments.exp014 import compressed, wire
from experiments.exp014.phase4 import json_read

from .benchmark import DEVELOPMENT, accounting, cpu_hash, groups_summary, json_file
from .host import aggregate_cpu, encode_fpga, prepare_patch
from .output_wire import SCALE, pack_output, unpack_output
from .validate import CSR_FIELDS, ROOT, compare_cpu, require

PATHS = ("cpu", "fpga_prep", "fpga_post")


def budget_stats(budgets):
    return dict(n=len(budgets), median_ns=median(budgets), min_ns=min(budgets),
                max_ns=max(budgets), population_sd_ns=pstdev(budgets),
                positive=sum(v > 0 for v in budgets), negative=sum(v < 0 for v in budgets),
                zero=sum(v == 0 for v in budgets))


def prepared_signature(prepared, order):
    work = replace(prepared.work, identities=dict(
        bin_ids=identity_hash(prepared.bin_ids), cell_ids=identity_hash(prepared.cell_ids),
        feature_position_id_name=identity_hash(zip(range(len(prepared.feature_ids)),
                                                   prepared.feature_ids, prepared.feature_names))))
    return dict(input=input_signatures(work, order), xy=array_hash(prepared.xy, "<f8"))


def check_adapter(root, patch, prepared, expected):
    paths = {role: root / "paper_results/chunks" / ROLE_DIRS[role] / f"{patch}.csv"
             for role in ("bins", "cells")}
    bins, cells = read_geometry(paths)
    work = prepared.work
    original = assign("A", bins, cells, work.counts, {}, inspect_areas=False)
    ai = np.lexsort((original.cells, original.bins))
    bi = np.lexsort((work.cells, work.bins))
    require(np.array_equal(original.bins[ai], work.bins[bi])
            and np.array_equal(original.cells[ai], work.cells[bi]), "A/B topology differs")
    weight_error = float(np.max(np.abs(original.weights[ai] - work.weights[bi]), initial=0))
    original.matrix.sort_indices()
    same_structure = (original.matrix.shape == expected.shape
                      and np.array_equal(original.matrix.indptr, expected.indptr)
                      and np.array_equal(original.matrix.indices, expected.indices))
    comparison = differences(original.matrix, expected)
    require(same_structure and comparison["errors_above_atol"] == 0 and weight_error <= ATOL,
            "A/B CSR structure, values or weights drift")
    return dict(**comparison, atol=ATOL, same_structure=same_structure,
                topology_equal=True, max_weight_abs_error=weight_error)


def audit_csr(prepared, expected):
    work = prepared.work
    times = {}
    matrix = aggregate_c(work.bins, work.cells, work.weights, work.cell_count, work.counts, times)
    def flags():
        return dict(sorted=bool(matrix.has_sorted_indices),
                    canonical=bool(matrix.has_canonical_format),
                    explicit_zeros=int(np.count_nonzero(matrix.data == 0)), nnz=matrix.nnz)
    result = dict(raw=flags(), dtype=str(matrix.dtype))
    for op in ("sum_duplicates", "sort_indices", "eliminate_zeros"):
        with stage(times, op):
            getattr(matrix, op)()
        result[op] = flags()
    check = compare_cpu(matrix, expected)
    require(check["bitwise_equal"], "CSR diagnostic differs from CPU baseline")
    return dict(**result, timings_ns=times, canonical_matches=True)


def profile_quantization(prepared, order, expected_edges):
    profile = cProfile.Profile()
    output = profile.runcall(wire.prepare_edges, prepared.work, order, 18)
    require(np.array_equal(output, expected_edges), "Profiled encoding changed edge bytes")
    entries = []
    for (path, line, name), (primitive, calls, own, cumulative, _) in pstats.Stats(profile).stats.items():
        location = Path(path)
        if location.name in ("wire.py", "formats.py") or path == "~":
            entries.append(dict(file=location.name, line=line, function=name, calls=calls,
                                primitive_calls=primitive, own_s=own, cumulative_s=cumulative))
    return sorted(entries, key=lambda row: row["own_s"], reverse=True)


def run(args):
    full = json_read(args.full / "validation.json")
    manifest = json_read(args.full / "manifest.json")
    require(manifest["patch"] == args.patch and manifest["csv_repeats"] == 0
            and full["cpu"]["bitwise_equal"] and full["csr"]["observed"]["passed"]
            and len(full["repeated_checks"]) == (manifest["repeats"] + 1) * 3
            and all(row["passed"] for row in full["repeated_checks"]),
            "Expected complete matching full-path run")
    process = psutil.Process()
    common_stages = {}
    started = perf_counter_ns()
    prepared = prepare_patch(args.data_root, args.patch, common_stages)
    common = accounting(perf_counter_ns() - started, common_stages)
    work = prepared.work
    reference_order = schedule(work, xy=prepared.xy, mode="cell_cached")
    original = prepared_signature(prepared, reference_order)
    require(original["input"] == full["input"]["signatures"], "Prepared input drift")
    reference_cpu = aggregate_cpu(prepared)
    cpu_reference_hash = cpu_hash(reference_cpu)
    encoded = encode_fpga(prepared)
    packet_ref = full["packet"]
    require(not packet_ref["fallback"] and len(encoded.data) == packet_ref["bytes"]
            and sha256(encoded.data).hexdigest() == packet_ref["sha256"], "C3 drift")
    recovered_packet = compressed.decode(encoded.data)
    fixture = pack_output(wire.decoded_csr(recovered_packet), reference_cpu.shape)
    require(len(fixture) == full["output_codec"]["bytes"]
            and sha256(fixture).hexdigest() == full["output_codec"]["sha256"], "Output fixture drift")
    shape = reference_cpu.shape
    expected_hashes = full["csr"]["expected_sha256"]
    del encoded
    rows, stages = [], []
    paired = []

    for block in range(args.repeats + 1):
        mode = "warmup" if block == 0 else "prepared"
        order = PATHS if block % 2 else (*PATHS[1:], PATHS[0])
        timings = {}
        for position, path in enumerate(order, 1):
            rss = process.memory_info().rss
            stage_times = {}
            start = perf_counter_ns()
            if path == "cpu":
                result = aggregate_cpu(prepared, stage_times)
            elif path == "fpga_prep":
                result = encode_fpga(prepared, stage_times)
            else:
                result = unpack_output(fixture, shape, stage_times)
            boundary = accounting(perf_counter_ns() - start, stage_times)
            memory = process.memory_info()
            start_check = perf_counter_ns()
            require(prepared_signature(prepared, reference_order) == original,
                    "Prepared input mutated")
            if path == "cpu":
                require(cpu_hash(result) == cpu_reference_hash, "Prepared CPU result drift")
            elif path == "fpga_prep":
                require(len(result.data) == packet_ref["bytes"]
                        and sha256(result.data).hexdigest() == packet_ref["sha256"],
                        "Prepared C3 result drift")
            else:
                matrix, overflow = result
                raw = (matrix.indptr, matrix.indices, (matrix.data * SCALE).astype(np.uint64), overflow)
                hashes = {k: array_hash(a, dt) for k, a, dt in
                          zip(CSR_FIELDS, raw, ("<u8", "<u4", "<u8", "|u1"))}
                require(hashes == expected_hashes, "Prepared output result drift")
                del matrix, overflow, raw
            validation_ns = perf_counter_ns() - start_check
            del result
            timings[path] = boundary["wall_ns"]
            keys = dict(mode=mode, block=block, position=position, path=path)
            rows.append(dict(**keys, **boundary, rss_start_bytes=rss, rss_after_bytes=memory.rss,
                             process_peak_wset_bytes=getattr(memory, "peak_wset", None),
                             validation_ns=validation_ns))
            stages.extend(dict(**keys, stage=name, ns=ns) for name, ns in stage_times.items())
        if block:
            paired.append(dict(block=block, order=",".join(order), **{f"{k}_ns": v for k, v in timings.items()},
                               budget_ns=timings["cpu"] - timings["fpga_prep"] - timings["fpga_post"]))

    write_csv(args.output / "timings.csv", rows)
    write_csv(args.output / "stages.csv", stages)
    write_csv(args.output / "summary.csv", groups_summary(rows, stages))
    write_csv(args.output / "paired.csv", paired)
    med = {name: median(row[f"{name}_ns"] for row in paired) for name in PATHS}
    json_file(args.output / "break-even.json", dict(
        units="ns", medians_ns=med, observed=budget_stats([row["budget_ns"] for row in paired]),
        difference_of_component_medians_ns=med["cpu"] - med["fpga_prep"] - med["fpga_post"]))
    json_file(args.output / "diagnostics.json", dict(
        common=dict(**common, stages_ns=common_stages),
        prepared_input_unchanged=True, cpu_hash=cpu_reference_hash, f18_hashes=expected_hashes,
        cpu_csr=audit_csr(prepared, reference_cpu),
        adapter=check_adapter(args.data_root, args.patch, prepared, reference_cpu),
        quantization_profile=profile_quantization(prepared, reference_order, recovered_packet.edges),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--patch", required=True, choices=DEVELOPMENT)
    parser.add_argument("--full", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 5:
        parser.error("At least five measured pairs are required")
    args.output.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        env = provenance()
        require(all(t["num_threads"] == 1 for t in env["threads"]), "Expected single-thread pools")
        json_file(args.output / "manifest.json", dict(
            patch=args.patch, repeats=args.repeats, warmup=1, env=env,
            sources={p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
            upstream_sources={rel: digest(ROOT / rel) for rel in (
                "experiments/exp014/wire.py", "experiments/exp014/compressed.py",
                "experiments/exp012/formats.py", "experiments/exp012/formats.json",
                "experiments/exp013/model.py", "experiments/exp014/phase4_models.py")},
            full_manifest_sha256=digest(args.full / "manifest.json"),
            full_validation_sha256=digest(args.full / "validation.json"),
            policy="One prepared input, alternating CPU and FPGA pair, fresh outputs, outside-timer hashes",
            device_time_ns=None,
        ))
        run(args)
    print(f"PASS prepared {args.patch}", flush=True)


if __name__ == "__main__":
    main()
