"""Replay authenticated Phase 3 services on four development patches."""

import argparse
from html import escape
from math import isclose
from pathlib import Path
from statistics import median

from experiments.exp014.phase7 import figure

from .async_model import Infeasible, Job, Policy, STAGES, simulate
from .model import require, statistics
from .model_inputs import EXP14, PATCHES, ROOT, STRUCTURES, digest, indexed, read_csv, read_json, typed
from .phase3 import write_json, write_table


SERVICE_KEY = ("patch", "budget_kib", "format", "memory", "scenario")
HOST_KEY = (*SERVICE_KEY, "boundary", "cpu_variant", "block")


def verify(phase3, host):
    handoff = read_json(phase3/"phase4-handoff.json")
    require(handoff["schema"] == 1 and handoff["phase4_ready"]
            and handoff["independent_host_workloads"] == 4
            and not handoff["measured_device_times"], "Unexpected Phase 3 handoff")
    for name, expected in handoff["artifact_sha256"].items():
        require(digest(phase3/name) == expected, f"Phase 3 file changed: {name}")
    audit = read_json(phase3/handoff["source_provenance"])
    for name, expected in audit["code_sha256"].items():
        require(digest(Path(__file__).parent/name) == expected, f"Phase 3 model code changed: {name}")
    require(digest(EXP14/"final/system-inputs.csv") == audit["system_inputs_sha256"]
            and digest(EXP14/"final/handoff.json") == audit["exp014_handoff_sha256"]
            and digest(host/"host-handoff.json") == audit["phase2c_handoff_sha256"], "Upstream handoff drift")
    for name, expected in audit["host_artifacts"].items():
        require(digest(host/name) == expected, f"Phase 2C artifact changed: {name}")
    projected = [typed(r) for r in read_csv(phase3/handoff["synchronous_reference"])]
    require(len(projected) == 1944, "Phase 3 projection coverage changed")
    for r in projected:
        cpu, prep, post, device, total, budget, margin, ratio = (float(r[k]) for k in (
            "cpu_ns", "host_prep_ns", "host_post_ns", "device_plus_transport_ns", "predicted_sync_ns",
            "budget_ns", "margin_ns", "speedup"))
        require(isclose(total, prep+post+device) and isclose(budget, cpu-prep-post)
                and isclose(margin, cpu-total) and isclose(ratio, cpu/total)
                and (r["faster"] == "True") == (margin>0), "Phase 3 projection arithmetic drift")
    service = indexed([typed(r) for r in read_csv(phase3/handoff["services"])], *SERVICE_KEY)
    joined = indexed([typed(r) for r in read_csv(phase3/handoff["device_input"])],
                     "patch", "budget_kib", "format", "memory")
    require(len(service) == 72 and len(joined) == 24, "Wrong device-condition coverage")
    return indexed(projected, *HOST_KEY), service, joined, handoff


def job_from(source, service, joined, boundary):
    ingress, egress = (float(service[f"{key}_total_ns"]) for key in ("ingress","egress"))
    hstage, dstage = (float(service[f"{key}_staging_ns"]) for key in ("ingress","egress"))
    job = Job(source["patch"], (
        0 if boundary == "preencoded_host" else float(source["host_prep_ns"]),
        hstage, ingress-hstage, float(service["kernel_ns"]),
        dstage, egress-dstage, float(source["host_post_ns"]),
    ), service["packet_buffer_bytes"], service["csr_buffer_bytes"], joined["conservative_peak_bytes"],
        joined["total_sram_bytes"], joined["active_contributions"], joined["output_nnz"],
        float(service["ingress_link_ns"]), float(service["egress_link_ns"]),
        float(service["ingress_dram_ns"]), float(service["kernel_dram_ns"]), float(service["egress_dram_ns"]))
    if boundary != "preencoded_host":
        require(isclose(sum(job.durations), float(source["predicted_sync_ns"])), "Phase 3 stage split drift")
    return job


def budget_for(jobs, slots):
    return slots*(max(j.input_bytes for j in jobs)+max(j.output_bytes for j in jobs))


