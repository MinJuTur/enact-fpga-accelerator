"""Phase 2C correctness and paired Host timing with frozen historical baselines."""
import argparse
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import tracemalloc

import numpy as np
import psutil
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import stage
from experiments.exp010.run import write_csv
from experiments.exp012.run import provenance
from experiments.exp012.validation import array_hash, digest, independent_csr, patch_inputs, validate_csr
from experiments.exp012.workload import schedule
from experiments.exp013.model import baseline_config
from experiments.exp014 import compressed, wire
from experiments.exp014.phase3 import equal_packet
from experiments.exp014.phase4 import csv_read, json_read
from experiments.exp014.phase4_models import partition

from .benchmark import DEVELOPMENT, accounting, cpu_hash, groups_summary, json_file
from .host import aggregate_cpu, encode_fpga, prepare_patch
from .optimized_host import canonicalize_product, prepare_edges_vectorized
from .output_wire import SCALE, pack_output, unpack_output
from .prepared_benchmark import budget_stats, prepared_signature
from .validate import CSR_FIELDS, RESULTS, ROOT, require

CPU = ("cpu_legacy", "cpu_checked_sort")
FPGA = ("fpga_scalar", "fpga_vector")
FORMATS = ("B0", "C3")
COMBINATIONS = ("legacy_scalar", "legacy_vector", "checked_scalar", "checked_vector")


def references(patch, history):
    prior = json_read(history / "host-handoff.json")
    evidence = prior["patches"][patch]["artifacts"]
    f = history / "full" / patch / "validation.json"
    d = history / "prepared" / patch / "diagnostics.json"
    require(digest(f) == evidence["full"]["validation.json"]
            and digest(d) == evidence["prepared"]["diagnostics.json"], "Phase 2B evidence digest drift")
    archived = {(r["precision"], r["format"]): r for r in csv_read(RESULTS / "phase4/packets.csv")
                if r["patch"] == patch and r["format"] in FORMATS}
    require(len(archived) == 4, "Expected archived B0/C3 and F18/F23 packets")
    return json_read(f), json_read(d), archived


def cpu_path(prepared, variant, timings=None):
    return aggregate_cpu(prepared, timings, canonicalizer=canonicalize_product
                         if variant == CPU[1] else None)


def fpga_path(prepared, variant, timings=None, format_name="C3"):
    return encode_fpga(prepared, timings, format_name=format_name,
                       edge_builder=prepare_edges_vectorized if variant == FPGA[1] else wire.prepare_edges)


def packet_evidence(data, name, selected, expected):
    fingerprint = sha256(data).hexdigest()
    require(selected == compressed.FORMATS[name] and len(data) == int(expected["packet_bytes"])
            and fingerprint == expected["sha256"], f"Archived {name} packet differs")
    return dict(bytes=len(data), sha256=fingerprint, fallback=False)


def verify_output(value, expected):
    matrix, overflow = value
    arrays = (matrix.indptr, matrix.indices, (matrix.data * SCALE).astype(np.uint64), overflow)
    hashes = {k: array_hash(v, dt) for k, v, dt in
              zip(CSR_FIELDS, arrays, ("<u8", "<u4", "<u8", "|u1"))}
    require(hashes == expected, "Host output fixture decodes differently")
    return hashes


def validate_candidates(prepared, order, old, diagnostic, archived):
    work = prepared.work
    fingerprint = prepared_signature(prepared, order)
    require(fingerprint["input"] == old["input"]["signatures"], "Prepared input signature drift")
    for name in CPU:
        require(cpu_hash(cpu_path(prepared, name)) == diagnostic["cpu_hash"], "Canonical CPU CSR drift")
    packets = {}
    decoded_f18 = None
    for fraction in (18, 23):
        base = wire.prepare(work, order, fraction)
        candidate = replace(base, edges=prepare_edges_vectorized(work, order, fraction))
        require(base.edges.tobytes() == candidate.edges.tobytes(), "Packed edge byte mismatch")
        for name in FORMATS:
            raw, selected, _ = compressed.encode(candidate, compressed.FORMATS[name])
            scalar, _, _ = compressed.encode(base, compressed.FORMATS[name])
            require(raw == scalar, "Scalar packet byte mismatch")
            key = (f"F{fraction}", name)
            evidence = packet_evidence(raw, name, selected, archived[key])
            restored = compressed.decode(raw)
            require(equal_packet(candidate, restored), "Packet round trip differs")
            active = wire.audit(work, order, restored)
            evidence.update(active_contributions=active, round_trip=True, independent_wire_audit=True,
                            scalar_byte_equal=True)
            packets["/".join(key)] = evidence
            if fraction == 18 and name == "C3":
                decoded_f18 = restored
                vector_packet = candidate
    oracle = independent_csr(work, order, "F18", "value")
    result = wire.decoded_csr(decoded_f18)
    config = baseline_config(partition(64, "M1"), "value")
    csr = validate_csr(work, order, config, result, reference=oracle)
    require(csr["passed"] and csr["sha256"] == old["csr"]["expected_sha256"]
            and csr["output_nnz"] == old["csr"]["observed"]["output_nnz"]
            and csr["reference_statistics"]["active_contributions"] == old["packet"]["active_contributions"]
            and csr["output_overflow_count"] == old["csr"]["observed"]["output_overflow_count"],
            "Direct F18 oracle or historical CSR differs")
    shape = tuple(old["output_codec"]["shape"])
    fixture = pack_output(result, shape)
    require(len(fixture) == old["output_codec"]["bytes"]
            and sha256(fixture).hexdigest() == old["output_codec"]["sha256"], "Output fixture drift")
    verify_output(unpack_output(fixture, shape, {}), csr["sha256"])
    require(prepared_signature(prepared, order) == fingerprint, "Validation mutated the prepared input")
    return fixture, vector_packet, dict(
        input_signature=fingerprint, cpu_hash=diagnostic["cpu_hash"], packets=packets,
        csr=csr, output_fixture_bytes=len(fixture), output_fixture_sha256=sha256(fixture).hexdigest(),
        f23_scope="input only", direct_f18_oracle=True,
    )


