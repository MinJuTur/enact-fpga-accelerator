"""Serial Host measurements and bounded address checks for sealed holdouts."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
from time import perf_counter_ns

from experiments.exp012.workload import schedule
from experiments.exp014 import compressed, wire
from experiments.exp015.host import prepare_patch
from experiments.exp015.optimized_host import prepare_edges_vectorized

from .benchmark_interfaces import measure_patch, summarize_times
from .evaluation_protocol import digest
from .phase5 import read, save, verify_prepared
from .phase6b import DEST, SEAL, choose_replay, path_for, preflight
from .phase6a_trace import audit_case
from .stream import array_digest


def link_for_benchmark(records, aliases):
    """Use the unchanged benchmark expectations for its actual packet and output checks."""
    for row, source, record in records:
        if record["status"] != "PASS" or row["interface"] not in {"A", "B"}:
            continue
        if row["interface"] == "B" and (row["format"], row["memory"]) != ("B0", "M0"):
            continue
        role = "control" if (row["format"], row["memory"]) == ("B0", "M1") else "baseline"
        key = f'{role}-{row["interface"]}-F{row["fraction"]}-{row["format"]}-{row["memory"]}-{row["state_width"]}B'
        target = aliases / row["patch"] / (key + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if digest(source) != digest(target):
                raise ValueError("Stale Host benchmark checkpoint alias")
        else:
            os.link(source, target)


def checked_identities(records):
    memos = {}, {}, {}, {}
    for row, _, record in records:
        if record["status"] != "PASS":
            continue
        f, format_name, memory, width = (row[k] for k in ("fraction", "format", "memory", "state_width"))
        coords = ((f, format_name), (f, format_name, memory), (f,),
                  ("key" if row["interface"] == "B" else "csr", f, width))
        for memo, key, field in zip(memos, coords, ("packet_sha256", "cache_sha256", "last_sha256", "output_sha256"), strict=True):
            token = record[field]
            if token is not None and memo.setdefault(key, token) != token:
                raise ValueError(f"Shared identity divergent for {row['case_id']}: {field}")
    return memos


def detail_stages(prepared, expected, protocol):
    """Instrumentation for stage breakdown only; the model uses the sealed composite timer."""
    warmups, repeats = protocol["host"]["prepared_repeats"]
    work = prepared.work
    result = {}
    for f in (18, 23):
        for format_name in ("B0", "C3"):
            timing = {k: [] for k in ("b3_schedule", "linked_x_preparation", "quantization", "serialization")}
            for i in range(warmups + repeats):
                start = perf_counter_ns()
                order = schedule(work, xy=prepared.xy, mode="cell_cached")
                ordered = perf_counter_ns()
                linked = wire.prepare_x(work)
                mapped = perf_counter_ns()
                edges = prepare_edges_vectorized(work, order, f)
                quantized = perf_counter_ns()
                packet = wire.Packet(f, work.counts.shape[0], work.cell_count, work.counts.shape[1], *linked, edges)
                blob, final, sizes = compressed.encode(packet, compressed.FORMATS[format_name])
                stop = perf_counter_ns()
                if final != compressed.FORMATS[format_name]:
                    raise ValueError("Diagnostic packet fell back to another wire")
                if i >= warmups:
                    for samples, left, right in zip(timing.values(), (start, ordered, mapped, quantized),
                                                    (ordered, mapped, quantized, stop), strict=True):
                        samples.append(right - left)
            if (f, format_name) in expected and sha256(blob).hexdigest() != expected[f, format_name]:
                raise ValueError("Diagnostic Host stages disagree with functional wire")
            result[f"{f}-{format_name}"] = {k: summarize_times(values) for k, values in timing.items()} | {
                "_wire_sizes": sizes, "_schedule_sha256": array_digest(order.order, "<u8")}
    return result


def physical_sample(root, run, rows, protocol):
    out = run / "physical-sample.json"
    if out.exists():
        return
    selected = []
    for row in choose_replay(rows, run / "main"):
        actual = read(path_for(run / "main", row))
        if actual["status"] != "PASS" or not (actual["d"].get("spill_events") or actual["stats"].get("row_spill_cells")):
            continue
        selected.append(row)
        break
    by_case = {r["case_id"]: r for r in rows}
    fallback_pair = None
    for row in rows:
        if row["interface"] != "C" or row["state_width"] != 5 or row["role"] != "storage_sensitivity":
            continue
        other = by_case[row["case_id"].removesuffix("5B") + "8B"]
        narrow, wide = (read(path_for(run / "main", r)) for r in (row, other))
        if all(r["status"] == "PASS" and r["stats"]["row_spill_cells"] for r in (narrow, wide)):
            if fallback_pair is None:
                fallback_pair = row, other
            # Exercise both address paths in a single width-paired diagnostic
            # when the frozen data already has a suitable condition.
            if narrow["stats"]["spills"] and wide["stats"]["spills"]:
                fallback_pair = row, other
                break
    if fallback_pair:
        selected.extend(r for r in fallback_pair if r not in selected)
    reports, current = [], None
    for row in selected:
        actual = read(path_for(run / "main", row))
        if current != row["patch"]:
            data = prepare_patch(root, row["patch"])
            verify_prepared(data, protocol["input_fingerprints"][row["patch"]])
            current = row["patch"]
        sample = audit_case(data, row["interface"], row["fraction"], row["format"], row["memory"], row["state_width"])
        # Phase 5 prices the conservative retirement of all output rows.
        comparable = sample["demand"] | {"row_retire": sample["demand"]["cells"]}
        if sample["output_sha256"] != actual["output_sha256"] or comparable != actual["d"]:
            raise ValueError("Address instrumentation changed model results")
        reports.append(sample | {"case_id": row["case_id"]})
    save(out, reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run = args.output
    if not run.resolve().is_relative_to(DEST.resolve()):
        parser.error("Use results/tmp/exp019-phase6b")
    protocol, rows = preflight(args.data_root)
    benchmarks = run / "host"
    benchmarks.mkdir(exist_ok=True)
    manifest = benchmarks / "manifest.json"
    settings = {"source": digest(Path(__file__)), "seal": read(run / "seal-verification.json"),
                "prepared": protocol["host"]["prepared_repeats"], "raw": protocol["host"]["raw_repeats"],
                "host_workers": 1, "cpu_parallel_optional": "not scheduled"}
    if manifest.exists() and read(manifest) != settings:
        raise ValueError("Host benchmark manifest changed")
    save(manifest, settings)
    if not all(path_for(run / "main", r).is_file() and read(path_for(run / "main", r))["status"] != "RUNNING"
               for r in rows):
        raise ValueError("Run serial operating measurements after all functional cases settle")
    physical_sample(args.data_root, run, rows, protocol)
    for patch in protocol["holdouts"]:
        paths = ((r, path_for(run / "main", r)) for r in rows if r["patch"] == patch)
        records = [(row, path, read(path)) for row, path in paths]
        packets, _, _, _ = checked_identities(records)
        link_for_benchmark(records, run / "host-wire-checkpoints")
        if not (benchmarks / f"{patch}.json").exists():
            measure_patch(args.data_root, patch, benchmarks, run / "host-wire-checkpoints")
        target = benchmarks / f"{patch}-stages.json"
        if not target.exists():
            data = prepare_patch(args.data_root, patch)
            verify_prepared(data, protocol["input_fingerprints"][patch])
            save(target, detail_stages(data, packets, protocol))


if __name__ == "__main__":
    main()