def results_row(keys, result, sync, cpu_projection, checked_projection, measured, jobs, policy):
    total = result["makespan_ns"]
    interval = result["completion_intervals_ns"]
    host = result["locks_ns"]["host_worker"]
    require(total+1e-5 >= host, "Single worker Host lower bound violated")
    return dict(**keys, status="ok", reason="", makespan_ns=total, sync_makespan_ns=sync,
                sync_to_async=sync/total, first_ns=result["first_ns"], lower_bound_ns=result["lower_bound_ns"],
                patches_per_s=4e9/total, active_per_s=result["active"]*1e9/total, output_nnz_per_s=result["nnz"]*1e9/total,
                completion_interval_1_ns=interval[0], completion_interval_2_ns=interval[1],
                completion_interval_3_ns=interval[2], steady_resource_ceiling_patches_per_s=4e9/max(result["locks_ns"].values()),
                cpu_serial_block_projection_ns=cpu_projection,
                checked_cpu_serial_block_projection_ns=checked_projection,
                cpu_projection_to_async=cpu_projection/total if cpu_projection is not None else None,
                checked_projection_to_async=checked_projection/total if checked_projection is not None else None,
                cpu1_observed_median_over_async=measured.get(1)/total if 1 in measured else None,
                cpu2_observed_median_over_async=measured.get(2)/total if 2 in measured else None,
                cpu4_observed_median_over_async=measured.get(4)/total if 4 in measured else None,
                host_busy_ns=host, host_util=host/total, kernel_util=result["locks_ns"]["kernel"]/total,
                h2d_payload_util=result["intrinsic_ns"]["h2d_payload"]/total,
                d2h_payload_util=result["intrinsic_ns"]["d2h_payload"]/total,
                dram_service_demand_over_span=sum(v for k,v in result["intrinsic_ns"].items() if k.startswith("dram_"))/total,
                resource_wait_sum_ns=sum(e["resource_wait_ns"] for e in result["events"]),
                buffer_full_wait_sum_ns=sum(e["buffer_wait_ns"] for e in result["events"]),
                dependency_ready_sum_ns=sum(e["dependency_wait_ns"] for e in result["events"]),
                kernel_input_starved_ns=result["kernel_input_starved_ns"],
                peak_host_bytes=result["peak"]["host"], peak_dram_bytes=result["peak"]["dram"],
                peak_sram_active_bytes=result["peak"]["sram"], reserved_sram_partition_bytes=policy.sram_bytes,
                host_byte_limit=policy.host_bytes, dram_byte_limit=policy.dram_bytes,
                preencoded_archive_bytes=sum(j.input_bytes for j in jobs) if keys["boundary"]=="preencoded_host" else 0)


def summarize(metrics):
    group_keys = ("boundary", "order", "scenario", "budget_kib", "format", "memory", "policy")
    fields = {key for row in metrics for key, value in row.items()
              if type(value) in (int, float)} - {"block", "budget_kib"}
    groups = {}
    for row in metrics:
        groups.setdefault(tuple(row[k] for k in group_keys), []).append(row)
    output = []
    for key, items in groups.items():
        rows = [r for r in items if r["status"] == "ok"]
        stats = {}
        for field in sorted(fields):
            values = [r[field] for r in rows if r.get(field) is not None]
            s = statistics(values) if values else dict.fromkeys(("median","min","max"))
            stats.update({f"{k}_{field}":s[k] for k in ("median","min","max")})
        output.append(dict(**dict(zip(group_keys,key)), successful=len(rows), rejected=len(items)-len(rows), **stats))
    return output


def compare_modes(summary):
    key_names = ("boundary", "order", "scenario", "budget_kib", "format", "memory", "policy")
    by_key = indexed(summary, *key_names)
    changes = []
    for key, r in by_key.items():
        boundary, order, scenario, budget, fmt, mem, mode = key
        if order != "fixed" or boundary == "preencoded_host":
            continue
        alternatives = []
        if mode == "shared_2":
            alternatives.append(("add_buffer", (budget, fmt, mem, "shared_1")))
        if mode in ("shared_1", "shared_2", "same_bytes_2"):
            if (fmt, mem) == ("B0","M1"):
                alternatives.append(("partition", (budget, "B0", "M0", mode)))
            if fmt == "C3":
                alternatives.append(("format", (budget, "B0", "M1", mode)))
            if budget == 512:
                alternatives.append(("sram_budget", (64, fmt, mem, mode)))
        for reason, other in alternatives:
            base = by_key[boundary,order,scenario,*other]
            a, b = base["median_makespan_ns"], r["median_makespan_ns"]
            changes.append(dict(**dict(zip(key_names,key)), comparison=reason, baseline="/".join(map(str,other)),
                                baseline_ns=a, candidate_ns=b, delta_ns=b-a if a is not None and b is not None else None,
                                baseline_peak_dram_bytes=base["median_peak_dram_bytes"],
                                candidate_peak_dram_bytes=r["median_peak_dram_bytes"],
                                baseline_rejected=base["rejected"], candidate_rejected=r["rejected"]))
    return changes