def timed(function, process, phase, block, position, path):
    stages = {}
    rss = process.memory_info().rss
    start = perf_counter_ns()
    value = function(stages)
    row = accounting(perf_counter_ns() - start, stages)
    memory = process.memory_info()
    keys = dict(mode=phase, block=block, position=position, path=path, warmup=block == 0)
    return value, dict(**keys, **row, rss_start_bytes=rss, rss_after_bytes=memory.rss,
                       process_peak_wset_bytes=getattr(memory, "peak_wset", None)), [
                           dict(**keys, stage=k, ns=v) for k, v in stages.items()]


def measure_group(phase, count, variants, functions, check, rows, stages, process, *, rotate=False):
    for block in range(count + 1):
        if rotate:
            offset = (block - 1) % len(variants)
            order = variants[offset:] + variants[:offset]
            if block == 0 or block > len(variants):
                order = order[::-1]
            order += ("post",)
        else:
            order = variants if block % 2 else variants[::-1]
        for position, variant in enumerate(order, 1):
            value, row, detail = timed(functions[variant], process, phase, block, position, variant)
            start = perf_counter_ns()
            check(variant, value)
            row["validation_ns"] = perf_counter_ns() - start
            rows.append(row)
            stages.extend(detail)
            del value


def measured_groups(rows, stages):
    return groups_summary([r for r in rows if not r["warmup"]],
                          [r for r in stages if not r["warmup"]])


def paired_stats(rows, phase, lhs, rhs, post=False):
    by_key = {(r["block"], r["path"]): r["wall_ns"] for r in rows
              if r["mode"] == phase and not r["warmup"]}
    blocks = sorted({b for b, _ in by_key})
    observed = [dict(block=b, lhs_ns=by_key[b, lhs], rhs_ns=by_key[b, rhs],
                     post_ns=by_key[b, "post"] if post else 0) for b in blocks]
    for r in observed:
        r["difference_ns"] = r["lhs_ns"] - r["rhs_ns"] - r["post_ns"]
    medians = {k: median(r[k] for r in observed) for k in ("lhs_ns", "rhs_ns", "post_ns")}
    return dict(rows=observed, stats=budget_stats([r["difference_ns"] for r in observed]),
                medians_ns=medians, median_difference_ns=medians["lhs_ns"] - medians["rhs_ns"] - medians["post_ns"],
                lhs_over_rhs=medians["lhs_ns"] / medians["rhs_ns"])


def allocation_peaks(functions, names):
    peaks = {}
    for name in names:
        tracemalloc.start()
        try:
            value = functions[name]({})
            _, peaks[name] = tracemalloc.get_traced_memory()
            del value
        finally:
            tracemalloc.stop()
    return peaks


def manifest(args, mode):
    env = provenance()
    require(all(t["num_threads"] == 1 for t in env["threads"]), "Expected single-thread libraries")
    baseline = json_read(args.history / "full" / args.patch / "manifest.json")
    require(all(env[k] == baseline["env"][k] for k in
                ("python", "packages", "threads", "thread_environment")), "Phase 2B runtime settings differ")
    json_file(args.output / "manifest.json", dict(
        phase=mode, patch=args.patch, env=env, source_hashes={
            f.name: digest(f) for f in sorted(Path(__file__).parent.glob("*.py"))},
        evidence_hashes={rel: digest(ROOT / rel) for rel in (
            "experiments/exp014/wire.py", "experiments/exp014/compressed.py",
            "results/exp014/phase4/packets.csv", "results/exp014/final/system-inputs.csv")},
        phase2b_handoff_sha256=digest(args.history / "host-handoff.json"),
        policy="One process per patch and mode; warmup; unflushed OS cache; no dense or CSV output",
        device_ns=None, dma_ns=None, pinned_copy_ns=None))


