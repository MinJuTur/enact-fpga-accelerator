"""Apply the verified Phase 3 and Phase 4 models to frozen Phase 5 observations."""

from ast import literal_eval
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import median

from experiments.exp014.phase7 import figure

from .async_model import Infeasible, Policy, simulate
from .model import conditional_threshold, kernel_bytes, require, validate_ledger
from .model_inputs import EXP14, STRUCTURES, TRAFFIC, digest, indexed, read_csv, read_json, typed
from .phase2c import CPU
from .phase3 import project, read_assumptions, service_row, write_json, write_table
from .phase4 import budget_for, job_from
from .phase5 import CONFIG, HELD, PH4, frozen_config
from .phase5_host import evidence, load_samples


def inputs(root, frozen, patches=HELD):
    capacity = indexed([typed(r) for r in read_csv(EXP14/"phase6/supplement/capacity.csv")],
                       "patch", "budget_kib", "memory")
    published = indexed([typed(r) for r in read_csv(EXP14/"phase6/supplement/per-condition.csv")],
                        "patch", "budget_kib", "format", "scope")
    workloads, host, workloads_summary = {}, {}, []
    for patch in patches:
        folder = root/"host"/patch
        proof, manifest = (read_json(folder/f"{name}.json") for name in ("validation", "manifest"))
        require(manifest["frozen_sha256"] == digest(frozen) and proof["direct_f18_oracle"]
                and proof["patch"] == patch and proof["shape"][1] == 18085, "Host observation missing frozen proof")
        groups, common = load_samples(folder)
        host[patch] = groups, common
        _, packets, rows = evidence(patch)
        c3 = proof["csr"]["C3"]
        workloads_summary.append(dict(patch=patch, bins=proof["bins"], cells=proof["shape"][0],
            features=18085, edges=proof["edges"], cpu_nnz=proof["cpu_nnz"], f18_nnz=c3["output_nnz"],
            active=proof["packets"]["C3"]["active"], overflow=c3["output_overflow_count"],
            fp64_only=proof["fp64_only_support"], f18_only=proof["f18_only_support"],
            max_abs=proof["fp64_difference"]["max_abs_error"],
            b0_bytes=proof["packets"]["B0"]["bytes"], c3_bytes=proof["packets"]["C3"]["bytes"]))
        for r in rows:
            validate_ledger(r)
            b, f, m = r["budget_kib"], r["format"], r["memory"]
            c = capacity[patch,b,m]
            require(all(r[k] == c[v] for k, v in (
                ("total_sram_bytes", "total"), ("reserve_bytes", "reserve"), ("cache_bytes", "cache"),
                ("accumulator_bytes", "accumulator"), ("peak_accumulator", "model_peak_accumulator"),
                ("peak_total_baseline_bytes", "model_peak_total"), ("peak_io_bytes", "model_peak_io"),
                ("cache_hits", "cache_hit"), ("cache_misses", "cache_miss"), ("cache_evictions", "cache_evict"),
                ("spill_events", "spill_write"), ("reload_events", "spill_read"))), "Capacity ledger differs")
            require(c["conservative_peak"] == r["peak_total_baseline_bytes"]+84 <= b*1024
                    and r["peak_io_bytes"]+84 <= 128 and r["peak_accumulator"] <= r["accumulator_bytes"]
                    and r["reserve_bytes"]+r["cache_bytes"]+r["accumulator_bytes"] == b*1024,
                    "Single-beat SRAM contract differs")
            p = packets[f,]
            ends = tuple(map(int, p["section_offsets"].split(":")))
            require(p["edges"] == 12*proof["edges"] == ends[-1]-ends[-2]
                    and r["schedule_control"] == p["header"] + p["edges"]
                    and r["h2d_bytes"] == r["preload_bytes"] == p["packet_bytes"]
                    and r["readback_bytes"] == r["d2h_bytes"] == proof["output_fixture_bytes"],
                    "Wire/service boundary drift")
            r.update(edges=proof["edges"], cells=proof["shape"][0], bins=proof["bins"], features=18085,
                     row_retire=proof["shape"][0], host_observation_id=f"phase5/{patch}",
                     conservative_peak_bytes=c["conservative_peak"], schedule_start=ends[-2],
                     schedule_end=ends[-1])
            if (f, m) != ("B0", "M1"):
                for traffic in TRAFFIC:
                    scope = {"logical":"kernel", "map":"kernel_map"}.get(
                        traffic, f"kernel_align_{traffic[:-2]}{traffic[-2:]}")
                    require(kernel_bytes(r, traffic) == published[patch,b,f,scope]["bytes"],
                            f"Traffic supplement differs: {patch}/{b}/{f}/{traffic}")
            workloads[patch,b,f,m] = r
    require(len(workloads) == len(patches)*2*len(STRUCTURES), "Held-out device matrix incomplete")
    return workloads, host, workloads_summary