def interface_demands(services, joined):
    rows = []
    for key, row in services.items():
        t = joined[key[:4]]
        active = t["active_contributions"]
        issue = float(row["kernel_issue_ns"])
        rows.append(dict(**dict(zip(SERVICE_KEY, key)), edges=t["edges"], raw=t["raw_contributions"],
                         active=active, inactive=t["inactive_contributions"],
                         unity=t["active_unity_contributions"], nonunity=t["active_nonunity_contributions"],
                         internal_word_bits=64, active_stream_bytes=8*active,
                         avg_internal_issue_gbs=8*active/issue if issue else 0,
                         external_h2d_bytes=t["h2d_bytes"], logical_kernel_dram_bytes=t["kernel_bytes"],
                         last_contract="B3 edge last triggers cell drain; key-last adapter unpriced"))
    return rows


def gantt(path, events, span):
    colors = dict(zip(STAGES, ("#246a73","#aaa","#4292c6","#c57539","#aaa","#756bb1","#49834f")))
    pnames = [p for p in PATCHES if any(e["patch"]==p for e in events)]
    width,height = 900, 120+42*len(pnames)
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
             '<rect width="100%" height="100%" fill="white"/><g font-family="Arial" fill="#182532" font-size="12">',
             '<text x="16" y="25" font-size="18">Nominal C3 / shared DRAM / double buffers</text>',
             '<text x="16" y="46">Conditional prepared-input sequence, block 1</text>']
    for i,patch in enumerate(pnames):
        y=70+i*42
        lines.append(f'<text x="16" y="{y+15}">{escape(patch)}</text>')
        for e in events:
            if e["patch"]!=patch or e["end_ns"]==e["start_ns"]:
                continue
            start=122+740*e["start_ns"]/span
            length=740*(e["end_ns"]-e["start_ns"])/span
            label=escape(e["stage"])
            lines.append(f'<rect x="{start:.3f}" y="{y}" width="{length:.3f}" height="24" fill="{colors[e["stage"]]}">'
                         f'<title>{label} {e["start_ns"]/1e6:.3f}–{e["end_ns"]/1e6:.3f} ms</title></rect>')
            if length>53:
                lines.append(f'<text x="{start+4:.3f}" y="{y+16}" fill="white">{label}</text>')
    for tick in range(5):
        x = 122+185*tick
        y = height-38
        lines.append(f'<path d="M{x} {y-8} V{y-3}" stroke="#75818a"/>'
                     f'<text x="{x}" y="{y+10}" text-anchor="middle">{span*tick/4e6:.1f}</text>')
    for i, stage in enumerate(("prep", "ingress", "kernel", "egress", "post")):
        x = 122+105*i
        lines.append(f'<rect x="{x}" y="{height-12}" width="9" height="9" fill="{colors[stage]}"/>'
                     f'<text x="{x+14}" y="{height-3}">{stage}</text>')
    lines.append('</g></svg>')
    path.write_text("\n".join(lines)+"\n", encoding="utf-8")