def compare(args):
    process = psutil.Process()
    old, diagnostic, archived = references(args.patch, args.history)
    fingerprint = patch_inputs(args.data_root, args.patch)
    require(fingerprint["sha256"] == old["input"]["fingerprints"]["sha256"], "Raw input fingerprint drift")
    prepared = prepare_patch(args.data_root, args.patch)
    work = prepared.work
    order = schedule(work, xy=prepared.xy, mode="cell_cached")
    fixture, vector_packet, proof = validate_candidates(prepared, order, old, diagnostic, archived)
    proof["fingerprints"] = fingerprint
    shape = tuple(old["output_codec"]["shape"])
    expected_edge_hash = sha256(vector_packet.edges.tobytes()).hexdigest()
    expected_signature = proof["input_signature"]
    rows, stages = [], []

    def check_edge(_, edge):
        require(sha256(edge.tobytes()).hexdigest() == expected_edge_hash, "Repeated packed edges differ")

    edge_functions = {
        FPGA[0]: lambda _: wire.prepare_edges(work, order, 18),
        FPGA[1]: lambda _: prepare_edges_vectorized(work, order, 18),
    }
    measure_group("edge_only", 10, FPGA, edge_functions, check_edge, rows, stages, process)
    paths = {
        CPU[0]: lambda t: cpu_path(prepared, CPU[0], t),
        CPU[1]: lambda t: cpu_path(prepared, CPU[1], t),
        FPGA[0]: lambda t: fpga_path(prepared, FPGA[0], t),
        FPGA[1]: lambda t: fpga_path(prepared, FPGA[1], t),
        "post": lambda t: unpack_output(fixture, shape, t),
    }

    def check_path(name, value):
        if name in CPU:
            require(cpu_hash(value) == proof["cpu_hash"], "Repeated CPU CSR differs")
        elif name in FPGA:
            packet_evidence(value.data, "C3", value.selected, archived["F18", "C3"])
        else:
            verify_output(value, proof["csr"]["sha256"])
        require(prepared_signature(prepared, order) == expected_signature, "Prepared input mutated")

    measure_group("exclusive", 6, CPU + FPGA, paths, check_path, rows, stages, process, rotate=True)
    # The same proven vector-prepared packet is reused only for encoder-only timing.
    def encoder(name, stages):
        with stage(stages, "packet_encode"):
            return compressed.encode(vector_packet, compressed.FORMATS[name])

    def check_encoder(name, value):
        packet_evidence(value[0], name, value[1], archived["F18", name])

    def check_format(name, value):
        packet_evidence(value.data, name, value.selected, archived["F18", name])

    measure_group("encoder_only", 6, FORMATS,
                  {name: lambda t, name=name: encoder(name, t) for name in FORMATS},
                  check_encoder, rows, stages, process)
    measure_group("format_exclusive", 6, FORMATS,
                  {name: lambda t, name=name: fpga_path(prepared, FPGA[1], t, name) for name in FORMATS},
                  check_format, rows, stages, process)
    require(prepared_signature(prepared, order) == expected_signature, "Final prepared input mutated")

    edge = paired_stats(rows, "edge_only", *FPGA)
    cpu = paired_stats(rows, "exclusive", *CPU)
    fpga = paired_stats(rows, "exclusive", *FPGA)
    budgets = {key: paired_stats(rows, "exclusive", a, b, post=True)
               for key, (a, b) in zip(COMBINATIONS, ((a, b) for a in CPU for b in FPGA))}
    formats = paired_stats(rows, "encoder_only", "C3", "B0")
    formats_exclusive = paired_stats(rows, "format_exclusive", "C3", "B0")
    saved = proof["packets"]["F18/B0"]["bytes"] - proof["packets"]["F18/C3"]["bytes"]
    extra = formats["stats"]["median_ns"]
    allocation = {
        "edge_only_peak_traced_bytes": allocation_peaks(edge_functions, FPGA),
        "exclusive_peak_traced_bytes": allocation_peaks(paths, CPU + FPGA),
        "scope": "Independent tracemalloc calls, includes Python and traced NumPy allocations",
    }
    write_csv(args.output / "timings.csv", rows)
    write_csv(args.output / "stages.csv", stages)
    write_csv(args.output / "summary.csv", measured_groups(rows, stages))
    json_file(args.output / "validation.json", proof)
    json_file(args.output / "comparison.json", dict(
        patch=args.patch, units="ns", edge=edge, cpu=cpu, fpga=fpga, budgets=budgets,
        encoder_c3_minus_b0=formats, host_prep_c3_minus_b0=formats_exclusive,
        h2d_saved_bytes=saved, h2d_only_paired_max_gbs=saved / extra if extra > 0 else None,
        h2d_only_component_max_gbs=saved / formats["median_difference_ns"]
        if formats["median_difference_ns"] > 0 else None,
        allocation=allocation,
    ))
    print(f"PASS Phase 2C compare {args.patch}: archived B0/C3, F18 oracle, paired timings", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", choices=DEVELOPMENT, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        manifest(args, "compare")
        compare(args)


if __name__ == "__main__":
    main()
