"""Publish Phase 5 development evidence, keeping unfinished cells explicit."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path

from .cost_model import access_estimate, bandwidth_crossings, deterministic_timeline, packing_break_even, sequence
from .phase5 import PROTOCOL, REPO, SOURCE, case_id, cases, read, save


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def stable(record):
    return {k: record[k] for k in ("hashes", "packet_sha256", "last_sha256", "output_sha256",
                                     "d", "stats", "partition", "bounded_peak")}


def project(record):
    d, stats = record["d"], record["stats"]
    group, policy, f, fmt, memory, width = record["case"]
    partitions = record["partition"]
    current = dict(patch=record["patch"], variant=group, policy=policy, fraction=f,
                   format=fmt, memory=memory, width=width, status=record["status"],
                   evidence=record.get("evidence", "executed"), reserved_sram=partitions["total"],
                   peak_sram=record["bounded_peak"], peak_slots=stats.get("peak_slots", 0),
                   peak_row=stats.get("peak_row_bytes", 0),
                   peak_slot_row=stats.get("peak_overlap_bytes", 0),
                   cache_reserved=partitions["cache"], lookup_reserved=partitions.get("lookup", 0),
                   row_reserved=partitions.get("row", 0), slot_capacity=partitions.get("slots", 0),
                   slot_reserved=partitions.get("slots", 0) * partitions.get("slot_bytes", 0),
                   control_reserved=partitions["control"], io_reserved=partitions["io"],
                   staging_reserved=partitions["staging"], fifo_reserved=partitions["fifo"],
                   output_support=d["output_nnz"], overflow=record["overflow"],
                   empty_rows=record["zero_rows"] if "zero_rows" in record else record["empty_rows"],
                   output_sha256=record["output_sha256"],
                   host_prep_checkpoint_ns=record["prep_ns"], host_post_checkpoint_ns=record["post_ns"],
                   validation_wall_ns=record["wall_ns"], process_peak_wset=record.get("process_peak_wset"),
                   early=record.get("early"), lead_edges=record.get("lead_edges"),
                   last_bytes=0 if policy == "A" else d["h2d_bytes"] - d.get("base_packet_bytes", d["h2d_bytes"]),
                   kernel_legacy_comparable=(d["kernel_bytes"] if policy == "A" else None))
    # The Phase 4 checkpoint embeds the last payload in schedule_control.
    if policy != "A":
        last = record["last"]
        current["last_bytes"] = 64 + (d["active_contributions"] + 7) // 8
        if last.get("active") is not None and last["active"] != d["active_contributions"]:
            raise ValueError("Key last work count differs from PE")
    current.update({f"ledger_{k}": v for k, v in d.items()})
    current.update({f"control_{k}": v for k, v in stats.items()})
    current["kernel_expanded"] = d["kernel_bytes"] + d["map_lookup_bytes"]
    current["device_total_expanded"] = d["ingress_dram_bytes"] + current["kernel_expanded"] + d["readback_bytes"]
    current["input_packet_bytes"] = d["h2d_bytes"] - current["last_bytes"]
    current["lookup_sram_bytes"] = (2 * (stats.get("lookup_reads", 0) + stats.get("lookup_writes", 0))
                                    + stats.get("lookup_reset_bytes", 0)
                                    + stats.get("bitmap_reads", 0) + stats.get("bitmap_writes", 0))
    current["slot_value_sram_bytes"] = 8 * (stats.get("slot_state_reads", 0) + stats.get("slot_state_writes", 0))
    if not current["peak_sram"] <= current["reserved_sram"] == 65536:
        raise ValueError("Inconsistent SRAM extent")
    return current


def comparisons(rows):
    by = {(r["patch"], r["variant"], r["policy"], r["fraction"], r["format"], r["width"]): r for r in rows}
    paired = defaultdict(list)
    for key, candidate in by.items():
        patch, variant, policy, f, fmt, width = key
        if variant == "control":
            kind, old = "partition-controls", by.get((patch, "baseline", policy, f, "C3", width))
        elif variant != "baseline":
            kind, old = "optimization-deltas", by.get((patch, "baseline", policy, f, fmt, width))
        elif f == 23 and width == 8:
            kind, old = "precision-storage-comparison", by.get((patch, "baseline", policy, f, fmt, 5))
        elif f == 23 and width == 5:
            kind, old = "precision-storage-comparison", by.get((patch, "baseline", policy, 18, fmt, 4))
        else:
            continue
        if old is None:
            continue
        fields = ("peak_sram", "kernel_expanded", "ledger_h2d_bytes", "ledger_d2h_bytes",
                  "lookup_sram_bytes", "control_row_spill_cells", "control_peak_overlap_bytes")
        paired[kind].append(dict(patch=patch, policy=policy, fraction=f, variant=variant,
                                 compared_to=old["variant"], compared_fraction=old["fraction"],
                                 fmt=fmt, compared_format=old["format"],
                                 width=width, compared_width=old["width"],
                                 **{k + "_new": candidate.get(k, 0) for k in fields},
                                 **{k + "_old": old.get(k, 0) for k in fields},
                                 **{k + "_delta": candidate.get(k, 0) - old.get(k, 0) for k in fields}))
    return paired


def host_rows(benchmarks):
    for patch, report in benchmarks.items():
        for stage in ("raw_prepare", "cpu_prepared", "cpu_raw"):
            yield {"patch": patch, "stage": stage, "condition": "common", **report[stage]}
        for label, stages in report["encoder"].items():
            for stage, times in stages.items():
                yield {"patch": patch, "stage": stage, "condition": label, **times}
        for label, times in report["decoder"].items():
            yield {"patch": patch, "stage": "restore", "condition": label, **times}


def annotate_pareto(rows, keys):
    return [row | {"dominated_by": "|".join(
        peer["candidate"] for peer in rows
        if all(peer[k] <= row[k] for k in keys) and any(peer[k] < row[k] for k in keys))}
        for row in rows]


def replay_rows(main, replay, config):
    if not replay:
        return []
    rows = []
    for patch in config["patches"]:
        for case in cases(config):
            name = case_id(case) + ".json"
            check = replay / patch / name
            origin = main / patch / name
            if not check.is_file() or not origin.is_file():
                continue
            # Phase 4 A/B retention did not persist every field in the same
            # scope that Phase 5 does, so compare shared deterministic fields.
            original, repeated = read(origin), read(check)
            a, b = stable(original), stable(repeated)
            for target, source in ((a, original), (b, repeated)):
                target["nominal_zero_host_event"] = deterministic_timeline(source, config["scenarios"]["nominal"])
            status = "PASS" if a == b else "DIFFERENT"
            rows.append(dict(patch=patch, case=name, status=status,
                             differing_fields=[k for k in a if a[k] != b[k]],
                             sha256=sha256(json.dumps(b, sort_keys=True).encode()).hexdigest()))
    return rows


def publish(main, benchmark, replay, out):
    cfg = read(PROTOCOL)
    out.mkdir(parents=True, exist_ok=True)
    benches = {p.stem: read(p) for p in benchmark.glob("patch_*.json")} if benchmark else {}
    matrix, valid, physical = [], [], []
    records_by_name = defaultdict(list)
    for patch in cfg["patches"]:
        by_precision = {}
        by_last = {}
        by_packet = {}
        by_cache = {}
        by_output = {}
        for case in cases(cfg):
            name = case_id(case)
            path = main / patch / (name + ".json")
            failure = path.with_suffix(".failure.json")
            item = dict(patch=patch, case=name, group=case[0], status="PENDING")
            if path.is_file():
                record = read(path)
                current = project(record)
                equal = by_precision.setdefault(case[2], record["hashes"])
                if equal != record["hashes"]:
                    raise ValueError(f"Inconsistent precision output for {patch} {name}")
                _, policy, f, fmt, memory, width = case
                identities = [(by_packet, (f, fmt), record["packet_sha256"]),
                              (by_cache, (f, fmt, memory), record.get("cache_sha256")),
                              (by_last, f, record["last_sha256"]),
                              (by_output, ("key" if policy == "B" else "csr", f, width),
                               record["output_sha256"])]
                for memo, key, digest in identities:
                    if digest is not None and memo.setdefault(key, digest) != digest:
                        raise ValueError(f"Inconsistent shared wire or cache trace for {patch} {name}")
                lifecycle = benches.get(patch, {}).get("key_lifecycle", {}).get(str(f), {})
                if policy != "A" and current["early"] is None and lifecycle:
                    current.update(early=lifecycle["early"], lead_edges=lifecycle["lead_edges"])
                valid.append(current)
                estimate = access_estimate(record, cfg["granule_bytes"])
                _, _, f, fmt, memory, _ = case
                trace = benches.get(patch, {}).get("physical", {}).get(f"{f}-{fmt}-{memory}", {})
                physical.append(dict(patch=patch, case=name, **estimate, **trace))
                records_by_name[name].append(record)
                item.update(status="PASS", evidence=current["evidence"], output_sha256=record["output_sha256"])
            elif failure.is_file():
                item.update(status="FAIL", detail=read(failure)["detail"])
            matrix.append(item)
    write_csv(out / "candidate-matrix.csv", matrix)
    write_csv(out / "functional-validation.csv", valid)
    write_csv(out / "baseline-development-results.csv", [r for r in valid if r["variant"] == "baseline"])
    write_csv(out / "optimized-development-results.csv", [r for r in valid if r["variant"] not in {"baseline", "control"}])
    write_csv(out / "physical-access-model.csv", physical)
    write_csv(out / "memory-occupancy.csv", [{k: v for k, v in r.items() if "_sram" in k or not k.startswith(("ledger_", "control_"))} for r in valid])
    write_csv(out / "traffic-ledger.csv", valid)
    historical = REPO / "results/exp019/phase2b/f18-f23-comparison.csv"
    with historical.open(encoding="utf-8", newline="") as handle:
        precision = [
            {k: v for k, v in row.items() if k == "patch" or k.startswith(("f18_", "f23_"))}
            | {"evidence": "Phase 2-B retained", "independent_c4": "BLOCKED"}
            for row in csv.DictReader(handle) if row["patch"] in cfg["patches"]
        ]
    write_csv(out / "precision-accuracy-context.csv", precision)
    paired_totals = []
    for name, rows in comparisons(valid).items():
        write_csv(out / (name + ".csv"), rows)
        group_by = ("policy", "variant", "compared_to", "fraction", "compared_fraction", "fmt",
                    "compared_format", "width", "compared_width")
        groups = defaultdict(list)
        for row in rows:
            groups[tuple(row[k] for k in group_by)].append(row)
        for ids, cohort in groups.items():
            if len(cohort) != len(cfg["patches"]):
                continue
            for key in ("kernel_expanded", "ledger_h2d_bytes", "ledger_d2h_bytes", "lookup_sram_bytes"):
                before = sum(r[key + "_old"] for r in cohort)
                after = sum(r[key + "_new"] for r in cohort)
                paired_totals.append(dict(comparison=name, **dict(zip(group_by, ids, strict=True)),
                                          metric=key, old_bytes=before, new_bytes=after,
                                          delta_bytes=after - before, weighted_reduction=(before - after) / before
                                          if before else None))
    write_csv(out / "paired-development-totals.csv", paired_totals)
    for name, policy in (("lookup-comparison", "BC"), ("row-buffer-sensitivity", "C"), ("output-format-comparison", "B")):
        write_csv(out / (name + ".csv"), [r for r in valid if r["policy"] in policy])
    write_csv(out / "b-compact-wire-projection.csv", [
        dict(patch=r["patch"], fraction=r["fraction"], format=r["format"], width=r["width"],
             current_bytes=r["ledger_d2h_bytes"],
             projected_bytes=64 + 2 * r["ledger_cells"] + (2 + r["width"]) * r["output_support"],
             status="design_projection_unimplemented")
        for r in valid if r["policy"] == "B" and r["variant"] == "baseline"])
    write_csv(out / "row-distribution.csv", [
        dict(patch=patch, fraction=f, **dist) for patch, bench in benches.items()
        for f, dist in bench.get("row_distribution", {}).items()])
    host = list(host_rows(benches))
    write_csv(out / "host-benchmark.csv", host)
    write_csv(out / "cpu-baseline.csv", [r for r in host if r["stage"].startswith("cpu")])
    sys_rows = []
    for name, records in records_by_name.items():
        if len(records) != len(cfg["patches"]):
            continue
        for label, rates in cfg["scenarios"].items():
            for boundary in ("prepared", "raw"):
                result = sequence(records, rates, benches, boundary)
                if result is not None:
                    sys_rows.append(dict(scenario=label, candidate=name, group=records[0]["case"][0],
                                         boundary=boundary, **result))
    for label in cfg["scenarios"]:
        for boundary in ("prepared", "raw"):
            cohort = [r for r in sys_rows if r["scenario"] == label and r["boundary"] == boundary
                      and r["group"] == "baseline"]
            if len(cohort) != 18:
                continue
            for rank, row in enumerate(sorted(cohort, key=lambda r: r["makespan_ns"]), 1):
                row["baseline_rank"] = rank
    diagnostic_names = {"baseline-A-F18-B0-M0-4B", "B-B-F18-B0-M0-4B", "C-C-F18-B0-M0-4B",
                        "C-wide-C-F18-B0-M0-4B"}
    for label in cfg["scenarios"]:
        for boundary in ("prepared", "raw"):
            cohort = [r for r in sys_rows if r["scenario"] == label and r["boundary"] == boundary
                      and r["candidate"] in diagnostic_names]
            if len(cohort) == len(diagnostic_names):
                for rank, row in enumerate(sorted(cohort, key=lambda r: r["makespan_ns"]), 1):
                    row["optimization_diagnostic_rank"] = rank
    write_csv(out / "bandwidth-sensitivity.csv", sys_rows)
    write_csv(out / "system-model-results.csv", [r for r in sys_rows if r["scenario"] == "nominal"])
    crossings, packed_thresholds = [], []
    for first, records in records_by_name.items():
        if len(records) != len(cfg["patches"]):
            continue
        if first.startswith("control-"):
            second = first.replace("control-", "baseline-", 1).replace("-B0-", "-C3-")
        elif first.startswith("baseline-") and "-F23-" in first and first.endswith("-5B"):
            second = first.removesuffix("-5B") + "-8B"
        else:
            continue
        if len(records_by_name.get(second, [])) != len(cfg["patches"]):
            continue
        if first.endswith("-5B") and first.startswith("baseline-"):
            packed_thresholds.append(dict(packed=first, aligned=second,
                host_evidence="serial_medians" if len(benches) == len(cfg["patches"]) else "checkpoint_diagnostic",
                **packing_break_even(records, records_by_name[second], benches, cfg["scenarios"]["nominal"])))
        for axis, name in enumerate(("PCIe", "DRAM")):
            crossings.append(dict(first=first, second=second, axis=name,
                                  **bandwidth_crossings(records, records_by_name[second], benches,
                                                       cfg["scenarios"]["nominal"], axis)))
    write_csv(out / "bandwidth-crossings.csv", crossings)
    write_csv(out / "f23-packing-break-even.csv", packed_thresholds)
    aggregates = []
    for name, records in records_by_name.items():
        if len(records) != len(cfg["patches"]):
            continue
        rows = [project(r) for r in records]
        aggregates.append(dict(candidate=name, group=rows[0]["variant"], fraction=rows[0]["fraction"],
                               peak_sram=max(r["peak_sram"] for r in rows),
                               dram=sum(r["device_total_expanded"] for r in rows),
                               kernel_dram=sum(r["kernel_expanded"] for r in rows),
                               h2d=sum(r["ledger_h2d_bytes"] for r in rows),
                               d2h=sum(r["ledger_d2h_bytes"] for r in rows),
                               lookup_sram=sum(r["lookup_sram_bytes"] for r in rows),
                               row_spill_cells=sum(r.get("control_row_spill_cells", 0) for r in rows)))
    keys = ("peak_sram", "dram", "h2d", "d2h")
    grouped = defaultdict(list)
    for row in aggregates:
        grouped[(row["group"], row["fraction"])].append(row)
    write_csv(out / "pareto-comparison.csv", [
        row for rows in grouped.values() for row in annotate_pareto(rows, keys)])
    diagnostics = [r for r in aggregates if r["candidate"] in diagnostic_names]
    write_csv(out / "optimization-pareto.csv", annotate_pareto(diagnostics, keys))
    save(out / "reproducibility.json", {"representative": replay_rows(main, replay, cfg)})
    initial = read(main / "manifest.json")
    (out / "protocol.json").write_bytes(PROTOCOL.read_bytes())
    histories = {}
    for phase in ("phase1a", "phase1b", "phase2a", "phase2b", "phase3", "phase4"):
        path = REPO / f"results/exp019/{phase}/manifest.json"
        if path.is_file():
            histories[phase] = sha256(path.read_bytes()).hexdigest()
    phase3 = read(REPO / "results/exp019/phase3/manifest.json")["main"]["sources"]
    if any(sha256((SOURCE / name).read_bytes()).hexdigest() != digest for name, digest in phase3.items()):
        raise ValueError("Phase 3 source pin differs")
    save(out / "manifest.json", initial | {"preserved_manifest_sha256": histories, "report_sources": {
        name: sha256((SOURCE / name).read_bytes()).hexdigest() for name in
        ("benchmark_interfaces.py", "cost_model.py", "summarize_development.py", "plot_development.py",
         "phase5_shard.py", "test_phase5.py")},
        "host_benchmark_sha256": {p.stem: sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(benchmark.glob("patch_*.json"))} if benchmark else {},
        "replay_manifest_sha256": sha256((replay / "manifest.json").read_bytes()).hexdigest() if replay else None,
        "shards": [read(p) for p in sorted(main.parent.glob("shard-*/manifest.json"))]})
    return matrix, aggregates, sys_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    publish(args.main, args.benchmark, args.replay, args.output)


if __name__ == "__main__":
    main()
