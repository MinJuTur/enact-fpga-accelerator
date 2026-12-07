"""Publish and verify Phase 6-A evidence without running holdout kernels."""
import argparse
from collections import Counter
from copy import deepcopy
from pathlib import Path
import platform
import subprocess

from experiments.exp010.validation import fingerprint

from .cost_model import CONFIG, sequence
from .evaluation_protocol import POLICIES, digest, matrix, reservations, verify_seal
from .heldout_selection import RULE, choose, usage
from .phase1b import REF, REF_HASH, equal
from .phase5 import PRIOR, PROTOCOL, RAW, REPO, SOURCE, case_id, cases, patch_inputs, read, save, saved_phase4
from .phase6a_trace import AUDITS
from .phase6a_validation import PATCH, extension_cases
from .summarize_development import replay_rows, write_csv


PHASE5_HASH = "a1831a4941421558ed438a7c3529f88c57ac9c64df0e4785db4a845da00da83d"
WORKLOAD = REPO / "results/exp011/all/patch_metrics.csv"
BASE = RAW / "exp019-phase5"


def csv_rows(path):
    import csv
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def prior_checks():
    phase5 = read(PRIOR / "phase5/manifest.json")
    equal(digest(PROTOCOL), PHASE5_HASH, "Phase 5 protocol")
    equal(digest(REF), REF_HASH, "Local reference")
    for name, expected in (phase5["sources"] | phase5["report_sources"]).items():
        equal(digest(SOURCE / name), expected, f"Phase 5 source: {name}")
    for phase, expected in phase5["preserved_manifest_sha256"].items():
        equal(digest(PRIOR / phase / "manifest.json"), expected, f"Archived manifest: {phase}")
    equal(saved_phase4(), phase5["phase4_checkpoints"], "Phase 4 checkpoint hashes")
    main = BASE / "development-v2"
    observed = csv_rows(PRIOR / "phase5/candidate-matrix.csv")
    equal(len(observed), 120, "Phase 5 matrix size")
    for row in observed:
        record = read(main / row["patch"] / (row["case"] + ".json"))
        equal((row["status"], record["status"], record["output_sha256"]),
              ("PASS", "PASS", row["output_sha256"]), row["case"])
    replay = replay_rows(main, BASE / "replay", read(PROTOCOL))
    equal([r["status"] for r in replay], ["PASS"] * 4, "Phase 5 representative replays")
    return dict(counts=dict(Counter(row["evidence"] for row in observed)), replay=replay,
                raw_checkpoint_sha256={f'{r["patch"]}/{r["case"]}':
                                       digest(main / r["patch"] / (r["case"] + ".json")) for r in observed})


def frozen_sources():
    directories = [REPO / "src", *(REPO / "experiments" / ("exp%03d" % n) for n in range(10, 16))]
    files = [p for directory in directories for p in directory.glob("*.py") if not p.name.startswith("test_")]
    files.extend(p for p in SOURCE.glob("*.py") if not p.name.startswith(("test_", "summarize_", "plot_")))
    files.extend((CONFIG, PROTOCOL, WORKLOAD, REPO / "experiments/exp013/selection.json",
                  REPO / "results/exp011/all/selection.json", REPO / "results/exp011/all/patch_manifest.csv",
                  REPO / "results/exp015/final/frozen-evaluation.json",
                  PRIOR / "phase2b/input-fingerprints.json", PRIOR / "phase5/manifest.json",
                  SOURCE / "phase2a_protocol.json"))
    return {p.relative_to(REPO).as_posix(): digest(p) for p in sorted(set(files))}