def run(args):
    forecasts, services, joined, ph3 = verify(args.phase3, args.host)
    config = read_json(args.config)
    require(config["schema"] == 1 and tuple(config["patch_order"]) == PATCHES, "Unsupported Phase 4 policy")
    cpu_file = args.cpu / "manifest.json" if args.cpu else None
    measured = {}
    if cpu_file is not None:
        cpu = read_json(cpu_file)
        require(cpu["phase2c_handoff_sha256"] == digest(args.host/"host-handoff.json"),
                "CPU and modeled Host evidence differ")
        measured = {int(w): stats["makespan_ns"]["median"] for w,stats in cpu["summary"].items()}
    args.output.mkdir(parents=True, exist_ok=False)
    metrics, event_rows, resource_rows, buffer_rows, patch_rows = [], [], [], [], []
    rejected = []
    sample_events = None

    def get_jobs(boundary, order, budget, fmt, memory, scenario, block):
        return [job_from(forecasts[patch,budget,fmt,memory,scenario,
                                  "prepared" if boundary=="preencoded_host" else boundary,"cpu_legacy",block],
                         services[patch,budget,fmt,memory,scenario], joined[patch,budget,fmt,memory], boundary)
                for patch in order]

    def execute(boundary, order_name, order, budget, fmt, memory, scenario, block, names):
        jobs = get_jobs(boundary, order, budget, fmt, memory, scenario, block)
        sync_policy = Policy("sync", 1, budget_for(jobs,1), budget_for(jobs,1), budget*1024, False, True)
        sync = simulate(jobs, sync_policy)
        require(isclose(sync["makespan_ns"], sum(sum(j.durations) for j in jobs)), "No-overlap sequence drift")
        if boundary == "preencoded_host":
            cpu_projection = checked = None
        else:
            cpu_projection = sum(float(forecasts[p,budget,fmt,memory,scenario,boundary,"cpu_legacy",block]["cpu_ns"])
                                 for p in order)
            checked = (sum(float(forecasts[p,budget,fmt,memory,scenario,boundary,"cpu_checked_sort",block]["cpu_ns"])
                           for p in order) if boundary=="prepared" else None)
        for name in names:
            same_bytes = name == "same_bytes_2"
            spec = by_name["shared_2" if same_bytes else name]
            cap_jobs = get_jobs(boundary, order, budget, "C3", "M1", scenario, block) if same_bytes else jobs
            limit = budget_for(cap_jobs, spec["slots"])
            policy = Policy(spec["mode"], spec["slots"], limit, limit, budget*1024,
                            spec["duplex"], spec["shared_dram"])
            keys = dict(boundary=boundary, order=order_name, scenario=scenario, budget_kib=budget,
                        format=fmt, memory=memory, policy=name, block=block)
            try:
                result = sync if name == "sync" else simulate(jobs, policy)
            except Infeasible as exc:
                rejected.append(dict(**keys, reason=str(exc)))
                continue
            metrics.append(results_row(keys, result, sync["makespan_ns"], cpu_projection, checked,
                                       measured if boundary=="original_files" else {}, jobs, policy))
            event_rows.extend(dict(**keys, **e) for e in result["events"])
            buffer_rows.extend(dict(**keys, **e) for e in result["buffer_trace"])
            for kind, values in (("reserved_resource", result["locks_ns"]), ("intrinsic_service", result["intrinsic_ns"])):
                resource_rows.extend(dict(**keys, kind=kind, resource=k, service_ns=v,
                    utilization_or_demand_ratio=v/result["makespan_ns"]) for k,v in values.items())
            post_order = sorted((e for e in result["events"] if e["stage"]=="post"), key=lambda e:e["end_ns"])
            completion_prior = 0
            for e in post_order:
                prep = next(x for x in result["events"] if x["patch"]==e["patch"] and x["stage"]=="prep")
                patch_rows.append(dict(**keys, patch=e["patch"], prep_start_ns=prep["start_ns"],
                    arrival_to_csr_ns=e["end_ns"], prep_start_to_csr_ns=e["end_ns"]-prep["start_ns"],
                    completion_interval_ns=e["end_ns"]-completion_prior))
                completion_prior = e["end_ns"]
            if (boundary, order_name, scenario, budget, fmt, memory, name, block) == (
                    "prepared", "fixed", "nominal", 64, "C3", "M1", "shared_2", 1):
                nonlocal sample_events
                sample_events = result

    by_name = {row["name"]:row for row in config["core_policies"]}
    for boundary, repeats in config["boundaries"].items():
        for budget in (64,512):
            for fmt,memory in STRUCTURES:
                for scenario in config["scenarios"]:
                    for block in range(1,repeats+1):
                        execute(boundary,"fixed",PATCHES,budget,fmt,memory,scenario,block,
                                (*by_name,"same_bytes_2"))
        for block in range(1,repeats+1):
            execute(boundary,"reverse",PATCHES[::-1],64,"C3","M1","nominal",block,("shared_2",))
    for block in range(1,7):
        execute("preencoded_host","fixed",PATCHES,64,"C3","M1","nominal",block,("sync","shared_2"))

    summary = summarize(metrics)
    tables = {"sequence-repeats.csv":metrics, "sequence-summary.csv":summary, "event-trace.csv":event_rows,
              "buffer-lifetimes.csv":buffer_rows, "resource-utilization.csv":resource_rows,
              "patch-latency.csv":patch_rows, "design-comparisons.csv":compare_modes(summary),
              "pe-interface-demands.csv":interface_demands(services, joined)}
    for name, rows in tables.items():
        write_table(args.output/name, rows)
    write_json(args.output/"infeasible.json", rejected)
    gantt(args.output/"prepared-gantt.svg", sample_events["events"], sample_events["makespan_ns"])
    categories = [("original_files","development"),("prepared","development")]
    chart = [("Sync model","sync"),("Shared 2 model","shared_2"),("Independent 2 model","independent_2")]
    matched = [r for r in summary if (r["order"],r["scenario"],r["budget_kib"],r["format"],r["memory"]) ==
               ("fixed","nominal",64,"C3","M1")]
    figure(args.output/"sequence-throughput.svg","Four-patch FPGA throughput (modeled)",
           "Nominal C3 / 64 KiB. Each panel uses the observed Host boundary indicated.",
           categories, [("Patches/s", [(label,{k:next(r["median_patches_per_s"] for r in matched
                  if r["boundary"]==k and r["policy"]==policy) for k,_ in categories}) for label,policy in chart])])
    if measured:
        orig = {r["policy"]:r["median_patches_per_s"] for r in matched if r["boundary"]=="original_files"}
        comparison = {f"CPU {w}":4e9/t for w,t in sorted(measured.items())} | {
            "FPGA sync": orig["sync"], "FPGA shared": orig["shared_2"],
            "FPGA ideal overlap": orig["independent_2"]}
        figure(args.output/"cpu-throughput.svg","Original-file batch throughput",
               "CPU warm-pool measurements; nominal FPGA projections.",
               [(label,"development") for label in comparison],
               [("Patches/s", [("Batch median",comparison)])])
    write_json(args.output/"phase5-handoff.json", dict(
        schema=1, phase=4, timestamps_unit="ns", scope="four development patches only",
        phase3_handoff_sha256=digest(args.phase3/"phase4-handoff.json"), phase3_verified_hashes=ph3["artifact_sha256"],
        phase2c_handoff_sha256=digest(args.host/"host-handoff.json"),
        cpu_manifest_sha256=digest(cpu_file) if cpu_file else None, cpu_original_file_medians_ns=measured,
        pe_design_evidence=dict(workspace_sha256=digest(Path(__file__).with_name("phase4-model.md")),
                                status="Team F18 functional design; no synthesized or measured rates"),
        cpu_batch_artifact_sha256={f.name:digest(f) for f in sorted(args.cpu.iterdir())
                                   if f.is_file()} if cpu_file else {},
        projected_sequences=len(metrics), rejected_sequences=len(rejected),
        policy_sha256=digest(args.config), policy=config,
        code_sha256={n:digest(Path(__file__).parent/n) for n in ("phase4.py","async_model.py","cpu_batch_benchmark.py")},
        reference="sync is Phase 3 exact single-patch serial composition; time units in ns",
        b0_cost="Phase 3 conditional format-adjusted Host projections",
        preencoded="Reuse already prepared input packets. Archive storage is outside working buffers; amortize encoding over reuse count.",
        physical_mapping="Existing single-beat logical footprint only; pinned memory, extra FIFOs, arbitration and PE integration unverified",
        phase5_freeze_rule="Fixed sequence, shared resources, 1/2 slots; hold same Host/CPU boundary and report B0/C3 side by side",
        artifact_sha256={f.name:digest(f) for f in sorted(args.output.iterdir()) if f.is_file()}))
    print(f"PASS Phase 4: {len(metrics)} projected sequences, {len(rejected)} infeasible", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("phase3","host","config","output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--cpu", type=Path)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