def sample(host, patch, boundary, fmt, block, cpu=CPU[0]):
    rows, common = host[patch]
    kind = "original_files" if boundary == "original_files" else "prepared"
    add = common if boundary == "controlled_files" else 0
    require(kind != "original_files" or cpu == CPU[0], "CPU candidate has no full-files measurement")
    return dict(patch=patch, block=block, cpu_ns=rows[kind,block,cpu]["wall_ns"]+add,
                host_prep_ns=rows[kind,block,fmt]["wall_ns"]+add,
                host_post_ns=rows[kind,block,"post"]["wall_ns"], common_added_ns=add,
                host_pair_evidence="same-patch measured block; controlled common addition where applicable")


def scenarios(config, nominal):
    for axis, values in config["sensitivity"].items():
        for value in values:
            p, scales, internal = nominal.copy(), {}, None
            if axis in ("link", "dram", "issue", "link_dram"):
                for key in (("link", "dram") if axis == "link_dram" else (axis,)):
                    scales[key] = float("inf") if value == "infinite" else value
            elif axis in ("decoder", "accumulate", "emit"):
                for key in p:
                    if (axis == "decoder" and key.startswith("decode_") or
                        axis == "accumulate" and key in ("accumulate_mops", "retire_mops", "spill_mops") or
                        axis == "emit" and key == "emit_mops"):
                        p[key] *= value
            elif axis == "internal_gbs":
                internal = value
            else:
                p[{"lanes":"pe_lanes", "startup_ns":"dma_startup_ns", "staging_ns":"host_staging_ns"}[axis]] = value
            yield f"{axis}={value}", p, scales, internal


def service(r, name, p, scales=None, internal=None):
    result = service_row(r, name, p, "logical", scales)
    result["internal_stream_ns"] = 0 if internal is None else 8*r["active_contributions"]/internal
    if result["internal_stream_ns"] > result["kernel_ns"]-result["fill_drain_ns"]:
        delta = result["internal_stream_ns"] - (result["kernel_ns"]-result["fill_drain_ns"])
        result["kernel_ns"] += delta
        result["device_ns"] += delta
        result["kernel_bottleneck"] = "internal_stream"
        result["device_stage"] = max(("ingress", "kernel", "egress"),
                                    key=lambda k: result["kernel_ns" if k=="kernel" else f"{k}_total_ns"])
    return result


def run_sequence(jobs, budget, name, capacity_jobs=None):
    slots = 1 if name in ("sync", "shared_1") else 2
    cap = budget_for(capacity_jobs or jobs, slots)
    if name == "tight_bytes":
        cap = max(j.input_bytes+j.output_bytes for j in capacity_jobs)
    mode = {"sync":"sync", "independent_2":"independent"}.get(name, "shared")
    return simulate(jobs, Policy(mode, slots, cap, cap, budget*1024,
                                 mode=="independent", mode!="independent")), cap


def summary(rows, keys, values):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    out = []
    for key, group in groups.items():
        stats = {}
        good = [r for r in group if r["status"]=="ok"]
        for k in values:
            x = [r[k] for r in good if r.get(k) is not None]
            stats.update({f"median_{k}":median(x) if x else None, f"min_{k}":min(x) if x else None,
                          f"max_{k}":max(x) if x else None})
        out.append(dict(**dict(zip(keys,key)), successful=len(good), rejected=len(group)-len(good), **stats))
    return out