def variant_evidence(raw):
    cfg = read(PROTOCOL)
    extension = set(extension_cases())
    for case in [*cases(cfg), *sorted(extension)]:
        group, policy, f, fmt, memory, width = case
        if group not in {"B", "C", "C-wide"}:
            continue
        patches = [PATCH] if case in extension else cfg["patches"]
        for patch in patches:
            origin = raw / "variants" if case in extension else BASE / "development-v2"
            path = origin / patch / (case_id(case) + ".json")
            record = read(path)
            flavor = "control" if (fmt, memory) == ("B0", "M1") else "baseline"
            baseline = read(BASE / "development-v2" / patch /
                            (case_id((flavor, policy, f, fmt, memory, width)) + ".json"))
            if record["status"] != "PASS" or record["overflow"] != 0 or record["bounded_peak"] > 65536:
                raise ValueError(f"Invalid variant evidence: {path.name}")
            for key in ("hashes", "packet_sha256", "last_sha256", "output_sha256"):
                equal(record[key], baseline[key], f"{patch}/{path.name} {key}")
            yield dict(patch=patch, variant=group, interface=policy, fraction=f, format=fmt,
                       memory=memory, width=width, status=record["status"],
                       evidence="new extension" if case in extension else "Phase 5 retained",
                       peak=record["bounded_peak"], kernel_expanded=record["d"]["kernel_bytes"] + record["d"]["map_lookup_bytes"],
                       lookup_reset=record["stats"]["lookup_reset_bytes"], key_spills=record["stats"]["spills"],
                       row_fallbacks=record["stats"]["row_spill_cells"], output_sha256=record["output_sha256"],
                       record_sha256=digest(path))


def access_evidence(raw):
    traces = raw / "trace"
    records = read(traces / "fixtures.json")
    records.extend(read(traces / ("-".join(map(str, case)) + ".json")) for case in AUDITS)
    result = []
    for r in records:
        key = dict(patch=r["patch"] or "synthetic forced spill", interface=r["policy"],
                   fraction=r["f"], width=r["width"], request_order_sha256=r["ordered_sha256"])
        for kind, row in r["traffic"].items():
            result.append(key | dict(space="DRAM-region", access=kind, **row, offsets=r["examples"][kind]))
        for kind, (actual, ledger) in r["reconciled"].items():
            result.append(key | dict(space="DRAM-reconciliation", access=kind, logical_bytes=actual,
                                     expected_ledger_bytes=ledger, status="PASS"))
        for kind, count in r["sram_logical_directions"].items():
            if r["policy"] in {"B", "C"}:
                result.append(key | dict(space="SRAM-logical", access=kind, logical_bytes=count if kind.endswith("_bytes")
                                         else None, operation_count=count if kind.endswith("_ops") else None))
        if r["policy"] in {"B", "C"}:
            for kind, field in (("slot_install", "allocations"), ("spill_victim_state_read", "spills")):
                result.append(key | dict(space="SRAM-logical", access=kind, operation_count=r["stats"][field]))
    return result


def uncertainty(cfg):
    benches = {p: read(BASE / "host" / (p + ".json")) for p in cfg["patches"]}
    out = []
    for f, width in ((18, 4), (23, 8)):
        records = [read(BASE / "development-v2" / p /
                        (case_id(("baseline", "A", f, "B0", "M0", width)) + ".json")) for p in cfg["patches"]]
        nominal = cfg["scenarios"]["nominal"]
        for measure in ("min_ns", "median_ns", "max_ns"):
            inputs = deepcopy(benches)
            for bench in inputs.values():
                for group in bench["encoder"].values():
                    group["packet"]["median_ns"] = group["packet"][measure]
                decoder = bench["decoder"][f"AC-{f}-{width}"]
                decoder["median_ns"] = decoder[measure]
            result = sequence(records, nominal, inputs, "prepared")
            out.append(dict(fraction=f, width=width, analysis="independent Host stage envelope",
                            level=measure, makespan_ns=result["makespan_ns"]))
        if f == 23:
            for rate in (1, 0.75, 0.5, 0.25, 0.125):
                trial = nominal.copy()
                trial[3] = rate
                result = sequence(records, trial, benches, "prepared")
                out.append(dict(fraction=f, width=width, analysis="F23 issue and accumulator rate",
                                level=rate, makespan_ns=result["makespan_ns"]))
    return out


