"""Measure independent CPU patch batches with a Windows spawn pool."""
import argparse
from datetime import datetime, timezone
import multiprocessing as mp
import os
from pathlib import Path
from time import perf_counter_ns, sleep

import psutil
from threadpoolctl import threadpool_info, threadpool_limits

from .benchmark import cpu_hash, json_file
from .host import aggregate_cpu, prepare_patch
from .model import require, statistics
from .model_inputs import PATCHES, ROOT, digest, read_json
from experiments.exp010.run import write_csv
from experiments.exp012.run import provenance
from experiments.exp012.validation import patch_inputs

MIN_FREE = 3 * 2**30
THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def initialize(ready):
    # Holding the limiter for the entire process also covers independent tasks.
    global _thread_limiter
    _thread_limiter = threadpool_limits(limits=1)
    ready.put(dict(pid=os.getpid(), threads=[{
        k: p.get(k) for k in ("internal_api", "num_threads", "version")
    } for p in threadpool_info()]))


def patch_task(data_root, patch, expected, verify):
    started = perf_counter_ns()
    stages = {}
    prepared = prepare_patch(data_root, patch, stages)
    matrix = aggregate_cpu(prepared, stages)
    require(matrix.shape == tuple(expected["shape"]) and matrix.nnz == expected["nnz"],
            f"Unexpected CPU shape/nnz: {patch}")
    completed = perf_counter_ns()
    hashes = cpu_hash(matrix) if verify else None
    del matrix, prepared
    released = perf_counter_ns()
    require(not verify or hashes == expected["cpu_hash"], f"CPU hash differs: {patch}")
    mem = psutil.Process().memory_info()
    return dict(patch=patch, pid=os.getpid(), start_ns=started, csr_completed_ns=completed,
                release_ns=released, worker_scope_ns=completed-started,
                diagnostic_hash=hashes, worker_lifetime_peak_wset_bytes=getattr(mem, "peak_wset", None),
                stages_ns=stages)


def wait_batch(results, parent):
    peak_total, peak_workers, min_free = 0, 0, psutil.virtual_memory().available
    peak_worker = {}
    while True:
        available = psutil.virtual_memory().available
        min_free = min(min_free, available)
        if available < MIN_FREE:
            raise MemoryError("Available RAM fell below 3 GiB during the CPU batch")
        current = {}
        for child in parent.children():
            try:
                current[child.pid] = child.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        for pid, rss in current.items():
            peak_worker[pid] = max(peak_worker.get(pid, 0), rss)
        peak_workers = max(peak_workers, sum(current.values()))
        peak_total = max(peak_total, parent.memory_info().rss + sum(current.values()))
        if all(result.ready() for result in results):
            returned = perf_counter_ns()
            return returned, [r.get() for r in results], peak_total, peak_workers, min_free, peak_worker
        # Fail promptly if a worker raised, even when another patch is still ongoing.
        for r in results:
            if r.ready() and not r.successful():
                r.get()
        sleep(0.1)


def worker_run(count, args, expected, rows, tasks, stage_rows):
    patches = tuple(expected)
    context = mp.get_context("spawn")
    parent = psutil.Process()
    ready = context.Queue()
    setup = perf_counter_ns()
    pool = context.Pool(count, initializer=initialize, initargs=(ready,))
    try:
        workers = [ready.get(timeout=90) for _ in range(count)]
        setup_ns = perf_counter_ns() - setup
        require(all(w["threads"] and all(p["num_threads"] == 1 for p in w["threads"]) for w in workers),
                "CPU worker thread limit was not established")
        for repeat in range(args.repeats + 2):
            verify = repeat in (0, args.repeats + 1)
            mode = "warmup_verify" if repeat == 0 else "postflight_verify" if verify else "measured"
            started = perf_counter_ns()
            results = [pool.apply_async(patch_task, (args.data_root, patch, expected[patch], verify))
                       for patch in patches]
            submitted_ns = perf_counter_ns() - started
            returned, done, rss, worker_rss, free, per_pid = wait_batch(results, parent)
            require(tuple(r["patch"] for r in done) == patches, "CPU batch completion mismatch")
            completion = sorted(r["csr_completed_ns"] for r in done)
            released = max(r["release_ns"] for r in done)
            wall_ns = completion[-1]-started
            rows.append(dict(workers=count, mode=mode, repeat=repeat, count=len(done),
                first_csr_ns=completion[0]-started, makespan_ns=wall_ns, release_makespan_ns=released-started,
                parent_notified_ns=returned-started, dispatch_ns=submitted_ns, pool_setup_ns=setup_ns,
                patches_per_s=len(done)*1e9/wall_ns, active_per_s=sum(v["active"] for v in expected.values())*1e9/wall_ns,
                output_nnz_per_s=sum(v["nnz"] for v in expected.values())*1e9/wall_ns,
                peak_sampled_pool_and_parent_rss_bytes=rss, peak_sampled_workers_rss_bytes=worker_rss,
                min_available_bytes=free))
            for i, r in enumerate(done):
                times = r.pop("stages_ns")
                stage_rows.extend(dict(workers=count, mode=mode, repeat=repeat, patch=r["patch"], stage=k, ns=v)
                                  for k,v in times.items())
                tasks.append(dict(workers=count, mode=mode, repeat=repeat, **r,
                                  submit_order=i, batch_start_ns=started,
                                  worker_sampled_peak_rss_bytes=per_pid.get(r["pid"])))
            print(f"CPU {count} worker(s) {mode} {repeat}: {wall_ns/1e9:.3f}s", flush=True)
        pool.close()
        pool.join()
        return workers
    except BaseException:
        pool.terminate()
        pool.join()
        raise
    finally:
        ready.close()


