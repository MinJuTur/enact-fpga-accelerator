"""Freeze development choices, then measure or evaluate the fixed held-out set."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from math import isclose
from pathlib import Path
from statistics import median

from .async_model import Policy, simulate
from .model import require
from .model_inputs import EXP14, PATCHES, ROOT, STRUCTURES, digest, read_csv, read_json
from .phase3 import write_json, write_table
from .phase4 import budget_for, job_from, verify


HELD = ("patch_6_0", "patch_4_5", "patch_5_0", "patch_1_3", "patch_2_4")
HERE = Path(__file__).parent
TMP = ROOT / "results/tmp"
PH3 = TMP / "exp015-phase3-final"
DEV_HOST = TMP / "exp015-phase2c-final"
PH4 = TMP / "exp015-phase4-replay"
DEV_CPU = TMP / "exp015-phase4-cpu"
CONFIG = HERE / "phase3_assumptions.json"
AXES = dict(link=[0.5, 2], dram=[0.5, 2], issue=[0.5, 2, "infinite"],
            decoder=[0.5, 2], accumulate=[0.5, 2], emit=[0.5, 2],
            lanes=[2, 8], startup_ns=[0, 20000], staging_ns=[0, 200000],
            internal_gbs=[1, 4, 16], link_dram=[0.0625, 0.125, 0.25])
SOURCES = ("host.py", "optimized_host.py", "phase2c.py", "phase2c_finalize.py", "output_wire.py",
           "async_model.py", "phase4.py", "cpu_batch_benchmark.py", "phase5.py", "phase5_host.py",
           "phase3_assumptions.json", "model.py", "model_inputs.py")


def check_files(root, hashes):
    for name, expected in hashes.items():
        require(digest(root/name) == expected, f"Evidence changed: {name}")


def development():
    handoff = read_json(PH4 / "phase5-handoff.json")
    check_files(PH4, handoff["artifact_sha256"])
    check_files(DEV_CPU, handoff["cpu_batch_artifact_sha256"])
    require(digest(PH3/"phase4-handoff.json") == handoff["phase3_handoff_sha256"], "Phase 3 handoff changed")
    forecasts, services, ledger, _ = verify(PH3, DEV_HOST)
    archived = read_csv(PH4 / "sequence-repeats.csv")
    event_rows = read_csv(PH4 / "event-trace.csv")
    require(len(archived) == 993 and len(event_rows) == 27804, "Phase 4 replay coverage changed")
    result = []
    for boundary, repeats in (("original_files", 3), ("prepared", 6)):
        for budget in (64, 512):
            for fmt, memory in STRUCTURES:
                for block in range(1, repeats+1):
                    keys = [(p, budget, fmt, memory, "nominal") for p in PATCHES]
                    jobs = [job_from(forecasts[(*k, boundary, "cpu_legacy", block)], services[k],
                                     ledger[k[:4]], boundary) for k in keys]
                    for mode, slots in (("sync", 1), ("shared_1", 1), ("shared_2", 2)):
                        cap = budget_for(jobs, slots)
                        policy = Policy("sync" if mode == "sync" else "shared", slots, cap, cap,
                                        budget*1024, False, True)
                        base = simulate(jobs, policy)
                        post = simulate(jobs, policy, post_first=True)
                        ref, = [r for r in archived if (r["boundary"], r["order"], r["scenario"],
                                int(r["budget_kib"]), r["format"], r["memory"], r["policy"], int(r["block"]))
                                == (boundary, "fixed", "nominal", budget, fmt, memory, mode, block)]
                        require(isclose(base["makespan_ns"], float(ref["makespan_ns"])) and
                                isclose(base["first_ns"], float(ref["first_ns"])), "Phase 4 raw replay drift")
                        require(base == post, "Existing downstream-priority and explicit post-first differ")
                        result.append(dict(boundary=boundary, budget_kib=budget, format=fmt, memory=memory,
                                           mode=mode, block=block, makespan_ns=base["makespan_ns"],
                                           first_ns=base["first_ns"], post_first_ns=post["first_ns"],
                                           post_first_makespan_ns=post["makespan_ns"],
                                           post_wait_ns=sum(e["resource_wait_ns"] for e in post["events"]
                                                            if e["stage"] == "post"),
                                           peak_host_bytes=base["peak"]["host"], peak_dram_bytes=base["peak"]["dram"],
                                           host_busy_ns=base["locks_ns"]["host_worker"],
                                           kernel_busy_ns=base["locks_ns"]["kernel"], trace_identical=True))
    batch = read_csv(DEV_CPU/"batch.csv")
    cpu = {w: median(int(r["makespan_ns"]) for r in batch if r["mode"]=="measured" and int(r["workers"])==w)
           for w in (1, 2, 4)}
    require(all(cpu[w] == handoff["cpu_original_file_medians_ns"][str(w)] for w in cpu), "CPU median drift")
    return result, cpu


def freeze(output):
    rows, cpu = development()
    output.mkdir(parents=True, exist_ok=False)
    write_table(output/"development-policy.csv", rows)
    archived = read_json(PH4/"phase5-handoff.json")
    files = ["final/system-inputs.csv", "final/handoff.json", "phase5/packets.csv",
             "phase5/validation.json", "phase6/supplement/capacity.csv", "phase6/supplement/per-condition.csv"]
    write_json(output/"frozen.json", dict(schema=1, frozen_utc=datetime.now(timezone.utc).isoformat(),
        held_out=list(HELD), development=list(PATCHES), host_policy="phase4_downstream",
        policy_rule="Require strict first-result improvement and nominal makespan regression <=1% in both boundaries",
        policy_result="Equivalent: existing non-preemptive downstream scan already selects runnable post first",
        variants=STRUCTURES, budgets_kib=[64, 512], base_scenarios=["ideal", "nominal", "restricted"],
        repetitions=dict(original_files=3, prepared=6, controlled_files=6, cpu_batch=3),
        primary_resources="One Host worker, shared DMA/link/DRAM, one kernel, 1/2 slots",
        sensitivity=AXES, sensitivity_scope="nominal / 64 KiB / shared 2, both main boundaries",
        byte_caps="Common C3 2-slot cap and C3 peak single-job requirement; same slot count is separate",
        phase4_sha256=digest(PH4/"phase5-handoff.json"), phase4_original_code_sha256=archived["code_sha256"],
        phase3_sha256=digest(PH3/"phase4-handoff.json"), development_rows_sha256=digest(output/"development-policy.csv"),
        development_cpu_medians_ns=cpu, sources={f:digest(HERE/f) for f in SOURCES},
        exp014={f:digest(EXP14/f) for f in files},
        evidence_order="Only development timings and fixed specification used in policy selection"))
    print(f"PASS Phase 5A freeze: {len(rows)} development comparisons", flush=True)


def frozen_config(root):
    path = root/"frozen.json"
    manifest = read_json(path)
    require(tuple(manifest["held_out"]) == HELD and set(HELD).isdisjoint(PATCHES)
            and manifest["host_policy"] == "phase4_downstream" and manifest["sensitivity"] == AXES,
            "Held-out policy changed")
    check_files(HERE, manifest["sources"])
    check_files(EXP14, manifest["exp014"])
    require(digest(root/"development-policy.csv") == manifest["development_rows_sha256"]
            and digest(PH4/"phase5-handoff.json") == manifest["phase4_sha256"]
            and digest(PH3/"phase4-handoff.json") == manifest["phase3_sha256"], "Frozen sources changed")
    return path, manifest


def benchmark_cpu(root, data_root):
    from argparse import Namespace
    import os
    import psutil
    from experiments.exp012.run import provenance
    from experiments.exp012.validation import patch_inputs
    from .cpu_batch_benchmark import MIN_FREE, THREAD_VARS, worker_run
    from .model import statistics

    frozen, _ = frozen_config(root)
    require(all(os.environ.get(k) == "1" for k in THREAD_VARS), "Set OMP/OpenBLAS/MKL threads to 1")
    expected = {}
    for patch in HELD:
        proof = read_json(root/"host"/patch/"validation.json")
        require(patch_inputs(data_root, patch) == proof["fingerprints"], "CPU batch input changed")
        expected[patch] = dict(cpu_hash=proof["cpu_hash"], shape=proof["shape"], nnz=proof["cpu_nnz"],
                               active=proof["packets"]["C3"]["active"])
    output = root/"cpu"
    output.mkdir(exist_ok=False)
    args = Namespace(data_root=data_root, repeats=3)
    rows, tasks, stages, workers, excluded = [], [], [], {}, {}
    env = provenance()
    historical = read_json(DEV_CPU/"manifest.json")["env"]
    require(all(env[k] == historical[k] for k in ("python", "packages", "thread_environment")), "CPU pool environment changed")
    try:
        for w in (1, 2, 4):
            try:
                if psutil.virtual_memory().available < MIN_FREE + w*2**30:
                    raise MemoryError("Insufficient RAM for guarded worker pool")
                workers[w] = worker_run(w, args, expected, rows, tasks, stages)
            except MemoryError as error:
                excluded[w] = str(error)
    finally:
        for name, table in (("batch", rows), ("tasks", tasks), ("stages", stages)):
            if table:
                write_table(output/f"{name}.csv", table)
        summary = {w:{k:statistics([r[k] for r in rows if r["workers"] == w and r["mode"] == "measured"])
                       for k in ("makespan_ns", "first_csr_ns", "patches_per_s", "active_per_s",
                                 "peak_sampled_pool_and_parent_rss_bytes")} for w in workers}
        write_json(output/"manifest.json", dict(frozen_sha256=digest(frozen), summary=summary, excluded=excluded,
                   env=env, workers=workers, expected=expected, prepared_parallel="unmeasured",
                   scope="Dispatch to last CSR. Release and parent notification separate. Warm pool and unflushed file cache.",
                   memory="100 ms sampled summed RSS, includes shared pages"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "host", "cpu", "evaluate"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--patch", choices=HELD)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.root)
    elif args.command == "host":
        from .phase5_host import measure
        frozen, _ = frozen_config(args.root)
        historic = read_json(DEV_HOST/"full"/PATCHES[0]/"manifest.json")["env"]
        measure(args.data_root, args.patch, args.root/"host"/args.patch, frozen, historic)
    elif args.command == "cpu":
        benchmark_cpu(args.root, args.data_root)
    else:
        from .phase5_evaluate import evaluate
        evaluate(args.root)


if __name__ == "__main__":
    main()
