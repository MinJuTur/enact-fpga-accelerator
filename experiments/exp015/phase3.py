"""Build verified synchronous FPGA projections and the Phase 4 service handoff."""

import argparse
import csv
import json
from pathlib import Path
import subprocess
from statistics import median

from experiments.exp014.phase7 import figure

from .model import (RATE_AXES, capacity_status, conditional_threshold, device_service,
                    require, statistics, validate_assumptions)
from .model_inputs import PATCHES, ROOT, STRUCTURES, TRAFFIC, digest, load_inputs, read_json

CPU_VARIANTS = ("cpu_legacy", "cpu_checked_sort")
DEVICE = ("ideal", "nominal", "restricted")


def write_table(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def read_assumptions(path):
    raw = read_json(path)
    require(raw["schema"] == 1 and set(raw["scenarios"]) == set(DEVICE), "Unexpected device scenario registry")
    values = {}
    for name in DEVICE:
        entries = raw["scenarios"][name]
        require(all(p["source"] in raw["source_registry"] and p["unit"]
                    and p["evidence_level"] == "conditional_unmeasured" and p["measured"] is False
                    for p in entries.values()), "Unlabelled parameter")
        values[name] = {key: entry["value"] for key, entry in entries.items()}
        validate_assumptions(values[name])
    require(tuple(raw["sensitivity"]["traffic"]) == TRAFFIC and
            set(raw["sensitivity"]["nominal_one_axis_scales"]) == set(RATE_AXES),
            "Unexpected sensitivity scope")
    return raw, values


def identity(row):
    return {k: row[k] for k in ("patch", "split", "arithmetic", "budget_kib", "format", "memory",
                                "route", "host_observation_id")}


def trials(host, fmt, boundary, variant):
    # B0 was measured in an independent paired-format experiment. Use its median
    # difference as a fixed counterfactual adjustment, not a new paired sample.
    shift = -median(host["deltas"]["format_exclusive"]) if fmt == "B0" else 0
    shared = host["common_ns"] if boundary == "controlled_files" else 0
    key = "files" if boundary == "original_files" else variant
    require(key != "files" or variant == "cpu_legacy", "Missing candidate CPU file-boundary measurement")
    label = "C3_observed_host_block" if fmt == "C3" else "C3_observed_block_plus_independent_B0_delta"
    for r in host["measured"][key]:
        yield dict(block=r["block"], host_pair_evidence=label, cpu_ns=r["cpu_ns"]+shared,
                   observed_c3_prep_ns=r["prep_ns"], common_added_ns=shared,
                   independent_format_adjustment_ns=shift,
                   host_prep_ns=r["prep_ns"]+shift+shared, host_post_ns=r["post_ns"])


def project(sample, device_ns):
    cpu, prep, post = (sample[k] for k in ("cpu_ns", "host_prep_ns", "host_post_ns"))
    require(cpu > 0 and prep >= 0 and post >= 0 and device_ns >= 0 and prep + post + device_ns > 0,
            "Invalid Host or modeled time")
    budget = cpu - prep - post
    total = prep + post + device_ns
    return dict(**sample, device_plus_transport_ns=device_ns, predicted_sync_ns=total, speedup=cpu/total,
                budget_ns=budget, margin_ns=budget-device_ns,
                faster=budget>device_ns, nonpositive_host_budget=budget<=0)


def summarize(samples):
    summary = {}
    for key in ("cpu_ns", "host_prep_ns", "host_post_ns", "predicted_sync_ns", "speedup", "budget_ns", "margin_ns"):
        stat = statistics([r[key] for r in samples])
        summary.update({f"{k}_{key}": stat[k] for k in ("median", "min", "max", "population_sd")})
    cpu, prep, post = (summary[f"median_{k}"] for k in ("cpu_ns", "host_prep_ns", "host_post_ns"))
    device = samples[0]["device_plus_transport_ns"]
    return dict(**summary, repeats=len(samples), faster_count=sum(r["faster"] for r in samples),
                nonpositive_budget_count=sum(r["nonpositive_host_budget"] for r in samples),
                component_median_budget_ns=cpu-prep-post, component_median_speedup=cpu/(prep+post+device))


def service_row(row, scenario, p, traffic, scales=None):
    result = device_service(row, p, traffic, scales)
    return dict(**identity(row), scenario=scenario, traffic=traffic,
                capacity_status=capacity_status(row, p), kernel_merge=p["kernel_merge"],
                dma_merge=p["dma_merge"], unity_issue=p["unity_issue"],
                kernel_service_bytes=result["kernel_bytes"], device_stage=result["device_stage"],
                kernel_bottleneck=result["kernel_bottleneck"], pe_effective_mops=result["pe_effective_mops"],
                multiplier_ns=result["multiplier_ns"], bypass_ns=result["bypass_ns"],
                kernel_ns=result["kernel_ns"], fill_drain_ns=result["fill_drain_ns"],
                device_ns=result["device_ns"],
                **{f"kernel_{k}_ns": v for k, v in result["services_ns"].items()},
                **{f"decode_{k}_ns": v for k, v in result["decode_detail_ns"].items()},
                **{f"work_{k}": v for k, v in result["work"].items()},
                **{f"{direction}_{k}": val for direction in ("ingress", "egress")
                   for k, val in result[direction].items()},
                packet_buffer_bytes=row["preload_bytes"], csr_buffer_bytes=row["output_csr_bytes"],
                transient_staging_peak_input_bytes=row["staged_input_peak_bytes"])


def plot(output, summaries):
    series = []
    for scenario in DEVICE:
        series.append((scenario, {r["patch"]: r["median_speedup"] for r in summaries
                                  if r["scenario"] == scenario and r["boundary"] == "prepared"
                                  and r["cpu_variant"] == "cpu_legacy" and r["budget_kib"] == 64
                                  and r["format"] == "C3"}))
    budget = {r["patch"]: r["median_budget_ns"]/1e6 for r in summaries
              if r["scenario"] == "nominal" and r["boundary"] == "prepared"
              and r["cpu_variant"] == "cpu_legacy" and r["budget_kib"] == 64 and r["format"] == "C3"}
    cost = {r["patch"]: r["device_ns"]/1e6 for r in summaries
            if r["scenario"] == "nominal" and r["boundary"] == "prepared"
            and r["cpu_variant"] == "cpu_legacy" and r["budget_kib"] == 64 and r["format"] == "C3"}
    figure(output/"prepared-c3.svg", "Prepared input / C3-B-M1 / 64 KiB",
           "Host measurements with modeled device service. CPU reference = 1x.",
           [(p, "development") for p in PATCHES],
           [("Median paired projection vs CPU (x)", series),
            ("Nominal device time vs Host budget (ms)", [("Host budget", budget), ("Device cost", cost)])])


def plot_format(output, effects):
    panels = []
    for budget in (64, 512):
        rows = [r for r in effects if r["budget_kib"] == budget
                and r["scenario"] == "nominal" and r["effect"] == "format"]
        panels.append((f"{budget} KiB / C3 minus B0 (ms)", [
            ("Host prep", {r["patch"]: r["host_prep_delta_ns"]/1e6 for r in rows}),
            ("Device", {r["patch"]: r["device_delta_ns"]/1e6 for r in rows}),
            ("Sync total", {r["patch"]: r["sync_delta_ns"]/1e6 for r in rows}),
        ]))
    figure(output/"format-effects.svg", "C3 versus B0 at the same M1 partition",
           "Positive delta costs time. Host delta from independent paired-format trials.",
           [(p, "development") for p in PATCHES], panels)


def run(host_dir, old_dir, config, output):
    raw, configs = read_assumptions(config)
    workload, hosts, evidence = load_inputs(host_dir, old_dir)
    output.mkdir(parents=True, exist_ok=False)
    model_rows, services, projections, summaries, thresholds, sensitivities = [], [], [], [], [], []
    for row in workload:
        host = hosts[row["patch"]]
        key = identity(row)
        model_rows.append(dict(**row, measured_cpu_a_phase2b_ns=host["summary"]["cpu_a_phase2b_ns"],
                               common_one_cost_ns=host["common_ns"],
                               observed_b0_encoder_median_ns=host["summary"]["b0_encoder_ns"],
                               observed_c3_encoder_median_ns=host["summary"]["c3_encoder_ns"],
                               independent_b0_prep_adjustment_ns=-median(host["deltas"]["format_exclusive"])))
        for name, p in configs.items():
            s = service_row(row, name, p, "logical")
            require(s["capacity_status"] == "logical_fits_additional_resources_unverified",
                    f"Capacity violation, timing unsupported: {key}, {name}, {s['capacity_status']}")
            services.append(s)
            boundaries = [(b, v) for b in ("prepared", "controlled_files") for v in CPU_VARIANTS]
            boundaries.append(("original_files", "cpu_legacy"))
            for boundary, variant in boundaries:
                tags = dict(**key, scenario=name, boundary=boundary, cpu_variant=variant)
                samples = [project(t, s["device_ns"]) for t in trials(host, row["format"], boundary, variant)]
                summary = summarize(samples)
                projections.extend(dict(**tags, **sample) for sample in samples)
                summaries.append(dict(**tags, device_ns=s["device_ns"], kernel_ns=s["kernel_ns"],
                                      host_pair_evidence=samples[0]["host_pair_evidence"], **summary))
                # Controlled files adds an identical cost on both sides and has the prepared threshold.
                if boundary != "controlled_files":
                    for axis in RATE_AXES:
                        threshold = conditional_threshold(row, p, summary["median_budget_ns"], axis)
                        scale = threshold["scale"]
                        thresholds.append(dict(**tags, axis=axis, target_budget_ns=summary["median_budget_ns"],
                                               **threshold,
                                               h2d_gbs_at_tie=p["h2d_gbs"]*scale if scale and axis=="link" else None,
                                               d2h_gbs_at_tie=p["d2h_gbs"]*scale if scale and axis=="link" else None,
                                               dram_gbs_at_tie=p["dram_gbs"]*scale if scale and axis=="dram" else None,
                                               effective_multiplier_mops_at_tie=s["pe_effective_mops"]*scale
                                               if scale and axis=="issue" else None,
                                               scope="one_axis_fixed_other_rates_tie_not_feasibility"))
        p = configs["nominal"]
        variants = [(traffic, "none", 1) for traffic in TRAFFIC[1:]]
        variants += [("logical", axis, scale) for axis, scales in
                     raw["sensitivity"]["nominal_one_axis_scales"].items() for scale in scales]
        for traffic, axis, scale in variants:
            s = service_row(row, "nominal", p, traffic, {axis: scale})
            samples = [project(t, s["device_ns"]) for t in trials(host, row["format"], "prepared", "cpu_legacy")]
            sensitivities.append(dict(**key, traffic=traffic, axis=axis, scale=scale,
                                      kernel_bytes=s["kernel_service_bytes"], link_h2d_bytes=s["ingress_link_bytes"],
                                      device_ns=s["device_ns"], kernel_ns=s["kernel_ns"],
                                      kernel_bottleneck=s["kernel_bottleneck"], **summarize(samples)))

    by_key = {(r["patch"], r["budget_kib"], r["format"], r["memory"], r["scenario"]): r for r in services}
    effects = []
    for patch in PATCHES:
        for budget in (64, 512):
            for name in DEVICE:
                b0, b1, c3 = (by_key[patch, budget, fmt, mem, name] for fmt, mem in STRUCTURES)
                for label, src, dest in (("partition", b0, b1), ("format", b1, c3), ("combined", b0, c3)):
                    prep_delta = median(hosts[patch]["deltas"]["format_exclusive"]) if label != "partition" else 0
                    encoder_delta = median(hosts[patch]["deltas"]["encoder_only"]) if label != "partition" else 0
                    device_delta = dest["device_ns"] - src["device_ns"]
                    effects.append(dict(patch=patch, budget_kib=budget, scenario=name, effect=label,
                                        before=f"{src['format']}/B/{src['memory']}",
                                        after=f"{dest['format']}/B/{dest['memory']}", host_prep_delta_ns=prep_delta,
                                        encoder_delta_ns_included_in_prep=encoder_delta,
                                        h2d_delta_bytes=dest["ingress_link_bytes"]-src["ingress_link_bytes"],
                                        kernel_dram_delta_bytes=dest["kernel_service_bytes"]-src["kernel_service_bytes"],
                                        decoder_service_delta_ns=dest["kernel_decode_ns"]-src["kernel_decode_ns"],
                                        ingress_delta_ns=dest["ingress_total_ns"]-src["ingress_total_ns"],
                                        kernel_delta_ns=dest["kernel_ns"]-src["kernel_ns"],
                                        egress_delta_ns=dest["egress_total_ns"]-src["egress_total_ns"],
                                        device_delta_ns=device_delta, sync_delta_ns=prep_delta+device_delta,
                                        h2d_only_paired_max_gbs=hosts[patch]["summary"]["h2d_only_paired_max_gbs"]
                                        if label != "partition" else None))
        for fmt, mem in STRUCTURES:
            for name in DEVICE:
                src, dest = (by_key[patch, b, fmt, mem, name] for b in (64, 512))
                effects.append(dict(patch=patch, budget_kib="64->512", scenario=name, effect="budget",
                                    before=f"{fmt}/B/{mem} 64", after=f"{fmt}/B/{mem} 512",
                                    host_prep_delta_ns=0, encoder_delta_ns_included_in_prep=0, h2d_delta_bytes=0,
                                    kernel_dram_delta_bytes=dest["kernel_service_bytes"]-src["kernel_service_bytes"],
                                    decoder_service_delta_ns=dest["kernel_decode_ns"]-src["kernel_decode_ns"],
                                    ingress_delta_ns=dest["ingress_total_ns"]-src["ingress_total_ns"],
                                    kernel_delta_ns=dest["kernel_ns"]-src["kernel_ns"],
                                    egress_delta_ns=dest["egress_total_ns"]-src["egress_total_ns"],
                                    device_delta_ns=dest["device_ns"]-src["device_ns"],
                                    sync_delta_ns=dest["device_ns"]-src["device_ns"],
                                    h2d_only_paired_max_gbs=None))

    outputs = {
        "verified-join.csv": model_rows, "device-services.csv": services, "system-summary.csv": summaries,
        "host-projections.csv": projections, "conditional-thresholds.csv": thresholds,
        "traffic-and-rate-sensitivity.csv": sensitivities, "design-effects.csv": effects,
    }
    for path, rows in outputs.items():
        write_table(output / path, rows)
    plot(output, summaries)
    plot_format(output, effects)
    write_json(output/"assumptions.json", raw)
    git = ["git", "-c", f"safe.directory={ROOT.as_posix()}", "--no-optional-locks"]
    write_json(output/"audit.json", dict(**evidence, configuration_sha256=digest(config),
               git_head=subprocess.check_output([*git, "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
               git_status=subprocess.check_output([*git, "status", "--short", "--branch"], cwd=ROOT, text=True),
               code_sha256={f: digest(Path(__file__).parent/f) for f in ("phase3.py", "model.py", "model_inputs.py")},
               host_budget_reproduced_ns={patch: {
                   v: median(t["cpu_ns"]-t["prep_ns"]-t["post_ns"] for t in h["measured"][v])
                   for v in CPU_VARIANTS} for patch, h in hosts.items()},
               source_host_paths=dict(phase2c=host_dir.relative_to(ROOT).as_posix()
                                     if host_dir.is_relative_to(ROOT) else "external_host_root",
                                     phase2b=old_dir.relative_to(ROOT).as_posix()
                                     if old_dir.is_relative_to(ROOT) else "external_history_root")))
    write_json(output/"phase4-handoff.json", dict(
        schema=1, units="ns, bytes, decimal GB/s", synchronous_reference="host-projections.csv",
        services="device-services.csv", device_input="verified-join.csv", assumptions="assumptions.json",
        source_provenance="audit.json",
        artifact_sha256={name: digest(output/name) for name in
                         (*outputs, "audit.json", "assumptions.json", "prepared-c3.svg", "format-effects.svg")},
        host_repeats="Phase 2C hashed raw artifacts in audit.json; projection rows preserve block and Host costs",
        boundaries=["Host input prep -> H2D and device ingress -> kernel and CSR write -> D2H and readback -> Host post"],
        no_overlap_reference="Sum of measured Host prep/post and three successive device stages; internal service policy from assumptions",
        host_buffer="Packed input ready after prep, held during ingress; CSR receive buffer from egress through Host post",
        dram_input_buffer="Preload starts after prep; packet stays live through kernel",
        dram_output_buffer="Output produced during kernel, stays live through readback; full input/output co-residency bound is their sum",
        unidentified_concurrency=["DMA and kernel DRAM arbitration", "DMA engine topology and duplex",
                                  "independent PE banks", "decoder FIFO/BRAM mapping", "Host pinned memory and contention"],
        independent_host_workloads=len(PATCHES), pacing_or_double_buffer_measured=False,
        measured_device_times=False, phase4_ready=True))
    print(f"PASS {len(workload)} development conditions, {len(services)} service rows, "
          f"{len(projections)} projected Host blocks; results at {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("host", "history", "config", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    run(args.host.resolve(), args.history.resolve(), args.config.resolve(), args.output)


if __name__ == "__main__":
    main()