def run(args):
    require(all(os.environ.get(k) == "1" for k in THREAD_VARS), "Set OMP/OPENBLAS/MKL threads to 1")
    args.output.mkdir(parents=True, exist_ok=False)
    host = read_json(args.host / "host-handoff.json")
    require(host["selection"]["selected_cpu"] == "cpu_legacy", "Wrong CPU baseline")
    expected = {}
    for patch in PATCHES:
        path = args.host / "full" / patch / "validation.json"
        require(digest(path) == host["patches"][patch]["artifacts"]["full"]["validation.json"], "CPU evidence drift")
        proof = read_json(path)
        check = path.parent.parent.parent / "compare" / patch / "validation.json"
        require(digest(check) == host["patches"][patch]["artifacts"]["compare"]["validation.json"], "CSR evidence drift")
        proof_csr = read_json(check)
        inputs = patch_inputs(args.data_root, patch)
        require(inputs == proof["fingerprints"], "Input fingerprint drift")
        require(proof["cpu_hash"] == proof_csr["cpu_hash"], "CPU output digest evidence conflict")
        patch_meta = read_json(args.host / "compare" / patch / "manifest.json")
        expected[patch] = dict(cpu_hash=proof["cpu_hash"], shape=proof_csr["output_fixture_shape"] if
            "output_fixture_shape" in proof_csr else None)
        # The F18 output shares shape, but its support can differ from FP64.
        from .model_inputs import read_csv
        r = next(row for row in read_csv(ROOT / "results/exp011/all/patch_metrics.csv")
                 if row["patch"] == patch and row["gene_mode"] == "full")
        require((int(r["cells"]), int(r["features"])) == (int(patch_meta["patch"] == patch)*int(r["cells"]), 18085),
                "CPU scope differs from Phase 2C")
        expected[patch].update(shape=[int(r["cells"]), int(r["features"])], nnz=int(r["output_nnz"]),
                               active=proof_csr["csr"]["reference_statistics"]["active_contributions"])
    rows, tasks, stage_rows, worker_info, excluded = [], [], [], {}, {}
    env = provenance()
    historic = read_json(args.host/"full"/PATCHES[0]/"manifest.json")["env"]
    require(all(env[k] == historic[k] for k in ("python", "packages", "thread_environment")), "Phase 2C runtime drift")
    try:
        for count in args.workers:
            # Includes a headroom floor plus a conservatively sized per-worker working-set allowance.
            if psutil.virtual_memory().available < MIN_FREE + count*2**30:
                excluded[str(count)] = "Insufficient RAM for 3 GiB floor plus 1 GiB per worker"
                continue
            try:
                worker_info[str(count)] = worker_run(count, args, expected, rows, tasks, stage_rows)
            except MemoryError as exc:
                excluded[str(count)] = str(exc)
    finally:
        if rows:
            write_csv(args.output/"batch.csv", rows)
            write_csv(args.output/"tasks.csv", tasks)
            write_csv(args.output/"stages.csv", stage_rows)
        summary = {str(w): {metric: statistics([r[metric] for r in rows
                    if r["workers"] == w and r["mode"] == "measured"]) for metric in
                    ("makespan_ns", "release_makespan_ns", "first_csr_ns", "patches_per_s", "active_per_s",
                     "peak_sampled_pool_and_parent_rss_bytes")} for w in args.workers
                    if str(w) in worker_info}
        json_file(args.output/"manifest.json", dict(
            created_utc=datetime.now(timezone.utc).isoformat(), env=env, source_sha256=digest(Path(__file__)),
            phase2c_handoff_sha256=digest(args.host/"host-handoff.json"),
            selection=host["selection"], actual_workers=worker_info, excluded=excluded, summary=summary, expected=expected,
            scope="Original H5/geometry to CSR completed and consumed in each worker. Scalar metadata only to parent.",
            prepared_input="Not measured in worker pool; previous serial prepared observations are independent projections.",
            memory="Summed RSS sampled every 100ms, may include shared pages; worker lifetime peak is separate.",
            cache_policy="Unflushed OS file cache; pool startup separate, pool reused per worker count.",
            timing="Starts at dispatch, ends at last CSR; release and parent notification also recorded.",
        ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, nargs="+", choices=(1,2,4), default=(1,2,4))
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 3 or len(set(args.workers)) != len(args.workers):
        parser.error("Use at least 3 repetitions and unique worker counts")
    mp.freeze_support()
    run(args)


if __name__ == "__main__":
    main()
