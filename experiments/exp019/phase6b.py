"""Execute the sealed EXP-019 holdout matrix using the pinned Phase 5 runner."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import subprocess
import traceback

from experiments.exp015.host import prepare_patch

from .cost_model import deterministic_timeline
from .evaluation_protocol import digest, runtime_case, verify_seal
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase5 import PROTOCOL, PRIOR, RAW, REPO, read, run_case, save, verify_prepared
from .phase6a import PHASE5_HASH, csv_rows
from .summarize_development import stable


SEAL = PRIOR / "phase6a"
DEST = RAW / "exp019-phase6b"
HASH_PROTOCOL = "5e7bef306a06b230caf33d5eaaa397f4b86913888a746169541c2ca78daff79c"
HASH_SOURCES = "68fea02cb7eeeea1610fb551fc9122018871475fa93b0b173620a1ec917161c0"


def path_for(out, row):
    return out / row["patch"] / (row["case_id"] + ".json")


def matrix_rows():
    rows = csv_rows(SEAL / "evaluation-matrix.csv")
    return [{k: int(v) if k in {"order", "fraction", "integers", "state_width", "row_entries"} else v
             for k, v in row.items()} for row in rows]


def preflight(root):
    equal(digest(SEAL / "evaluation-protocol.json"), HASH_PROTOCOL, "Expected protocol digest")
    equal(digest(SEAL / "source-manifest.json"), HASH_SOURCES, "Expected source manifest digest")
    equal(digest(PROTOCOL), PHASE5_HASH, "Phase 5 protocol")
    equal(digest(REF), REF_HASH, "Reference")
    equal(platform.python_version(), "3.11.9", "Python")
    equal({k: os.getenv(k) for k in THREADS}, dict.fromkeys(THREADS, "1"), "BLAS threads")
    protocol = verify_seal(SEAL, root)
    rows = matrix_rows()
    equal(list(dict.fromkeys(r["patch"] for r in rows)), protocol["holdouts"], "Patch order")
    equal([r["order"] for r in rows], list(range(1, 163)), "Matrix order")
    equal(len({r["case_id"] for r in rows}), 162, "Unique matrix cases")
    equal(protocol["new_holdout_kernel_runs"], 0, "Prior holdout integration runs")
    return protocol, rows


def check_capacity(record, reserved):
    actual = record["partition"]
    peak = record["peak"]
    for region in ("total", "cache", "accumulator", "staging", "fifo", "io", "control", "pe"):
        equal(actual[region], reserved[region], "Frozen " + region)
        if peak[region] + (84 if region in {"total", "io"} else 0) > reserved[region]:
            raise ValueError(f"Capacity exceeded: {region}")
    if reserved["interface"] != "A":
        for observed, frozen in (("slots", "slots"), ("row", "row"), ("lookup", "lookup"),
                                 ("bitmap_reserve", "bitmap"), ("unused", "unused")):
            equal(actual[observed], reserved[frozen], "Variant " + frozen)
        stats = record["stats"]
        if (stats["peak_slots"] > reserved["slots"] or stats["peak_row_bytes"] > reserved["row"]
                or stats["peak_overlap_bytes"] > reserved["accumulator"]):
            raise ValueError("Capacity exceeded: simultaneous slot and row state")


def initialize(root, initial):
    global ROOT, CONFIG, KNOWN, CAPACITY, WORKLOAD, PREPARED, PATCH, REFERENCES
    ROOT = root
    CONFIG = read(PROTOCOL)
    KNOWN = read(PRIOR / "phase2b/input-fingerprints.json")
    CAPACITY = {(r["interface"], r["memory"]): {k: int(v) if k not in {"memory", "interface"} else v
                for k, v in r.items()} for r in csv_rows(SEAL / "frozen-memory-partitions.csv")}
    WORKLOAD = {r["patch"]: r for r in csv_rows(PRIOR / "phase2b/input-audit.csv")}
    PREPARED, PATCH, REFERENCES = None, None, {}


def run_one(row, out):
    global PREPARED, PATCH, REFERENCES
    path = path_for(out, row)
    path.parent.mkdir(exist_ok=True, parents=True)
    started = datetime.now(timezone.utc).isoformat()
    save(path, dict(status="RUNNING", row=row, started=started))
    try:
        patch = row["patch"]
        workload = WORKLOAD[patch]
        if PATCH != patch:
            PREPARED, PATCH, REFERENCES = None, None, {}
            prepared = prepare_patch(ROOT, patch)
            verify_prepared(prepared, KNOWN[patch])
            w = prepared.work
            equal((w.cell_count, *w.counts.shape, len(w.cells)),
                  tuple(int(workload[k]) for k in ("geometry_cells", "bins", "features", "edges")),
                  "Frozen geometry dimensions")
            PREPARED, PATCH = prepared, patch
        record = run_case(PREPARED, patch, runtime_case(row), REFERENCES, CONFIG)
        check_capacity(record, CAPACITY[row["interface"], row["memory"]])
        equal(record["d"]["raw_contributions"], int(workload["contributions"]), "Raw contribution count")
        equal(record["overflow"], 0, "I11 overflow")
        record["workload"] = {k: int(workload[k]) for k in ("geometry_cells", "bins", "features", "edges", "contributions")}
    except Exception as error:
        text = str(error)
        status = "INFEASIBLE" if "Capacity exceeded" in text or "infeasible" in text.lower() else "FAIL"
        if isinstance(error, (OSError, MemoryError)):
            status = "BLOCKED"
        record = dict(status=status, error=text, traceback=traceback.format_exc())
    save(path, record | dict(row=row, started=started, finished=datetime.now(timezone.utc).isoformat()))
    return row["order"], row["case_id"], record["status"]


def choose_replay(rows, main):
    scopes = ("A", 18, "B0", "M0", 4), ("B", 23, "C3", "M1", 8), ("C", 23, "C3", "M1", 5)
    patches = list(dict.fromkeys(r["patch"] for r in rows))[:2]
    chosen = [r for r in rows if r["patch"] in patches and runtime_case(r)[1:] in scopes]
    for row in rows:
        path = path_for(main, row)
        if not path.is_file():
            continue
        record = read(path)
        stats = record.get("stats", {})
        if record["status"] == "PASS" and (stats.get("spills") or stats.get("row_spill_cells")
                                          or record["d"].get("spill_events")):
            if row not in chosen:
                chosen.append(row)
            break
    return sorted(chosen, key=lambda r: r["order"])


def execute(root, out, rows, initial, workers):
    out.mkdir(parents=True, exist_ok=True)
    pending = [r for r in rows if not path_for(out, r).exists()
               or read(path_for(out, r))["status"] == "RUNNING"]
    plan = iter(pending)
    with ProcessPoolExecutor(max_workers=workers, initializer=initialize, initargs=(root, initial)) as pool:
        active = set()

        def dispatch():
            row = next(plan, None)
            if row is not None:
                active.add(pool.submit(run_one, row, out))

        for _ in range(workers):
            dispatch()
        while active:
            done, active = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                print(*future.result(), flush=True)
                dispatch()


def compare_replay(rows, main, replay, scenario):
    output = []
    for row in rows:
        first = read(path_for(main, row))
        second = read(path_for(replay, row))
        if first["status"] != "PASS" or second["status"] != "PASS":
            output.append(dict(case=row["case_id"], status="BLOCKED", original=first["status"], replay=second["status"]))
            continue
        left, right = stable(first), stable(second)
        for stable_fields, record in ((left, first), (right, second)):
            stable_fields["cache_sha256"] = record["cache_sha256"]
            stable_fields["full_logical_event_ledger"] = record["events"]
            stable_fields["fixed_host_model"] = deterministic_timeline(record, scenario)
        diffs = [key for key in left if left[key] != right[key]]
        output.append(dict(case=row["case_id"], status="FAIL" if diffs else "PASS", differing_fields=diffs,
                           input_packet_sha256=second["packet_sha256"], last_sha256=second["last_sha256"],
                           csr=second["hashes"], output_sha256=second["output_sha256"]))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 9))
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(DEST.resolve()):
        parser.error("Use results/tmp/exp019-phase6b")
    protocol, rows = preflight(args.data_root)
    args.output.mkdir(parents=True, exist_ok=True)
    git = ["git", "-c", f"safe.directory={REPO.as_posix()}"]
    identity = dict(protocol=HASH_PROTOCOL, sources=HASH_SOURCES, phase5=PHASE5_HASH, reference=REF_HASH,
                    head=subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip(),
                    runner=digest(Path(__file__)), matrix=digest(SEAL / "evaluation-matrix.csv"),
                    input_files={p: v["files"] for p, v in protocol["input_fingerprints"].items()})
    manifest = args.output / "seal-verification.json"
    if manifest.exists():
        equal(read(manifest), identity, "Resume identity")
    else:
        save(manifest, identity)
    main_dir = args.output / "main"
    if args.replay:
        rows = choose_replay(rows, main_dir)
        execute(args.data_root, args.output / "replay", rows, identity, min(args.workers, 3))
        results = compare_replay(rows, main_dir, args.output / "replay", protocol["model"]["scenarios"]["nominal"])
        save(args.output / "reproducibility.json", results)
    else:
        execute(args.data_root, main_dir, rows, identity, args.workers)


if __name__ == "__main__":
    main()
