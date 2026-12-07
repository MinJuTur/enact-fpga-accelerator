"""Publish Phase 6-B outcomes without altering the frozen evaluation."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import shutil

from .cost_model import access_estimate, bandwidth_crossings, deterministic_timeline, sequence
from .evaluation_protocol import digest, verify_seal
from .heldout_evaluation import checked_identities
from .integrated_output import pad_for
from .phase5 import PRIOR, RAW, read, save
from .phase6a import csv_rows
from .phase6b import SEAL, matrix_rows, path_for
from .summarize_development import annotate_pareto, host_rows, project, write_csv


def label(row):
    return row["case_id"].removeprefix(row["patch"] + "-")


def measured_times(benches, endpoint):
    samples = deepcopy(benches)
    for bench in samples.values():
        bench["raw_prepare"]["median_ns"] = bench["raw_prepare"][endpoint]
        for entry in bench["encoder"].values():
            for stage in entry.values():
                stage["median_ns"] = stage[endpoint]
        for stage in bench["decoder"].values():
            stage["median_ns"] = stage[endpoint]
    return samples


def load_cases(rows, run):
    statuses, records = [], []
    grouped = defaultdict(list)
    for row in rows:
        path = path_for(run / "main", row)
        result = read(path) if path.exists() else {"status": "PLANNED"}
        statuses.append(row | {"status": result["status"], "error": result.get("error", ""),
                               "checkpoint_sha256": digest(path) if path.exists() else ""})
        if result["status"] == "PASS":
            if result["row"] != row:
                raise ValueError("Checkpoint does not match sealed row")
            grouped[row["patch"]].append((row, path, result))
            records.append((row, result))
    for complete in grouped.values():
        checked_identities(complete)
        values = {}
        for row, _, r in complete:
            if values.setdefault(row["fraction"], r["hashes"]) != r["hashes"]:
                raise ValueError("Within-precision CSR fingerprint changed")
    return statuses, records


def case_tables(records, benches, stage_records):
    detailed, physical = [], []
    for row, record in records:
        stats = record["stats"]
        r = project(record) | row | {"candidate": label(row), "status": "PASS", **record["workload"]}
        r.update({f"peak_region_{key}": v for key, v in record["peak"].items()})
        r.update({f"hash_{key}": v for key, v in record["hashes"].items()})
        r["packet_sha256"] = record["packet_sha256"]
        r["last_sha256"] = record["last_sha256"]
        r["cache_sha256"] = record["cache_sha256"]
        r["wire_bytes_reconciled"] = (r["ledger_output"] == r["ledger_d2h_bytes"]
                                      and r["ledger_h2d_bytes"] == r["input_packet_bytes"] + r["last_bytes"])
        r["logical_before_map"] = r["ledger_kernel_bytes"]
        r["legacy_exp015_scope"] = r["ledger_kernel_bytes"] if row["interface"] == "A" else None
        for event in ("row_spill_init", "row_spill_write", "row_drain_read", "key_spill_init", "key_spill_clear",
                      "partial_write", "partial_read", "index_init", "last_read", "final_write", "dma_readback"):
            item = record["events"].get(event, {})
            r[event + "_logical_bytes"] = item.get("payload", 0) + item.get("metadata", 0)
            r[event + "_requests"] = item.get("count", 0)
        nnz, width = r["output_support"], row["state_width"]
        r["d2h_header"] = 64
        r["d2h_cell_or_pointers"] = 4 * nnz if row["interface"] == "B" else 8 * (r["geometry_cells"] + 1)
        r["d2h_gene_indices"] = 4 * nnz
        r["d2h_states"] = width * nnz
        r["d2h_padding"] = 0 if row["interface"] == "B" else pad_for(row["fraction"], width, nnz)
        if sum(r[key] for key in ("d2h_header", "d2h_cell_or_pointers", "d2h_gene_indices",
                                  "d2h_states", "d2h_padding")) != r["ledger_d2h_bytes"]:
            raise ValueError("Output wire sections differ from D2H checkpoint")
        r["internal_row_bytes"] = stats.get("row_read", 0) + stats.get("row_write", 0)
        r["known_sram_data_access_bytes"] = None if row["interface"] == "A" else (
            r["lookup_sram_bytes"] + r["slot_value_sram_bytes"] + r["internal_row_bytes"])
        r["address_covered"] = "X/cache, wire and scoped 64B estimates; representative dense trace separately"
        f, fmt, mem = (row[k] for k in ("fraction", "format", "memory"))
        bench = benches.get(row["patch"], {})
        packet = stage_records.get(row["patch"], {}).get(f"{f}-{fmt}", {})
        components = packet.get("_wire_sizes", {})
        if components and sum(components.values()) != r["input_packet_bytes"]:
            raise ValueError("Packet sections do not reconcile to H2D wire")
        r.update({f"h2d_section_{name}": value for name, value in components.items()})
        r["b3_schedule_sha256"] = packet.get("_schedule_sha256")
        life = bench.get("key_lifecycle", {}).get(str(f), {})
        if row["interface"] in "BC" and life:
            if life["completed"] != record["d"]["output_nnz"]:
                raise ValueError("Lifecycle benchmark has different key count")
            r["early"] = life["early"]
            r["early_fraction"] = life["early"] / life["completed"] if life["completed"] else None
            r["early_mean_edge_lead"] = life["lead_edges"] / life["early"] if life["early"] else None
        r["oracle_all_arrays_match"] = True
        detailed.append(r)
        trace = bench.get("physical", {}).get(f"{f}-{fmt}-{mem}", {})
        physical.append(dict(case_id=row["case_id"], patch=row["patch"], **access_estimate(record, 64), **trace))
    return detailed, physical


def pairs(detail):
    by = {(x["patch"], x["interface"], x["fraction"], x["format"], x["memory"], x["state_width"]): x for x in detail}
    output = {"partition-controls": [], "storage-sensitivity": []}
    measures = ("kernel_expanded", "ledger_h2d_bytes", "ledger_d2h_bytes", "peak_sram", "lookup_sram_bytes")
    for key, current in by.items():
        patch, policy, f, fmt, mem, width = key
        requests = []
        if fmt == "C3":
            requests.append(("partition-controls", by.get((patch, policy, f, "B0", "M1", width))))
        if f == 23 and width == 5:
            requests.append(("storage-sensitivity", by.get((patch, policy, f, fmt, mem, 8))))
        for group, before in requests:
            if before is not None:
                output[group].append(dict(patch=patch, policy=policy, fraction=f, target=current["candidate"],
                                          reference=before["candidate"],
                                          **{m + "_target": current[m] for m in measures},
                                          **{m + "_reference": before[m] for m in measures},
                                          **{m + "_saving_fraction": (before[m] - current[m]) / before[m]
                                             if before[m] else None for m in measures}))
    return output


def aggregate(detail, patch_count):
    result = []
    names = {r["candidate"]: r for r in detail}
    group_rows = defaultdict(list)
    for row in detail:
        group_rows[row["candidate"]].append(row)
    for name, group in group_rows.items():
        row = names[name]
        if len(group) != patch_count:
            continue
        counts = dict(candidate=name, role=row["role"], interface=row["interface"], fraction=row["fraction"],
                      format=row["format"], memory=row["memory"], state_width=row["state_width"],
                      patches=len(group), functional="PASS", capacity="PASS", c4="BLOCKED",
                      peak_sram=max(x["peak_sram"] for x in group),
                      worst_peak_patch=max(group, key=lambda x: x["peak_sram"])["patch"],
                      reserved_sram=max(x["reserved_sram"] for x in group))
        sums = {"dram": "kernel_expanded", "device_dram_with_dma": "device_total_expanded", "h2d": "ledger_h2d_bytes",
                "d2h": "ledger_d2h_bytes", "lookup_sram": "lookup_sram_bytes", "row_sram": "internal_row_bytes",
                "contributions": "ledger_active_contributions", "output_keys": "output_support"}
        counts.update({new: sum(x[old] for x in group) for new, old in sums.items()})
        known = [x["known_sram_data_access_bytes"] for x in group]
        counts["known_sram_data_access_bytes"] = sum(known) if None not in known else None
        for name_stat in ("spills", "reloads", "row_spill_cells", "allocations", "reuses"):
            counts[name_stat] = sum(int(x.get("control_" + name_stat, 0)) for x in group)
        early = [x.get("early") for x in group]
        if None not in early and counts["output_keys"]:
            counts["early_fraction"] = sum(early) / counts["output_keys"]
        result.append(counts)
    return result


def system_results(groups, roles, protocol, benches):
    batch, per_patch, envelopes, sensitivities, breaks, ties = [], [], [], [], [], []
    required = protocol["holdouts"]
    if list(benches) != required:
        return batch, per_patch, envelopes, sensitivities, breaks, ties
    cfg = protocol["model"]
    scenarios = cfg["scenarios"]
    nominal = scenarios["nominal"]
    ends = {k: measured_times(benches, k) for k in ("min_ns", "max_ns")}
    accepted = {name: records for name, records in groups.items() if [r["patch"] for r in records] == required}
    for name, records in accepted.items():
        for scenario, args in scenarios.items():
            for boundary in ("prepared", "raw"):
                result = sequence(records, args, benches, boundary)
                batch.append(dict(candidate=name, role=roles[name], scenario=scenario, boundary=boundary, **result))
                for record in records:
                    per_patch.append(dict(candidate=name, patch=record["patch"], scenario=scenario, boundary=boundary,
                                          **sequence([record], args, benches, boundary)))
        for boundary in ("prepared", "raw"):
            limits = {k: sequence(records, nominal, source, boundary)["makespan_ns"] for k, source in ends.items()}
            mid = sequence(records, nominal, benches, boundary)["makespan_ns"]
            envelopes.append(dict(candidate=name, boundary=boundary, median_ns=mid, **limits))
        for rate in cfg["f23_rate_grid"] if records[0]["case"][2] == 23 else ():
            args = nominal.copy()
            args[3] = rate
            sensitivities.append(dict(candidate=name, kind="f23_issue_rate", parameter=rate,
                                      makespan_ns=sequence(records, args, benches, "prepared")["makespan_ns"]))
        for extra in cfg["f23_packed_penalty_ns_per_output"] if name.endswith("5B") else ():
            value = sequence(records, nominal, benches, "prepared", extra_ns_per_output=extra)["makespan_ns"]
            sensitivities.append(dict(candidate=name, kind="packed_ns_per_output", parameter=extra, makespan_ns=value))
    for scenario in scenarios:
        for boundary in ("prepared", "raw"):
            primary = [r for r in batch if r["scenario"] == scenario and r["boundary"] == boundary and r["role"] == "primary"]
            for i, row in enumerate(sorted(primary, key=lambda r: (r["makespan_ns"], r["candidate"])), 1):
                row["rank"] = i
    p = [r for r in envelopes if r["boundary"] == "prepared" and roles[r["candidate"]] == "primary"]
    for a, b in combinations(p, 2):
        overlap = max(a["min_ns"], b["min_ns"]) <= min(a["max_ns"], b["max_ns"])
        ties.append(dict(first=a["candidate"], second=b["candidate"], host_envelope_overlap=overlap,
                         median_difference_ns=a["median_ns"] - b["median_ns"]))
    for name, records in accepted.items():
        if "-B0-M1-" in name:
            alternate = name.replace("-B0-M1-", "-C3-M1-")
        elif name.endswith("5B") and roles[name] == "storage_sensitivity":
            alternate = name.removesuffix("5B") + "8B"
        else:
            continue
        if alternate in accepted:
            for axis, axis_name in enumerate(("PCIe", "DRAM")):
                breaks.append(dict(first=name, second=alternate, axis=axis_name,
                                   **bandwidth_crossings(records, accepted[alternate], benches, nominal, axis)))
    rate_grid = defaultdict(list)
    for r in sensitivities:
        if r["kind"] == "f23_issue_rate":
            rate_grid[r["candidate"]].append((r["parameter"], r["makespan_ns"]))
    for name, samples in rate_grid.items():
        if roles[name] != "primary" or not name.endswith("8B"):
            continue
        f18 = name.replace("-F23-", "-F18-").removesuffix("8B") + "4B"
        if f18 not in accepted:
            continue
        target = sequence(accepted[f18], nominal, benches, "prepared")["makespan_ns"]
        margins = [(rate, value - target) for rate, value in samples]
        swaps = [(a[0], b[0]) for a, b in zip(margins[:-1], margins[1:]) if a[1] * b[1] < 0]
        breaks.append(dict(first=name, second=f18, axis="F23_issue_rate", tie_rate_brackets=swaps,
                           rate_and_delta_ns=margins))
    return batch, per_patch, envelopes, sensitivities, breaks, ties


def development_comparison(totals):
    dev = {r["candidate"]: r for r in csv_rows(PRIOR / "phase5/pareto-comparison.csv")}
    model = {r["candidate"]: r["makespan_ns"] for r in csv_rows(PRIOR / "phase5/system-model-results.csv")
             if r["scenario"] == "nominal" and r["boundary"] == "prepared"}
    rows = []
    for r in totals:
        name = r["candidate"]
        other = dev.get(("control-" if r["role"] == "partition_control" else "baseline-") + name)
        if other:
            rows.append(dict(candidate=name, development_cohort="Phase 5 baseline", development_patches=4, heldout_patches=r["patches"],
                             implementation="same A" if r["interface"] == "A" else "development direct lookup; holdout dirty",
                             development_peak=int(other["peak_sram"]), holdout_peak=r["peak_sram"],
                             development_dram=int(other["kernel_dram"]), holdout_dram=r["dram"],
                             development_h2d=int(other["h2d"]), holdout_h2d=r["h2d"],
                             development_d2h=int(other["d2h"]), holdout_d2h=r["d2h"],
                             development_prepared_model_ns=model.get(other["candidate"]),
                             holdout_prepared_model_ns=r.get("prepared_makespan_ns")))
        if r["interface"] in "BC" and name.endswith("F18-B0-M0-4B"):
            improved = dev.get(r["interface"] + "-" + name)
            if improved:
                rows.append(dict(candidate=name, development_cohort="Phase 5 optimized", development_patches=4,
                                 heldout_patches=r["patches"], implementation="matched dirty variant",
                                 development_peak=int(improved["peak_sram"]), holdout_peak=r["peak_sram"],
                                 development_dram=int(improved["kernel_dram"]), holdout_dram=r["dram"],
                                 development_h2d=int(improved["h2d"]), holdout_h2d=r["h2d"],
                                 development_d2h=int(improved["d2h"]), holdout_d2h=r["d2h"],
                                 development_prepared_model_ns=model.get(improved["candidate"]),
                                 holdout_prepared_model_ns=r.get("prepared_makespan_ns")))
    return rows


def paired_totals(given, patch_count):
    for kind, rows in given.items():
        comparisons = defaultdict(list)
        for row in rows:
            comparisons[row["reference"], row["target"]].append(row)
        for (source, target), matches in comparisons.items():
            if len(matches) != patch_count:
                continue
            for measure in ("kernel_expanded", "ledger_h2d_bytes", "ledger_d2h_bytes", "lookup_sram_bytes"):
                a = sum(row[measure + "_reference"] for row in matches)
                b = sum(row[measure + "_target"] for row in matches)
                yield dict(comparison=kind, metric=measure, reference=source, target=target,
                           reference_bytes=a, target_bytes=b, delta_bytes=b - a,
                           weighted_saving_fraction=(a - b) / a if a else None)


def replay_digests(run, replay_results, rows, protocol):
    by_name = {r["case_id"]: r for r in rows}
    nominal = protocol["model"]["scenarios"]["nominal"]
    for r in replay_results:
        if r["status"] != "PASS":
            yield r
            continue
        first = read(path_for(run / "main", by_name[r["case"]]))
        second = read(path_for(run / "replay", by_name[r["case"]]))
        values = {}
        for key, record in (("original", first), ("repeat", second)):
            model = deterministic_timeline(record, nominal)
            values[key + "_event_sha256"] = sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()
        if values["original_event_sha256"] != values["repeat_event_sha256"]:
            raise ValueError("Replayed deterministic event trace changed")
        yield r | values


def publish(run, out):
    protocol = verify_seal(SEAL)
    rows = matrix_rows()
    statuses, records = load_cases(rows, run)
    host_dir = run / "host"
    benches = {p: read(host_dir / (p + ".json")) for p in protocol["holdouts"]
               if (host_dir / (p + ".json")).exists()}
    out.mkdir(parents=True, exist_ok=True)
    stage_records = {p: read(host_dir / (p + "-stages.json")) for p in benches
                     if (host_dir / (p + "-stages.json")).exists()}
    detail, physical = case_tables(records, benches, stage_records)
    groups, roles = defaultdict(list), {}
    for row, record in records:
        groups[label(row)].append(record)
        roles[label(row)] = row["role"]
    totals = aggregate(detail, len(protocol["holdouts"]))
    batch, single, envelopes, sensitivities, transitions, ties = system_results(groups, roles, protocol, benches)
    for row in totals:
        name = row["candidate"]
        for result in batch:
            if result["candidate"] == name and result["scenario"] == "nominal":
                boundary = result["boundary"]
                for field in ("makespan_ns", "first_ns", "patches_per_s", "prep_ns", "post_ns", "rank"):
                    row[boundary + "_" + field] = result.get(field)
        prep = next((r for r in envelopes if r["candidate"] == name and r["boundary"] == "prepared"), None)
        if prep:
            row.update(host_min_ns=prep["min_ns"], host_max_ns=prep["max_ns"])
        row["scenario_prepared_ranks"] = {r["scenario"]: r["rank"] for r in batch
            if r["candidate"] == name and r["boundary"] == "prepared" and "rank" in r}
    primary = [r for r in totals if r["role"] == "primary"]
    pareto = []
    for f in (18, 23):
        pareto.extend(annotate_pareto([r for r in primary if r["fraction"] == f],
                                     ("peak_sram", "dram", "h2d", "d2h")))
    host = list(host_rows(benches))
    for p, stages in stage_records.items():
        host.extend({"patch": p, "condition": condition, "stage": stage, **times}
                    for condition, parts in stages.items() for stage, times in parts.items() if not stage.startswith("_"))
    precision = [r | {"evidence": "Phase 2-B retained", "independent_c4": "BLOCKED"}
                 for r in csv_rows(PRIOR / "phase2b/f18-f23-comparison.csv") if r["patch"] in protocol["holdouts"]]
    paired = pairs(detail)
    primary_status = defaultdict(Counter)
    for r in statuses:
        if r["role"] == "primary":
            primary_status[label(r)][r["status"]] += 1
    for filename, table in {
        "evaluation-matrix-results": statuses, "functional-validation": detail, "primary-results": primary,
        "primary-case-status": [dict(candidate=name, **dict(counts)) for name, counts in primary_status.items()],
        "case-aggregates": totals, "memory-occupancy": detail, "slot-lifecycle": [r for r in detail if r["interface"] in "BC"],
        "lookup-comparison": [r for r in detail if r["interface"] in "BC"],
        "row-buffer-results": [r for r in detail if r["interface"] == "C"],
        "traffic-ledger": detail, "physical-access-coverage": physical, "host-benchmark": host,
        "cpu-baseline": [r for r in host if r["stage"].startswith("cpu")], "bandwidth-sensitivity": batch,
        "system-model-results": [r for r in batch if r["scenario"] == "nominal"], "patch-service-results": single,
        "uncertainty-analysis": envelopes, "host-tie-comparison": ties, "service-rate-sensitivity": sensitivities,
        "break-even-results": transitions, "precision-comparison": precision, "pareto-comparison": pareto,
        "development-vs-heldout": development_comparison(totals),
        "paired-weighted-totals": list(paired_totals(paired, len(protocol["holdouts"]))), **paired
    }.items():
        write_csv(out / (filename + ".csv"), table)
    if (run / "physical-sample.json").exists():
        shutil.copyfile(run / "physical-sample.json", out / "physical-sample.json")
    if (run / "reproducibility.json").exists():
        save(out / "reproducibility.json",
             list(replay_digests(run, read(run / "reproducibility.json"), rows, protocol)))
    shutil.copyfile(SEAL / "evaluation-protocol.json", out / "protocol.json")
    seal = read(run / "seal-verification.json")
    save(out / "seal-verification.json", seal)
    times = [(datetime.fromisoformat(record["started"]), datetime.fromisoformat(record["finished"]))
             for _, record in records]
    execution = dict(functional_completed_window_s=(max(b for _, b in times) - min(a for a, _ in times)).total_seconds()
                     if times else None, functional_worker_peak_wset=max(
                         (r["process_peak_wset"] for _, r in records), default=0),
                     host_patch_benchmark_wall_s=sum(bench["wall_ns"] for bench in benches.values()) / 1e9,
                     host_process_peak_wset=max((bench["process_peak_wset"] for bench in benches.values()), default=0))
    save(out / "manifest.json", dict(seal=seal, counts=dict(Counter(r["status"] for r in statuses)),
         conditions=len(statuses), host_patches=list(benches), execution=execution,
         new_sources={p.name: digest(p) for p in Path(__file__).parent.glob("*.py")
                      if p.stem in {"phase6b", "heldout_evaluation", "summarize_heldout", "plot_heldout", "test_heldout_evaluation"}},
         host_sha256={p: digest(host_dir / (p + ".json")) for p in benches}, optional_parallel_cpu="not scheduled"))
    print(Counter(r["status"] for r in statuses), "serial benchmark patches", list(benches))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    publish(args.run, args.output)


if __name__ == "__main__":
    main()