def host_tables(root, host, workload_summary, format_rows):
    summary_rows, repeats, details = [], [], []
    for work in workload_summary:
        patch = work["patch"]
        rows, common = host[patch]
        med = lambda mode, path: median(r["wall_ns"] for r in rows.values()
                                        if r["mode"]==mode and r["path"]==path)
        record = dict(**work, split="held_out", host_observation_id=f"phase5/{patch}",
                      cpu_variant=CPU[0], fpga_variant="fpga_vector", cpu_a_phase2b_ns=None,
                      cpu_full_ns=med("original_files",CPU[0]), cpu_common_ns=common,
                      fpga_full_prep_ns=med("original_files","C3"),
                      b0_full_prep_ns=med("original_files","B0"),
                      fpga_full_post_ns=med("original_files","post"),
                      exclusive_lhs_ns=med("prepared",CPU[0]), exclusive_rhs_ns=med("prepared","C3"),
                      b0_exclusive_ns=med("prepared","B0"), exclusive_post_ns=med("prepared","post"),
                      b0_encoder_ns=med("encoder","B0"), c3_encoder_ns=med("encoder","C3"))
        for boundary,count,label in (("original_files",3,"full"),("prepared",6,"exclusive")):
            for f in ("B0","C3"):
                xs = [sample(host,patch,boundary,f,i) for i in range(1,count+1)]
                record[f"{f.lower()}_{label}_paired_budget_ns"] = median(
                    x["cpu_ns"]-x["host_prep_ns"]-x["host_post_ns"] for x in xs)
        record["full_paired_budget_ns"] = record["c3_full_paired_budget_ns"]
        record["exclusive_paired_budget_ns"] = record["c3_exclusive_paired_budget_ns"]
        record["h2d_saved_bytes"] = work["b0_bytes"]-work["c3_bytes"]
        enc = median(r["encode_delta_ns"] for r in format_rows if r["patch"]==patch)
        record["h2d_only_paired_max_gbs"] = record["h2d_saved_bytes"]/enc if enc>0 else None
        summary_rows.append(record)
        for name,target in (("timings",repeats),("stages",details)):
            target.extend(dict(patch=patch,**r) for r in read_csv(root/"host"/patch/f"{name}.csv"))
    return summary_rows, repeats, details


def design_effects(summary_rows, workloads):
    keys = ("budget_kib","format","memory","scenario","boundary","mode")
    index = indexed(summary_rows, *keys)
    values = []
    for r in summary_rows:
        b,f,m,s,boundary,mode = (r[k] for k in keys)
        if mode not in ("shared_2","same_bytes","tight_bytes"):
            continue
        base_f, base_m, contrast = {("B0","M1"):("B0","M0","partition"),
                                    ("C3","M1"):("B0","M1","format")}.get((f,m),(None,None,None))
        if contrast is None:
            continue
        base = index[b,base_f,base_m,s,boundary,mode]
        ns, base_ns = r["median_makespan_ns"], base["median_makespan_ns"]
        byte_diff = lambda column: sum(workloads[p,b,f,m][column]-workloads[p,b,base_f,base_m][column]
                                       for p in HELD)
        values.append(dict(**{k:r[k] for k in keys}, contrast=contrast, base_format=base_f, base_memory=base_m,
            base_ns=base_ns, candidate_ns=ns, delta_ns=ns-base_ns if ns is not None and base_ns is not None else None,
            base_rejected=base["rejected"], candidate_rejected=r["rejected"],
            base_peak_dram_bytes=base["median_peak_dram_bytes"], candidate_peak_dram_bytes=r["median_peak_dram_bytes"],
            h2d_delta_bytes=byte_diff("h2d_bytes"), kernel_logical_delta_bytes=byte_diff("kernel_bytes")))
    return values