def settings(cfg):
    return dict(
        contract="G0-D0 full 18085; B3 cell order; whole-row LRU; Route B packet-backed decoder; independent ties-to-even PE, unity bypass, saturation and sticky overflow; canonical CSR",
        variants=POLICIES, total_sram=65536, older_baseline="Phase 5 historical comparator; no repeated holdout baseline cohort",
        host=dict(boundaries=["prepared", "raw"], warm_cache="OS cache not flushed, report warm filesystem state",
                  prepared_repeats=[1, 5], raw_repeats=[1, 2], repeats_format="[warmups, measured]",
                  workers=1, threads=dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), 1),
                  order="frozen patch sequence; common preparation once per repeat; F18 then F23, B0 then C3",
                  excluded="oracle, hashing, trace instrumentation, independent last verification, reporting",
                  cpu="SciPy FP64 W@X including canonicalization; raw includes H5/geometry/G0-D0",
                  parallel_cpu="optional raw 1/2/4 spawn batches using EXP-015 method, one warmup and three measured batches per worker count, end-to-end wall makespan; serial raw comparisons use the primary contract",
                  prepared_parallel="deferred; no raw startup or serialization included as prepared proxy",
                  integer_cpu="optional same-semantics diagnostic, oracle validation excluded from timing"),
        model=dict(scenarios=cfg["scenarios"], axes=cfg["scenario_columns"], scene_source=CONFIG.relative_to(REPO).as_posix(),
                   engine="EXP-015 shared DMA, PCIe and DRAM; one downstream-priority nonpreemptive kernel, finite 1-slot buffers",
                   buffer_bytes="max input + max output per candidate, each pool has at most one resident input and output",
                   rates="Phase 5 additive controls: 1 ns/control operation, 8 B/ns nominal SRAM reset and row data; sorting 1 ns/estimated comparison",
                   f23_rate_grid=[1, 0.75, 0.5, 0.25, 0.125], f23_packed_penalty_ns_per_output=[0, 1, 4],
                   bandwidth_break_even_GBps=[1, 2, 4, 8, 16, 32], use="logical expanded DRAM; physical address estimates conditional and reported separately"),
        correctness=dict(oracle="full arrays indptr indices A overflow; reuse and cross-check Phase 2-B fingerprints",
                         same_f_equality=True, duplicate_missing_residual_overflow=0, capacity="fixed region reservation and conservative live including 84 B ingress",
                         application="C1-C3 technically eligible; independent C4 BLOCKED; C4-required application decision deferred"),
        decision=dict(primary_metric="prepared nominal whole frozen sequence makespan", secondary="raw, first completion, throughput, actual payload, expanded DRAM, SRAM, host, implementation and Pareto",
                      host_equivalence="overlap of model intervals using independent per-stage observed min/max; deterministic envelope, no confidence interpretation",
                      rate_uncertainty="ordering that flips within fixed scenarios stays conditional; only compare eligible like-precision candidates for interface effect",
                      failure="retain capacity or correctness failure separately; never silently omit or remove budget; no timing rank when required patches missing",
                      revision="retain prior protocol, change reason, affected candidates, new hashes and rerun all affected paired conditions; no holdout driven tuning"),
        execution=dict(planned_per_patch=dict(primary=12, storage_sensitivity=6, partition_control=9),
                       priorities=["primary", "storage_sensitivity", "partition_control"],
                       checkpoints="atomic per patch and case; verify seal and hashes before reuse; retain raw distinct from immutable archive; sweep from the one functional ledger",
                       replay="separate process: first two frozen patches covering A/F18/B0, B/F23/C3/8B, C/F23/C3/5B; if available include first frozen condition with observed spill; compare input/cache/last/CSR/ledger/event at fixed Host",
                       totals="absolute bytes sum then weighted percentage; per-patch details; max live; event engine sequence over frozen patches; never conflate serial medians with batch makespan"))


