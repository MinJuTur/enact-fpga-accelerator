"""Archive and audit EXP-015, then regenerate publication tables from original observations."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from math import isclose
from pathlib import Path
import re
from shutil import copyfile, copytree, ignore_patterns
from statistics import median
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from experiments.exp014.phase7 import figure

from .async_model import Policy, simulate
from .model import require
from .model_inputs import PATCHES, ROOT, STRUCTURES, digest, indexed, load_inputs, read_csv, read_json
from .phase2c_finalize import audit_rows
from .phase3 import project, read_assumptions, service_row, trials, write_json, write_table
from .phase4 import budget_for, job_from, run as replay_phase4, verify
from .phase5 import HELD, development, frozen_config
from .phase5_evaluate import audit_cpu, evaluate, inputs


DEV = "exp015-phase2c-final"
HISTORY = "exp015-phase2b"
P3 = "exp015-phase3-final"
P4 = "exp015-phase4-replay"
CPU = "exp015-phase4-cpu"
HELD_RUN = "exp015-phase5"
FROZEN_SHA256 = "807e6d5dfc7ca73b939ad7502049cb140e90e872302f9f6fcfec4f5a68398f53"
RUNS = ("exp015-phase1-patch_3_2", "exp015-phase1-patch_3_2-final", "exp015-phase2a-patch_3_2",
        "exp015-phase2a-patch_3_2-encoder", HISTORY, "exp015-phase2c", DEV, P3, CPU, P4, HELD_RUN)
SENSITIVE = re.compile(rb"(?:[A-Za-z]:[\\/]+(?:Users|dev|Windows)[\\/]|/(?:home|Users)/|github_pat_|ghp_[A-Za-z0-9]{20,})")


def check_hashes(folder, files):
    for name, expected in files.items():
        require(digest(folder/name) == expected, f"Raw SHA-256 mismatch: {folder.name}/{name}")


def pack(raw, destination):
    destination.mkdir(parents=True, exist_ok=False)
    members, times = {}, {}
    with ZipFile(destination/"evidence.zip", "x") as archive:
        for run in RUNS:
            require((raw/run).is_dir(), f"Missing run: {run}")
            for f in sorted((raw/run).rglob("*")):
                if not f.is_file():
                    continue
                name = f.relative_to(raw).as_posix()
                require(f.suffix in {".csv", ".json", ".md", ".svg"} and not f.is_symlink(),
                        f"Unexpected artifact type: {name}")
                data = f.read_bytes()
                require(not SENSITIVE.search(data), f"Check local path or credential in {name}")
                members[name] = dict(sha256=sha256(data).hexdigest(), bytes=len(data))
                if run == HELD_RUN and (f.name in {"frozen.json", "validation.json", "manifest.json"}
                                       or f.name.startswith("measurement-incidents")):
                    times[name] = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=9)
    write_json(destination/"manifest.json", dict(schema=1, member_hash_basis="raw bytes",
        archive_sha256=digest(destination/"evidence.zip"), members=members, original_mtime_utc=times))


def unpack(evidence, target):
    manifest = read_json(evidence/"manifest.json")
    require(digest(evidence/"evidence.zip") == manifest["archive_sha256"], "Evidence archive changed")
    target.mkdir(parents=True, exist_ok=False)
    with ZipFile(evidence/"evidence.zip") as archive:
        require(sorted(archive.namelist()) == sorted(manifest["members"]), "Archive membership differs")
        for name, spec in manifest["members"].items():
            rel = Path(name)
            require(not rel.is_absolute() and ".." not in rel.parts and rel.parts[0] in RUNS,
                    f"Invalid archive entry: {name}")
            data = archive.read(name)
            require(len(data) == spec["bytes"] and sha256(data).hexdigest() == spec["sha256"],
                    f"Archive member changed: {name}")
            path = target/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                f.write(data)
    return manifest


def audit_events(folder, *, held):
    names = ("sequences.csv", "events.csv", "buffers.csv") if held else (
        "sequence-repeats.csv", "event-trace.csv", "buffer-lifetimes.csv")
    fields = ("budget_kib", "format", "memory", "scenario", "boundary", "block") + (
        ("mode",) if held else ("policy", "order"))
    runs = indexed(read_csv(folder/names[0]), *fields)
    key = lambda r: tuple(r[k] for k in fields)
    stages, finishes, live = defaultdict(set), defaultdict(list), defaultdict(set)
    allowed = {k for k,r in runs.items() if r["status"] == "ok" and
               (not held or r["scenario"] in {"ideal","nominal","restricted"})}
    for r in read_csv(folder/names[1]):
        k = key(r)
        identity = r["patch"], r["stage"]
        require(k in allowed and identity not in stages[k] and
                0 <= float(r["ready_ns"]) <= float(r["start_ns"]) <= float(r["end_ns"]),
                "Unexpected, duplicate, or unordered event")
        stages[k].add(identity)
        if r["stage"] == "post":
            finishes[k].append(float(r["end_ns"]))
    for r in read_csv(folder/names[2]):
        k = key(r)
        entry = r["patch"], r["pool"]
        if r["action"] == "allocate":
            require(entry not in live[k], "Buffer overwritten")
            live[k].add(entry)
        else:
            require(r["action"] == "release" and entry in live[k], "Unmatched buffer release")
            live[k].remove(entry)
        cap = ("byte_cap",)*2 if held else ("host_byte_limit","dram_byte_limit")
        require(all(0 <= int(r[n]) <= int(runs[k][c]) for n,c in zip(("host","dram"),cap)),
                "Buffer capacity exceeded")
    count = 5 if held else 4
    require(set(stages) == set(live) == allowed and not any(live.values()), "Event/buffer coverage differs")
    for k in allowed:
        require(len(stages[k]) == count*7 and len(finishes[k]) == count
                and isclose(min(finishes[k]), float(runs[k]["first_ns"]))
                and isclose(max(finishes[k]), float(runs[k]["makespan_ns"])), "Completion clock differs")
    for r in runs.values():
        if r["status"] == "ok":
            require(float(r["makespan_ns"]) + 1e-5 >= float(r["lower_bound_ns"]),
                    "Model result violates lower bound")
        else:
            require(held and r["mode"]=="tight_bytes" and r["format"]=="B0"
                    and r["reason"].startswith("Single-patch buffer capacity exceeded"), "Unexpected rejection")
    return dict(total=len(runs), completed=sum(r["status"]=="ok" for r in runs.values()),
                rejected=sum(r["status"]!="ok" for r in runs.values()), traced=len(allowed), events=len(allowed)*count*7)


def audit(raw, manifest):
    require(digest(raw/HELD_RUN/"frozen.json") == FROZEN_SHA256, "Original evaluation freeze changed")
    frozen, config = frozen_config(raw/HELD_RUN)
    earlier = read_json(raw/HISTORY/"host-handoff.json")
    for patch, entry in earlier["patches"].items():
        for scope, hashes in entry["artifacts"].items():
            check_hashes(raw/HISTORY/scope/patch, hashes)
    phase2a = read_json(raw/HISTORY/"phase2a-source-audit.json")
    a_manifest = read_json(raw/"exp015-phase2a-patch_3_2"/"manifest.json")
    for name, value in phase2a["files"].items():
        require(a_manifest["sources"][name] == value["phase2a_sha256"] and value["prior_bytes_reconstructed"],
                f"Phase 2A historical source reference differs: {name}")
    proj, services, dev, _ = verify(raw/P3, raw/DEV)
    _, dev_host, evidence = load_inputs(raw/DEV,raw/HISTORY)
    phase4 = read_json(raw/P4/"phase5-handoff.json")
    check_hashes(raw/P4, phase4["artifact_sha256"])
    check_hashes(raw/CPU, phase4["cpu_batch_artifact_sha256"])
    p4 = audit_events(raw/P4, held=False)
    p5root = raw/HELD_RUN
    p5 = p5root/"evaluation"
    phase5 = read_json(p5/"phase6-handoff.json")
    check_hashes(p5, phase5["artifact_sha256"])
    check_hashes(p5root/"cpu", phase5["cpu_inputs"])
    check_hashes(p5root, phase5["measurement_incidents_sha256"])
    require(digest(Path(__file__).with_name("phase5_evaluate.py")) == phase5["source_sha256"],
            "Phase 5 evaluation source differs")
    _, assumptions = read_assumptions(raw/P3/"assumptions.json")
    held, _, _ = inputs(p5root, frozen)
    for patch, hashes in phase5["host_inputs"].items():
        check_hashes(p5root/"host"/patch, hashes)
    incidents = {}
    for name in phase5["measurement_incidents_sha256"]:
        incident = read_json(p5root/name)
        archive = p5root/incident["original_directory_after_preservation"]
        active = p5root/"host"/incident["patch"]
        check_hashes(archive, incident["original_artifacts"])
        old = audit_rows(archive)
        new = audit_rows(active)
        require(len(old)==len(new)==65 and
                read_json(archive/"manifest.json")["frozen_sha256"]==digest(frozen)
                ==read_json(active/"manifest.json")["frozen_sha256"] and
                read_json(archive/"validation.json")==read_json(active/"validation.json"),
                "Repeat scope or correctness changed")
        require(max(int(r["wall_ns"]) for r in old) > 180e9
                and max(int(r["wall_ns"]) for r in new) < 60e9, "Incident timing signature differs")
        require(Counter((r["mode"],r["path"],r["warmup"]) for r in old)
                == Counter((r["mode"],r["path"],r["warmup"]) for r in new), "Remeasurement omitted a timing scope")
        for tag, value in incident["observed_ns"].items():
            _, block, path = tag.split("_",2)
            path = "cpu_legacy" if path=="cpu" else path
            require(any(r["mode"]=="original_files" and r["path"].lower()==path
                        and r["block"]==("0" if block=="warmup" else block.removeprefix("block"))
                        and int(r["wall_ns"])==value for r in old), "Incident record is not in the original timing")
        incidents[incident["patch"]] = dict(original_and_repeated_rows=len(new),
            original_measured_max_ns=max(int(r["wall_ns"]) for r in old if r["warmup"]=="False"),
            repeated_measured_max_ns=max(int(r["wall_ns"]) for r in new if r["warmup"]=="False"),
            recorded_ns=incident["observed_ns"])
    freeze_time = datetime.fromisoformat(config["frozen_utc"])
    require(all(datetime.fromisoformat(t)>freeze_time for name,t in manifest["original_mtime_utc"].items()
                if "/host/" in name and name.endswith("/validation.json")), "Freeze timing provenance differs")
    policy = read_csv(p5root/"development-policy.csv")
    require(len(policy)==162 and all(r["trace_identical"]=="True" and r["makespan_ns"]==r["post_first_makespan_ns"]
                            and r["first_ns"]==r["post_first_ns"] for r in policy), "Policy evidence differs")
    policy_replay, _ = development()
    require([{k:str(v) for k,v in row.items()} for row in policy_replay]==policy,"Development policy replay differs")
    p5counts = audit_events(p5, held=True)
    require((len(proj),p4["total"],p4["events"],len(held),p5counts["total"],p5counts["rejected"],
             p5counts["events"],len(phase5["artifact_sha256"]))==(1944,993,27804,30,1935,60,42000,25),
            "Final coverage differs")
    for ledger, patches in ((dev,PATCHES),(held,HELD)):
        for patch in patches:
            observations = {r["host_observation_id"] for k,r in ledger.items() if k[0]==patch}
            require(len(observations)==1, "Host observation counted more than once")
    for key, r in services.items():
        expected = service_row(dev[key[:4]], key[-1], assumptions[key[-1]], r["traffic"])
        require(all(str(v)==str(r[k]) or isinstance(v,(int,float)) and isclose(v,float(r[k]))
                    for k,v in expected.items()), "Phase 3 device service differs")
    for (p,b,f,m,s,scope,variant,block), row in proj.items():
        sample = project(next(x for x in trials(dev_host[p],f,scope,variant) if x["block"]==block),
                         float(services[p,b,f,m,s]["device_ns"]))
        require(all(str(v)==str(row[k]) or isinstance(v,(int,float)) and not isinstance(v,bool)
                    and isclose(v,float(row[k])) for k,v in sample.items()), "Phase 3 Host replay differs")
    cpu = audit_cpu(p5root, frozen)
    return dict(phase3_projections=len(proj), phase4=p4, phase5=p5counts, phase5_device_conditions=len(held),
                phase5_result_hashes=len(phase5["artifact_sha256"]), independent_host_workloads=[4,5],
                frozen_sha256=FROZEN_SHA256, policy_trace_matches=len(policy), cpu_held_medians_ns=cpu,
                exp014_normalized_sources=evidence["normalized_source_checks"],
                exp014_raw_sources=evidence["raw_evidence_checks"],
                incident_checks=incidents,
                archive_members=len(manifest["members"]),
                replay_scope="Real Host observations archived; no ENACT original or FPGA measurement needed")


def dev_controlled(raw):
    forecasts, services, ledger, _ = verify(raw/P3, raw/DEV)
    for b in (64,512):
        for f,m in STRUCTURES:
            for scenario in ("ideal","nominal","restricted"):
                for block in range(1,7):
                    keys = [(p,b,f,m,scenario) for p in PATCHES]
                    refs = [forecasts[(*k,"controlled_files","cpu_legacy",block)] for k in keys]
                    candidate = sum(float(forecasts[(*k,"controlled_files","cpu_checked_sort",block)]["cpu_ns"])
                                    for k in keys)
                    serial = sum(float(r["cpu_ns"]) for r in refs)
                    jobs = [job_from(r,services[k],ledger[k[:4]],"controlled_files") for r,k in zip(refs,keys)]
                    synchronous = sum(sum(j.durations) for j in jobs)
                    for label, slots in (("sync",1),("shared_1",1),("shared_2",2)):
                        cap = budget_for(jobs, slots)
                        p = Policy("sync" if label=="sync" else "shared",slots,cap,cap,b*1024,False,True)
                        x = simulate(jobs,p)
                        t = x["makespan_ns"]
                        yield dict(boundary="controlled_files",budget_kib=b,format=f,memory=m,scenario=scenario,
                                   block=block,mode=label,makespan_ns=t,first_ns=x["first_ns"],overlap_speedup=synchronous/t,
                                   patches_per_s=len(jobs)*1e9/t,active_per_s=x["active"]*1e9/t,
                                   projected_cpu_over_model=serial/t,projected_candidate_over_model=candidate/t,
                                   host_util=x["locks_ns"]["host_worker"]/t,kernel_util=x["locks_ns"]["kernel"]/t,
                                   peak_host_bytes=x["peak"]["host"],peak_dram_bytes=x["peak"]["dram"],
                                   peak_sram_bytes=x["peak"]["sram"])


MODELS = ("makespan_ns","first_ns","overlap_speedup","patches_per_s","active_per_s","projected_cpu_over_model",
          "projected_candidate_over_model","host_util","kernel_util","peak_host_bytes","peak_dram_bytes","peak_sram_bytes")


def performance(raw):
    groups = defaultdict(list)
    key_names = ("split","boundary","budget_kib","format","memory","scenario","mode")
    dev_names = dict(overlap_speedup="sync_to_async",projected_cpu_over_model="cpu_projection_to_async",
                     projected_candidate_over_model="checked_projection_to_async",peak_sram_bytes="peak_sram_active_bytes")
    streams = [
        ("development", [r | {"mode":r["policy"]} | {k:r[v] for k,v in dev_names.items()}
                         for r in read_csv(raw/P4/"sequence-repeats.csv")
                         if r["order"]=="fixed" and r["boundary"]!="preencoded_host"]),
        ("development", dev_controlled(raw)),
        ("held_out", read_csv(raw/HELD_RUN/"evaluation"/"sequences.csv")),
    ]
    for split, rows in streams:
        for r in rows:
            if r["mode"] in ("sync","shared_1","shared_2") and r["scenario"] in ("ideal","nominal","restricted"):
                x = r | {"split":split}
                groups[tuple(x[k] if k!="budget_kib" else int(x[k]) for k in key_names)].append(x)
    importance = {("B0","M0"):"throughput",("B0","M1"):"partition_ablation",("C3","M1"):"memory"}
    cpu = {s: read_json(folder/"manifest.json")["summary"] for s,folder in (
        ("development",raw/CPU),("held_out",raw/HELD_RUN/"cpu"))}
    kernel = {}
    for split, path in (("development",raw/P3),("held_out",raw/HELD_RUN/"evaluation")):
        for r in read_csv(path/"device-services.csv"):
            key = (split,int(r["budget_kib"]),r["format"],r["memory"],r["scenario"])
            kernel[key] = kernel.get(key,0) + float(r["kernel_ns"])
    for k, block in groups.items():
        split,boundary,b,f,m,s,mode = k
        stats = {}
        for field in MODELS:
            a = [float(r[field]) for r in block if r.get(field) not in ("",None)]
            stats.update({f"{label}_{field}":func(a) if a else None
                          for label,func in (("median",median),("min",min),("max",max))})
        independent = {f"cpu_{w}_measured_over_model": (
            cpu[split][str(w)]["makespan_ns"]["median"]/stats["median_makespan_ns"]
            if boundary=="original_files" and str(w) in cpu[split] else None) for w in (1,2,4)}
        yield dict(**dict(zip(key_names,k)), design=importance[f,m], blocks=len(block), route="B",
                   host_evidence=("C3 measured plus independent format adjustment" if split=="development" and f=="B0"
                                  else "Direct per-format Host observations"),
                   device_resident_kernel_batch_ns=kernel[split,b,f,m,s], **stats, **independent)


def report(raw, output):
    output.mkdir(parents=True, exist_ok=False)
    data = list(performance(raw))
    write_table(output/"performance.csv", data)
    write_table(output/"baseline-b0.csv",[r for r in data if (r["format"],r["memory"],r["budget_kib"],r["mode"])
                ==("B0","M0",64,"shared_1")])
    workload = []
    for split,path in (("development",raw/P3),("held_out",raw/HELD_RUN/"evaluation")):
        for r in read_csv(path/"verified-join.csv"):
            if (r["format"],r["budget_kib"],r["memory"]) == ("C3","64","M1"):
                workload.append(dict(split=split,**{k:r[k] for k in ("patch","bins","cells","features","edges",
                    "raw_contributions","active_contributions","output_nnz","output_csr_bytes","packet_bytes")}))
    write_table(output/"workloads.csv", workload)
    host = []
    for patch in PATCHES:
        row = read_json(raw/DEV/"compare"/patch/"comparison.json")
        host.append(dict(patch=patch,**{f"{stage}_{variant}_median_ns":row[stage]["medians_ns"][side]
                    for stage in ("edge","fpga") for variant,side in (("scalar","lhs_ns"),("vector","rhs_ns"))}))
    write_table(output/"host-vectorization.csv",host)
    cpu = []
    for split,path in (("development",raw/CPU),("held_out",raw/HELD_RUN/"cpu")):
        rows = [r for r in read_csv(path/"batch.csv") if r["mode"]=="measured"]
        for w in ("1","2","4"):
            a = [r for r in rows if r["workers"]==w]
            cpu.append(dict(split=split,workers=int(w),batches=len(a),
                median_makespan_ns=median(int(r["makespan_ns"]) for r in a),
                median_patches_per_s=median(float(r["patches_per_s"]) for r in a),
                peak_sampled_rss_bytes=max(int(r["peak_sampled_pool_and_parent_rss_bytes"]) for r in a)))
    write_table(output/"cpu-measured.csv",cpu)
    trade = []
    for split,path in (("development",raw/P3),("held_out",raw/HELD_RUN/"evaluation")):
        ledger = [r for r in read_csv(path/"verified-join.csv") if r["budget_kib"]=="64"]
        for f,m in STRUCTURES:
            r = next(r for r in data if (r["split"],r["format"],r["memory"],r["scenario"],
                     r["budget_kib"],r["boundary"],r["mode"])==(split,f,m,"nominal",64,"prepared","shared_2"))
            trade.append(dict(split=split,format=f,memory=m,
                h2d_bytes=sum(int(x["h2d_bytes"]) for x in ledger if (x["format"],x["memory"])==(f,m)),
                logical_kernel_bytes=sum(int(x["kernel_bytes"]) for x in ledger if (x["format"],x["memory"])==(f,m)),
                **{k:r[k] for k in ("median_makespan_ns","median_peak_dram_bytes","device_resident_kernel_batch_ns")}))
    write_table(output/"format-tradeoff.csv",trade)
    threshold = read_csv(raw/HELD_RUN/"evaluation"/"sensitivity.csv")
    points = [r for r in threshold if r["scenario"].startswith("link_dram=") and r["boundary"]=="prepared"]
    write_table(output/"link-dram-sensitivity.csv",points)
    copyfile(raw/HELD_RUN/"evaluation"/"bandwidth-crossing.svg",output/"bandwidth-crossing.svg")
    copyfile(raw/P3/"assumptions.json",output/"device-assumptions.json")
    copyfile(raw/HELD_RUN/"frozen.json",output/"frozen-evaluation.json")
    figure(output/"host-vectorization.svg","Measured Host preparation",
           "Development medians, 10 edge-only pairs and 6 exclusive pairs per patch.",
           [(p,"development") for p in PATCHES],
           [(title, [(name,{r["patch"]:r[f"{stage}_{name}_median_ns"]/1e6 for r in host})
                     for name in ("scalar","vector")])
            for stage,title in (("edge","Edge preparation (ms)"),("fpga","Exclusive Host prep (ms)"))])
    panels = []
    for field, axis, unit in (("h2d_bytes","H2D packet (MB)",1e6),
                              ("median_makespan_ns","Prepared makespan (s)",1e9)):
        panels.append((axis,[(f"{f}/{m}",{r["split"]:r[field]/unit for r in trade
                                         if (r["format"],r["memory"])==(f,m)}) for f,m in STRUCTURES]))
    splits = ("development","held_out")
    figure(output/"format-tradeoff.svg","Packet size and modeled throughput",
           "Nominal 64 KiB shared two slots. The five-patch and four-patch batches are separate.",
           [(s,s) for s in splits],panels)
    comparisons = [(s,s) for s in splits]
    figure(output/"cpu-vs-fpga.svg","Original-file batch throughput",
           "CPU is measured. FPGA is nominal B0/B/M0, 64 KiB, shared one slot, modeled.",
           comparisons,[("Patches/s",[(f"CPU {w}",{r["split"]:r["median_patches_per_s"] for r in cpu if r["workers"]==w})
                                 for w in (1,2,4)] + [("FPGA model",{
              r["split"]:r["median_patches_per_s"] for r in data if (r["format"],r["memory"],r["mode"],
              r["boundary"],r["scenario"],r["budget_kib"])==("B0","M0","shared_1","original_files","nominal",64)})])])
    figure(output/"overlap-by-boundary.svg","Synchronous / asynchronous makespan",
           "Conditional modeled speedup, nominal 64 KiB, fixed order.",
           comparisons,[(title,[(f"{f} {mode[-1]} slot",{r["split"]:r["median_overlap_speedup"]
               for r in data if (r["format"],r["memory"],r["mode"],r["boundary"],r["scenario"],r["budget_kib"])
               ==(f,m,mode,boundary,"nominal",64)}) for f,m in (("B0","M0"),("C3","M1"))
               for mode in ("shared_1","shared_2")]) for boundary,title in (
                   ("original_files","Original files"),("prepared","Prepared input"))])


def replay(evidence, raw, output):
    require(raw.resolve()==(ROOT/"results/tmp").resolve(), "Replay in an isolated source copy with fresh results/tmp")
    manifest = unpack(evidence,raw)
    validation = audit(raw,manifest)
    output.mkdir(parents=True, exist_ok=False)
    phase4_out = output/"phase4"
    replay_phase4(argparse.Namespace(phase3=raw/P3,host=raw/DEV,cpu=raw/CPU,
                  config=Path(__file__).with_name("phase4_policy.json"),output=phase4_out))
    phase5_out = output/"phase5"
    copytree(raw/HELD_RUN,phase5_out,ignore=ignore_patterns("evaluation"))
    evaluate(phase5_out)
    for original,new,skip in ((raw/P4,phase4_out,"phase5-handoff.json"),
                              (raw/HELD_RUN/"evaluation",phase5_out/"evaluation","phase6-handoff.json")):
        matches = {f.name:digest(f) for f in original.iterdir() if f.name!=skip}
        check_hashes(new,matches)
        validation[f"{new.parent.name if new.name=='evaluation' else new.name}_replayed_raw_matches"] = len(matches)
    report(raw,output/"publication")
    write_json(output/"publication"/"validation.json",validation)
    print("PASS isolated Phase 3 projections, Phase 4/5 replay and publication regeneration",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("pack","audit","replay"))
    parser.add_argument("--raw",type=Path,default=ROOT/"results/tmp")
    parser.add_argument("--evidence",type=Path,default=ROOT/"results/exp015/evidence")
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    if args.command=="pack":
        pack(args.raw,args.evidence)
        return
    require(args.output is not None,"Supply a fresh --output")
    if args.command=="replay":
        replay(args.evidence,args.raw,args.output)
    else:
        validation = audit(args.raw,read_json(args.evidence/"manifest.json"))
        report(args.raw,args.output)
        write_json(args.output/"validation.json",validation)
        print(f"PASS EXP-015 audit and report: {args.output.name}",flush=True)


if __name__ == "__main__":
    main()