def audit_cpu(root, frozen):
    cpu = read_json(root/"cpu"/"manifest.json")
    require(cpu["frozen_sha256"] == digest(frozen), "CPU batch uses wrong protocol")
    for patch in HELD:
        proof = read_json(root/"host"/patch/"validation.json")
        expected = cpu["expected"][patch]
        require(expected["cpu_hash"] == proof["cpu_hash"] and expected["shape"] == proof["shape"]
                and expected["nnz"] == proof["cpu_nnz"] and expected["active"] == proof["packets"]["C3"]["active"],
                "CPU batch disagrees with held-out correctness evidence")
    batches = indexed([typed(r) for r in read_csv(root/"cpu"/"batch.csv")], "workers","mode","repeat")
    tasks = defaultdict(list)
    for r in map(typed, read_csv(root/"cpu"/"tasks.csv")):
        tasks[r["workers"],r["mode"],r["repeat"]].append(r)
    require(tasks.keys() == batches.keys(), "CPU task and batch coverage differ")
    for key,rows in tasks.items():
        rows.sort(key=lambda r:r["submit_order"])
        b = batches[key]
        require(tuple(r["patch"] for r in rows) == HELD
                and len({r["batch_start_ns"] for r in rows}) == 1
                and b["makespan_ns"] == max(r["csr_completed_ns"]-r["batch_start_ns"] for r in rows)
                and b["first_csr_ns"] == min(r["csr_completed_ns"]-r["batch_start_ns"] for r in rows)
                and b["release_makespan_ns"] == max(r["release_ns"]-r["batch_start_ns"] for r in rows),
                "CPU batch clock or workload mismatch")
        if key[1] != "measured":
            for r in rows:
                require(literal_eval(r["diagnostic_hash"]) == cpu["expected"][r["patch"]]["cpu_hash"],
                        "CPU warmup/postflight digest drift")
    result = {}
    for w,stats in cpu["summary"].items():
        value = stats["makespan_ns"]["median"]
        observed = [b["makespan_ns"] for (count,mode,_),b in batches.items()
                    if count==int(w) and mode=="measured" and b["count"]==len(HELD)]
        require(len(observed) == 3 and median(observed) == value, "CPU batch reaggregation differs")
        result[int(w)] = value
    return result