def freeze(root, raw, out):
    if out.exists():
        raise ValueError("Use a fresh protocol destination")
    evidence = prior_checks()
    cfg = read(PROTOCOL)
    archive = read(PRIOR / "phase2b/input-fingerprints.json")
    history = usage([r for r in csv_rows(WORKLOAD) if r["gene_mode"] == "full"])
    selected = choose([r for r in history if r["eligible"]])
    ids = [r["patch"] for r in selected]
    historical = {r["patch"]: r for r in csv_rows(REPO / "results/exp011/all/patch_manifest.csv")}
    h5 = fingerprint({"h5": root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    identities = {}
    for patch in ids:
        files = patch_inputs(root, patch, h5)
        equal(files, archive[patch]["files"], patch)
        for role in ("bins", "cells", "lookup", "reference"):
            equal(files[role], historical[patch][role + "_sha256"], f"EXP-011 {patch}/{role}")
        identities[patch] = {k: archive[patch][k] for k in ("files", "x", "g0_edges", "g0_weights", "h5_positions")}
    variants = list(variant_evidence(raw))
    equal(sum(r["evidence"] == "new extension" for r in variants), 16, "New development extension count")
    accesses = access_evidence(raw)
    coverage = [
        ("external A state", "synthetic all widths", "model init/copy/RMW/drain offsets", "real development dense path not traced"),
        ("B/C key spill", "forced fixture and C patch_5_5 F23", "point request order, raw payload, read/clear", "allocator base, banks and bursts unknown"),
        ("C row fallback", "forced fixture and patch_5_5 F23 5B/8B", "init, individual copy/write, full scan", "16 B metadata physical address unknown"),
        ("B key stream", "fixtures and patch_3_5 F23/5B", "record offsets 64+n*stride, header, DMA logical span", "actual issued bursts unknown"),
        ("SRAM lookup and slots", "B/C observed operations", "directional logical counters and install/victim operations", "bank/port allocation, conflict and A full SRAM trace unknown"),
        ("X and map", "Phase 5 retained", "existing EXP-014 packet offsets and scoped estimates", "no combined whole-kernel DRAM or SRAM metric"),
    ]
    out.mkdir(parents=True)
    table = list(matrix(ids, cfg["scenarios"]))
    for name, rows in (
        ("patch-usage-history", history), ("heldout-eligibility", history), ("heldout-selection", selected),
        ("evaluation-matrix", [dict(order=i, **r) for i, r in enumerate(table, 1)]),
        ("frozen-candidate-matrix", [r for r in matrix(["template"], cfg["scenarios"]) if r["role"] == "primary"]),
        ("frozen-memory-partitions", list(reservations())), ("variant-validation", variants),
        ("cost-audit", accesses), ("host-uncertainty", uncertainty(cfg)),
        ("physical-access-coverage", [dict(region=r, scope=s, covered=c, remaining=m) for r, s, c, m in coverage]),
        ("model-scenarios", [dict(scenario=k, **dict(zip(cfg["scenario_columns"], v, strict=True)))
                             for k, v in cfg["scenarios"].items()]),
    ):
        write_csv(out / (name + ".csv"), rows)
    for name, record in (("heldout-input-fingerprints", identities), ("source-manifest", frozen_sources()),
                         ("device-rates", read(CONFIG)["scenarios"]["nominal"]), ("phase5-evidence", evidence)):
        save(out / (name + ".json"), record)
    seals = {name: digest(out / name) for name in ("evaluation-matrix.csv", "frozen-memory-partitions.csv",
             "heldout-selection.csv", "heldout-input-fingerprints.json", "device-rates.json", "model-scenarios.csv")}
    protocol = settings(cfg) | dict(schema=1, phase="6-B planned", rule=RULE, holdouts=ids,
        development=cfg["patches"], input_fingerprints=identities, artifact_sha256=seals,
        historical_evaluation=read(REPO / "results/exp015/final/frozen-evaluation.json")["held_out"],
        source_manifest_sha256=digest(out / "source-manifest.json"), new_holdout_kernel_runs=0,
        expected_counts=dict(Counter(r["role"] for r in table)), width_primary={18: 4, 23: 8})
    save(out / "evaluation-protocol.json", protocol)
    for name in ("source-manifest", "evaluation-protocol"):
        (out / (name + ".sha256")).write_text(f"{digest(out / (name + '.json'))}  {name}.json\n", encoding="ascii")
    verify_seal(out)
    git = ["git", "-c", f"safe.directory={REPO.as_posix()}"]
    save(out / "manifest.json", dict(protocol=digest(out / "evaluation-protocol.json"), ref=REF_HASH,
        phase5_protocol=PHASE5_HASH, python=platform.python_version(),
        git_head=subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip(),
        working_tree=subprocess.check_output(git + ["status", "--short", "--branch"], text=True).splitlines(),
        staged=subprocess.check_output(git + ["diff", "--cached", "--name-only"], text=True).splitlines(),
        raw_evidence={p.relative_to(raw).as_posix(): digest(p) for p in sorted(raw.rglob("*.json"))}))
    print(ids, protocol["expected_counts"], digest(out / "evaluation-protocol.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=RAW / "exp019-phase6a")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="Verify sealed files and source input SHA only")
    args = parser.parse_args()
    if args.verify:
        print(verify_seal(args.output, args.data_root)["holdouts"])
    else:
        freeze(args.data_root, args.evidence, args.output)


if __name__ == "__main__":
    main()