def research_report(output, seq_summary, effects, host_summary, cpu_ns):
    index = indexed(seq_summary, "budget_kib","format","memory","scenario","boundary","mode")
    baseline = lambda boundary,mode="shared_2",fmt="C3",mem="M1",scenario="nominal": (
        index[64,fmt,mem,scenario,boundary,mode])
    original = baseline("original_files")
    prepared = baseline("prepared")
    b0 = baseline("prepared",fmt="B0",mem="M0")
    cmp = next(e for e in effects if (e["budget_kib"],e["scenario"],e["boundary"],e["mode"],e["contrast"])
               == (64,"nominal","prepared","shared_2","format"))
    saturated = baseline("prepared",scenario="issue=infinite")
    peak = max(r["median_peak_sram_bytes"] for r in seq_summary
               if r["scenario"]=="nominal" and r["budget_kib"]==64 and r["mode"]=="shared_2")
    original_t = original["median_makespan_ns"]
    prep_t = prepared["median_makespan_ns"]
    cpu_comparison = ", ".join(f"{w} worker {t/1e9:.3f} s" for w,t in cpu_ns.items()) or "미측정"
    faster = [str(w) for w,t in cpu_ns.items() if t < original_t]
    budget_positive = sum(r["exclusive_paired_budget_ns"]>0 for r in host_summary)
    claims = [
        ("B3 logical traffic", "supported in prior comparison", "EXP-013 final-summary: 8/8 held-out complete comparisons, two capacity exclusions"),
        ("C3 byte savings","supported in fixed workload" if cmp["h2d_delta_bytes"] < 0 and
         cmp["kernel_logical_delta_bytes"] < 0 else "mixed",
         f'H2D {cmp["h2d_delta_bytes"]:+} B, logical kernel {cmp["kernel_logical_delta_bytes"]:+} B'),
        ("C3 improves end-to-end","conditional",f'Nominal prepared C3-B0/M1 {cmp["delta_ns"]/1e6:+.3f} ms; sensitivity.csv'),
        ("Vectorized preprocessing","supported by prior CPU time and held-out byte equality",
         "Phase 2C measured 4/4 improvements; Phase 5 scalar-vector parity on all five held-out inputs"),
        ("Async improves sync","conditional",f'Nominal C3 shared 2: {original["median_overlap_speedup"]:.6f}x files, '
         f'{prepared["median_overlap_speedup"]:.6f}x prepared'),
        ("Second buffer adds benefit","conditional",f'C3 shared 1 -> 2: {original["median_second_slot_speedup"]:.6f}x files, '
         f'{prepared["median_second_slot_speedup"]:.6f}x prepared; compare memory peaks'),
        ("Offload breaks even","conditional",f'{budget_positive}/5 positive per-patch median C3 prepared Host budgets; break-even.csv'),
        ("Parallel CPU competitiveness","mixed by baseline",f'{cpu_comparison}; modeled C3 files {original_t/1e9:.3f} s'),
        ("Physical FPGA rates","unverified","HLS synthesis, key-last/CSR integration, arbitration, clock/II and physical memory unmeasured"),
    ]
    write_table(output/"research-claims.csv",[dict(claim=a,status=b,evidence=c) for a,b,c in claims])
    text = f"""# Phase 5C 설계 결정

사전 고정한 B3, B0/B/M0 throughput 기준과 C3/B/M1 메모리 후보를 유지한다. B0/B/M1은 분할 대조군으로 보존한다. F18/I11 벡터 Host와 기존 non-preemptive downstream 우선순위를 사용한다. EXP-013의 완전 비교에서 B3가 보류 8/8 최저 논리 트래픽이었다. Phase 5는 같은 조직의 EXP-015 보류 5패치를 대상으로 한다.

Nominal 64 KiB 공유 2슬롯에서 prepared-input C3는 {prep_t/1e9:.6f} s, B0/M0는 {b0["median_makespan_ns"]/1e9:.6f} s였다. C3의 B0/M1 대비 H2D 차이는 {cmp["h2d_delta_bytes"]:+,} B, 논리 kernel DRAM 차이는 {cmp["kernel_logical_delta_bytes"]:+,} B, makespan 차이는 {cmp["delta_ns"]/1e6:+.3f} ms였다. 설계별 고정 비교와 대역폭·byte cap 예외는 design-effects.csv에 기록했다.

원본 파일 C3 투영은 {original_t/1e9:.3f} s였고 CPU 실측은 {cpu_comparison}였다. 이 모델보다 빠른 CPU worker 조건은 {", ".join(faster) or "관측 없음"}이다. 독립 CPU 측정과 모델을 결합한 값에는 paired 해석을 적용하지 않는다. Prepared-input 병렬 CPU는 미측정이다.

공유 1슬롯을 저메모리 기준으로 사용하고 처리량과 peak 메모리를 함께 검토해 2슬롯을 적용한다. C3의 공유 2슬롯 증분은 원본 파일 {original["median_second_slot_speedup"]:.6f}배, prepared {prepared["median_second_slot_speedup"]:.6f}배였다. 64 KiB의 nominal 논리 SRAM 최대 점유는 {peak:,.0f} B다. 512 KiB는 sensitivity 대조로 보존하며 물리 FIFO·bank·DSP 배치 근거는 별도로 확보해야 한다.

Nominal prepared C3의 issue 서비스 제거 가정 makespan은 {saturated["median_makespan_ns"]/1e9:.6f} s다. 실제 장치 rates, RAW hazard, key-level last 또는 row drain 통합과 physical DMA는 미검증이다. F18은 후보이며 팀원의 42패치에서 C1~C3 42/42, C4 38/42 및 5개 세포 마커 차이가 보고됐다.

[연구 주장 표](research-claims.csv) · [설계 효과](design-effects.csv) · [손익분기](break-even.csv)
"""
    with (output/"architecture-decision.md").open("x",encoding="utf-8",newline="\n") as f:
        f.write(text)


def evaluate(root):
    frozen, config = frozen_config(root)
    incidents = sorted(root.glob("measurement-incidents*.json"))
    for path in incidents:
        incident = read_json(path)
        preserved = root/incident["original_directory_after_preservation"]
        require(all(digest(preserved/name) == expected for name,expected in incident["original_artifacts"].items())
                and digest(root/"host"/incident["patch"]/"timings.csv") != incident["original_artifacts"]["timings.csv"],
                "Interrupted timing was reused or lost")
    workloads, host, workload_summary = inputs(root, frozen)
    cpu_ns = audit_cpu(root, frozen)
    _, params = read_assumptions(CONFIG)
    basic = [(k,p,{},None) for k,p in params.items()]
    sensitivity = list(scenarios(config, params["nominal"]))
    service_rows, projections, thresholds, sequences = [], [], [], []
    events, buffers, resources, format_rows, latencies = [], [], [], [], []
    for patch in HELD:
        rows,_ = host[patch]
        for block in range(1,7):
            encode = rows["encoder",block,"C3"]["wall_ns"]-rows["encoder",block,"B0"]["wall_ns"]
            delta = rows["prepared",block,"C3"]["wall_ns"]-rows["prepared",block,"B0"]["wall_ns"]
            saved = workloads[patch,64,"B0","M1"]["h2d_bytes"]-workloads[patch,64,"C3","M1"]["h2d_bytes"]
            format_rows.append(dict(patch=patch, block=block, encode_delta_ns=encode, prep_delta_ns=delta,
                                    h2d_saved_bytes=saved, h2d_only_tie_gbs=saved/encode if encode>0 else None))
    for b in config["budgets_kib"]:
        for name,p,scales,internal in basic + (sensitivity if b==64 else []):
            is_basic = name in params
            sr = {(patch,f,m):service(workloads[patch,b,f,m],name,p,scales,internal)
                  for patch in HELD for f,m in STRUCTURES}
            service_rows.extend(sr.values())
            for boundary, repeats in config["repetitions"].items():
                if boundary=="cpu_batch" or (not is_basic and boundary=="controlled_files"):
                    continue
                for block in range(1,repeats+1):
                    jobs = {}
                    for f,m in STRUCTURES:
                        group = []
                        for patch in HELD:
                            dev = sr[patch,f,m]
                            r = workloads[patch,b,f,m]
                            host_row = sample(host, patch, boundary, f, block)
                            record = project(host_row, dev["device_ns"])
                            group.append(job_from(record,dev,r,boundary))
                            if is_basic:
                                variants = (CPU[0],) if boundary=="original_files" else CPU
                                for variant in variants:
                                    x = record if variant==CPU[0] else project(
                                        sample(host,patch,boundary,f,block,variant),dev["device_ns"])
                                    keys = dict(budget_kib=b, format=f, memory=m, scenario=name,
                                                boundary=boundary, cpu_variant=variant)
                                    projections.append(dict(**keys, **x))
                                    if name=="nominal":
                                        thresholds.extend(dict(**keys, patch=patch, block=block, axis=ax,
                                            budget_ns=x["budget_ns"], **conditional_threshold(r,p,x["budget_ns"],ax))
                                            for ax in ("link","dram","issue"))
                        jobs[f,m] = group
                    for f,m in STRUCTURES:
                        group = jobs[f,m]
                        sync,_ = run_sequence(group,b,"sync")
                        require(isclose(sync["makespan_ns"], sum(sum(j.durations) for j in group)),
                                "Phase 3 no-overlap sum differs")
                        serial = sum(sample(host,patch,boundary,f,block)["cpu_ns"] for patch in HELD)
                        candidate = (sum(sample(host,patch,boundary,f,block,CPU[1])["cpu_ns"] for patch in HELD)
                                     if boundary!="original_files" else None)
                        modes = ["sync","shared_1","shared_2","independent_2"] if is_basic else ["shared_2"]
                        if name=="nominal":
                            modes += ["same_bytes","tight_bytes"]
                        single = None
                        for mode in modes:
                            cap_jobs = jobs["C3","M1"] if mode in ("same_bytes","tight_bytes") else None
                            keys = dict(budget_kib=b, format=f, memory=m, scenario=name, boundary=boundary,
                                        block=block, mode=mode, basis="Independent patch Host blocks projected as sequence")
                            try:
                                q,cap = run_sequence(group,b,mode,cap_jobs)
                            except Infeasible as exc:
                                sequences.append(dict(**keys, status="rejected", reason=str(exc)))
                                continue
                            t=q["makespan_ns"]
                            if mode=="shared_1":
                                single=t
                            sequences.append(dict(**keys, status="ok", reason="", makespan_ns=t,
                                first_ns=q["first_ns"], sync_ns=sync["makespan_ns"],
                                overlap_speedup=sync["makespan_ns"]/t, second_slot_speedup=single/t
                                if single is not None and mode=="shared_2" else None,
                                median_independent_cpu1_over_model=cpu_ns[1]/t if boundary=="original_files" and 1 in cpu_ns else None,
                                median_independent_cpu2_over_model=cpu_ns[2]/t if boundary=="original_files" and 2 in cpu_ns else None,
                                median_independent_cpu4_over_model=cpu_ns[4]/t if boundary=="original_files" and 4 in cpu_ns else None,
                                projected_cpu_over_model=serial/t, projected_candidate_over_model=candidate/t if candidate else None,
                                patches_per_s=len(HELD)*1e9/t, active_per_s=q["active"]*1e9/t,
                                output_nnz_per_s=q["nnz"]*1e9/t, host_util=q["locks_ns"]["host_worker"]/t,
                                kernel_util=q["locks_ns"]["kernel"]/t,
                                peak_host_bytes=q["peak"]["host"], peak_dram_bytes=q["peak"]["dram"],
                                peak_sram_bytes=q["peak"]["sram"], byte_cap=cap, lower_bound_ns=q["lower_bound_ns"],
                                kernel_input_starved_ns=q["kernel_input_starved_ns"]))
                            if is_basic:
                                events.extend(dict(**keys,**e) for e in q["events"])
                                buffers.extend(dict(**keys,**e) for e in q["buffer_trace"])
                                starts = {e["patch"]:e["start_ns"] for e in q["events"] if e["stage"]=="prep"}
                                previous = 0
                                for e in sorted((e for e in q["events"] if e["stage"]=="post"),key=lambda e:e["end_ns"]):
                                    patch,done = e["patch"],e["end_ns"]
                                    latencies.append(dict(**keys,patch=patch,prep_start_ns=starts[patch],
                                        arrival_to_csr_ns=done,prep_to_csr_ns=done-starts[patch],
                                        completion_interval_ns=done-previous))
                                    previous = done
                                for kind, field in (("reserved","locks_ns"),("intrinsic","intrinsic_ns")):
                                    resources.extend(dict(**keys,kind=kind,resource=k,service_ns=v,ratio=v/t)
                                                     for k,v in q[field].items())
    output = root/"evaluation"
    output.mkdir(exist_ok=False)
    seq_summary = summary(sequences, ("budget_kib","format","memory","scenario","boundary","mode"),
        ("makespan_ns","first_ns","overlap_speedup","second_slot_speedup","patches_per_s","active_per_s",
         "median_independent_cpu1_over_model","median_independent_cpu2_over_model","median_independent_cpu4_over_model",
         "projected_cpu_over_model","projected_candidate_over_model","peak_host_bytes","peak_dram_bytes",
         "peak_sram_bytes","host_util","kernel_util"))
    projected_summary = summary([dict(r,status="ok") for r in projections],
        ("patch","budget_kib","format","memory","scenario","boundary","cpu_variant"),
        ("budget_ns","predicted_sync_ns","speedup","margin_ns"))
    fields = tuple(dict.fromkeys(k for row in sequences for k in row))
    normalized = [{k:r.get(k) for k in fields} for r in sequences]
    host_summary, host_repeats, host_stages = host_tables(root,host,workload_summary,format_rows)
    nominal = [r for r in seq_summary if r["scenario"]=="nominal"]
    development = [r for r in read_csv(PH4/"sequence-summary.csv") if r["scenario"]=="nominal" and
                   r["order"]=="fixed" and r["policy"] in ("sync","shared_1","shared_2") and
                   r["boundary"] in ("original_files","prepared")]
    comparison = [dict(split=split, boundary=r["boundary"], budget_kib=r["budget_kib"],
                       format=r["format"], memory=r["memory"], mode=r.get("mode",r.get("policy")),
                       makespan_ns=r["median_makespan_ns"], first_ns=r["median_first_ns"],
                       patches_per_s=r["median_patches_per_s"], peak_dram_bytes=r["median_peak_dram_bytes"],
                       sync_to_async=r.get("median_overlap_speedup",r.get("median_sync_to_async")))
                  for split,group in (("development",development),("held_out",nominal)) for r in group]
    tables = {"workloads.csv":workload_summary,"verified-join.csv":list(workloads.values()),"device-services.csv":service_rows,
              "paired-sync.csv":projections,"sync-summary.csv":projected_summary,"break-even.csv":thresholds,
              "sequences.csv":normalized,"sequence-summary.csv":seq_summary,"events.csv":events,"buffers.csv":buffers,
              "resources.csv":resources,"patch-latencies.csv":latencies,
              "encode-comparison.csv":format_rows,"host-summary.csv":host_summary,
              "host-repeats.csv":host_repeats,"host-stages.csv":host_stages,"development-held-out.csv":comparison,
              "design-effects.csv":design_effects(seq_summary,workloads),
              "sensitivity.csv":[r for r in seq_summary if "=" in r["scenario"]]}
    for name, table in tables.items():
        write_table(output/name, table)
    original = [r for r in seq_summary if (r["budget_kib"],r["scenario"],r["boundary"],r["mode"])
                ==(64,"nominal","original_files","shared_2")]
    compared = {f"CPU {w} measured":len(HELD)*1e9/t for w,t in cpu_ns.items()}
    compared.update({f"{r['format']}/{r['memory']} modeled":r["median_patches_per_s"] for r in original})
    figure(output/"throughput.svg","Held-out original-file throughput",
           "Five-patch warm-pool CPU observations and nominal shared FPGA projections.",
           [(k,"held_out") for k in compared], [("Patches/s",[("Batch median",compared)])])
    figure(output/"overlap.svg","Held-out nominal C3 / 64 KiB",
           "Model projections for each boundary. Values are medians of corresponding Host blocks.",
           [(k,"held_out") for k in ("original_files","prepared","controlled_files")],
           [("Sync makespan / batch makespan",[(mode,{r["boundary"]:r["median_overlap_speedup"]
             for r in nominal if r["format"]=="C3" and r["budget_kib"]==64 and r["mode"]==mode})
             for mode in ("sync","shared_1","shared_2","independent_2")])])
    link_points = (("0.5 / 1","link_dram=0.0625"),("1 / 2","link_dram=0.125"),
                   ("2 / 4","link_dram=0.25"),("8 / 16","nominal"))
    figure(output/"bandwidth-crossing.svg","PCIe and DRAM sensitivity",
           "PCIe / DRAM GB/s. Conditional prepared-input, 64 KiB, shared two-slot projections.",
           [(label,"held_out") for label,_ in link_points],
           [("Makespan (s)",[(f"{fmt}/{memory}",{label:next(
               r["median_makespan_ns"]/1e9 for r in seq_summary if
               (r["format"],r["memory"],r["scenario"],r["boundary"],r["budget_kib"],r["mode"])
               ==(fmt,memory,scenario,"prepared",64,"shared_2"))
               for label,scenario in link_points}) for fmt,memory in STRUCTURES])])
    host_artifacts = {p:{f.name:digest(f) for f in (root/"host"/p).glob("*") if f.is_file()} for p in HELD}
    write_json(output/"host-handoff.json", dict(schema=1, phase="5B", units="ns", bandwidth_unit="decimal GB/s",
        selection=dict(selected_cpu=CPU[0],selected_fpga="fpga_vector"), patch_order=list(HELD),
        split="held_out", independent_host_observations=len(HELD), frozen_sha256=digest(frozen),
        exp014_system_inputs_sha256=config["exp014"]["final/system-inputs.csv"], a_baseline="unmeasured",
        phases=dict(original_files="Measured B0 and C3 directly", prepared="Matched CPU, B0, C3 and post",
                    encoder="Reused input packet for encoder-only experiment"),
        unmeasured=dict(pinned_memory=None, dma=None, device_kernel=None, prepared_parallel_cpu=None),
        patches={p:dict(artifacts=host_artifacts[p],direct_f18_oracle=True) for p in HELD}))
    research_report(output, seq_summary, tables["design-effects.csv"], host_summary, cpu_ns)
    write_json(output/"phase6-handoff.json", dict(schema=1, phase=5, frozen_sha256=digest(frozen),
        source_sha256=digest(Path(__file__)), held_out=list(HELD),
        development_reference_sha256=digest(PH4/"phase5-handoff.json"), conditions=len(workloads),
        scenario_services=len(service_rows), projections=len(projections), sequences=len(sequences),
        rejected=sum(r["status"]!="ok" for r in sequences), cpu_manifest_sha256=digest(root/"cpu"/"manifest.json"),
        host_inputs=host_artifacts,
        cpu_inputs={f.name:digest(f) for f in (root/"cpu").glob("*") if f.is_file()},
        measurement_incidents_sha256={f.name:digest(f) for f in incidents},
        artifact_sha256={f.name:digest(f) for f in output.iterdir() if f.is_file()},
        hardware="Conditional device rates and exclusive shared DRAM; physical FPGA performance unmeasured",
        generalization="Held-out patches from the same tissue, previously evaluated in EXP-013/014",
        arithmetic="F18/I11 candidate: C1-C3 42/42, C4 38/42, five cell marker discrepancies"))
    print(f"PASS Phase 5 evaluation: {len(workloads)} conditions, {len(sequences)} sequences", flush=True)
