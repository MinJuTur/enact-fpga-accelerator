"""Run the gated, resumable EXP-013 patch_3_2 support and value matrix."""
import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Case, Profile, settings, write_json
from experiments.exp012.phase5 import audit_patch
from experiments.exp012.phase7 import differences, without_timing
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, input_signatures, patch_inputs
from experiments.exp012.whole_cell import WholeCell, simulate
from experiments.exp012.workload import load_assignment_c, schedule

from .grouping import POLICIES, Footprint, Plan, Prepared, build_plan
from .model import bin_runs, breakdown, choose, compile_groups, estimate, execute, validate

PATCH = "patch_3_2"
EVIDENCE = Path("results/exp012/evidence/phase4")
CONTROLS = ("row", "tile32")
BASIC = ("cell_cached", "fixed2", "adaptive", *CONTROLS, *POLICIES[2:-1])


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_baseline(record, audit, budget):
    result, checked = record["result"], record["validation"]
    checked["statistics_match"] = result["arithmetic_statistics"] == checked["reference_statistics"]
    checked["matches_exp011_float64_nnz"] = (
        checked["output_nnz"] == audit["full_metrics"]["expected_float64_output_nnz"])
    checked["passed"] &= checked["statistics_match"] and checked["matches_exp011_float64_nnz"]
    case_id, worker, expected = (15, 3, 62333446) if budget == 64 else (25, 7, 62246364)
    stored = EVIDENCE/f"workers/core-{worker}/case-{case_id:03d}.json"
    old = read(stored)
    signature = result["input"].copy()
    signature["schedule_sha256"] = {k: signature["schedule_sha256"][k] for k in ("permutation", "last")}
    comparison = {k: result[k] for k in old["result"]}
    diffs = differences(old["result"], without_timing(comparison), "/result")
    diffs += differences(old["input"], signature, "/input")
    diffs += differences(old["validation"], checked, "/validation")
    diffs += differences(old["configuration"], record["configuration"]["scenario"], "/configuration")
    record["baseline_check"] = dict(passed=not diffs and result["kernel_dram_total_bytes"] == expected,
                                    differences=diffs, expected_kernel_dram=expected,
                                    reference=stored.as_posix(), reference_sha256=digest(stored))


class MeasuredFootprint(Footprint):
    def required(self, group):
        value = super().required(group)
        if self.rejections is not None and value > self.limit:
            self.rejections.add(tuple(sorted(group)))
        return value


def distribution(values):
    if not values:
        return {}
    return dict(zip(("min", "p50", "p90", "max", "mean"),
                    [*map(float, np.percentile(values, [0, 50, 90, 100])),
                     float(np.mean(values))]))


def x_diagnostics(prepared, footprint, config, order, result, plan=None, compiled=None):
    work = prepared.work
    if compiled is None:
        batches = [order.order]
    else:
        batches = compiled[0]
    shadow = WholeCell(work, order, settings(Case("phase3", "temp",
                       budget=config.capacity.total//1024, arithmetic=config.arithmetic,
                       cache="0" if not config.capacity.cache else "1/4")))
    last_groups, cross_shared, cross_reads = {}, 0, 0
    coalesced, coalesced_bytes = 0, 0
    contributions = []
    for index, batch in enumerate(batches):
        runs = (bin_runs(work, batch) if compiled is not None else
                ((int(work.bins[e]), [e]) for e in batch))
        group_contributions = 0
        for b, edges in runs:
            active = sum(bool(footprint.active[e]) for e in edges)
            n = int(prepared.sizes[b])
            group_contributions += active * n
            cached_or_staged = b in shadow.cache or shadow.staged == b
            shadow.input_row(b, n, bool(active))
            if not active:
                continue
            if b in last_groups and last_groups[b] != index:
                cross_shared += 1
                cross_reads += not cached_or_staged
            last_groups[b] = index
            coalesced += active - 1
            coalesced_bytes += (active - 1)*(16 + config.layout.x_bytes*n)
        if compiled is not None:
            contributions.append(group_contributions)
    if compiled is not None:
        # Keep the grouped traversal and cache policy, dispatch each edge separately.
        uncoalesced = WholeCell(work, order, shadow.config)
        for e in order.order:
            b = int(work.bins[e])
            uncoalesced.input_row(b, int(prepared.sizes[b]), bool(footprint.active[e]))
        savings = {name: uncoalesced.ledger.size(event) - shadow.ledger.size(event)
                   for name, event in (("x_payload", "input_read"), ("x_pointer", "x_pointer_read"))}
    else:
        savings = {}
    for event in ("input_read", "x_pointer_read", "cache_hit", "adjacent_hit"):
        if asdict(shadow.ledger.events[event]) != result["events"].get(
                event, dict(count=0, entries=0, payload=0, metadata=0)):
            raise AssertionError(f"X diagnostic replay mismatch: {event}")
    diag = dict(cross_group_bin_visits=cross_shared, cross_group_dram_rereads=cross_reads,
                coalesced_active_dispatches=coalesced, coalesced_cold_byte_upper_bound=coalesced_bytes,
                within_group_dram_bytes_removed=savings)
    if plan and plan.groups:
        spans = [g[-1]-g[0]+1 == len(g) for g in plan.groups]
        bounds = [footprint.required(g) for g in plan.groups]
        diag.update(groups=len(plan.groups), group_sizes=dict(Counter(map(len, plan.groups))),
                    grouped_cells=sum(len(g) for g in plan.groups if len(g) > 1),
                    singleton_groups=sum(len(g) == 1 for g in plan.groups),
                    contiguous_groups=sum(spans), noncontiguous_groups=len(spans)-sum(spans),
                    active_group_contributions=distribution(contributions), group_bounds=distribution(bounds),
                    max_bound_minus_accumulator_peak=max(bounds)-result["peak"]["accumulator"])
    return diag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume-baseline-schema-repair", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    profile = Profile()

    def progress(message):
        line = f"{now()} {message}"
        print(line, flush=True)
        with (args.output/"progress.log").open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def persist(name, record):
        path = args.output/name
        temp = path.with_suffix(path.suffix+".pending")
        write_json(temp, record)
        temp.replace(path)

    with threadpool_limits(limits=1):
        meta = provenance()
        meta["exp013_sources"] = {p.as_posix(): digest(p) for p in sorted(Path("experiments/exp013").glob("*"))
                                  if p.is_file() and p.name != "phase3_report.py"}
        with profile.stage(PATCH, "fingerprint"):
            fingerprints = patch_inputs(args.data_root, PATCH)
        manifest = dict(patch=PATCH, provenance=meta, fingerprints=fingerprints, rss_interval_seconds=.05,
                        command=["python", "-B", "-m", "experiments.exp013.phase3", "--data-root",
                                 "<human_colorectal>", "--output", args.output.as_posix()])
        manifest_path = args.output/"manifest.json"
        if manifest_path.exists():
            old = read(manifest_path)
            for key in ("git_head", "exp013_sources", "source_hashes", "packages"):
                previous, current = old["provenance"][key], meta[key]
                if args.resume_baseline_schema_repair and key == "exp013_sources":
                    driver = "experiments/exp013/phase3.py"
                    previous = {k: v for k, v in previous.items() if k != driver}
                    current = {k: v for k, v in current.items() if k != driver}
                if previous != current:
                    raise ValueError(f"Checkpoint manifest differs at {key}")
            if old["fingerprints"] != fingerprints:
                raise ValueError("Checkpoint inputs differ")
            if args.resume_baseline_schema_repair:
                manifest["resume_note"] = ("Baseline comparison schema repair and identical datapath reuse. "
                                           "Phase 1/2 model source and input fingerprints match.")
                persist("manifest-resume.json", manifest)
        else:
            persist("manifest.json", manifest)
        progress("LOAD patch_3_2")
        with profile.stage(PATCH, "load_assignment_c"):
            works, xy = load_assignment_c(SimpleNamespace(data_root=args.data_root, patch=PATCH))
        with profile.stage(PATCH, "prepare_topology_and_audit"):
            prepared = Prepared(works["all"], xy)
            assert prepared.work.counts.shape[1] == 18085
            audit = audit_patch(PATCH, works)
            audit["full_metrics"] = compare_exp011(prepared.work, PATCH, "all", prepared.signatures)
            del works
            controls = {key: schedule(prepared.work, xy=xy, mode=key) for key in CONTROLS}
        runs = {}
        for arithmetic in ("support", "value"):
            config64 = settings(Case("phase3", "direct", "cell_cached", 64, arithmetic=arithmetic))
            with profile.stage(arithmetic, "prepare_footprint"):
                footprint = MeasuredFootprint(prepared, config64)
                footprint.rejections = None
            reference = None
            for budget in (64, 512):
                config = settings(Case("phase3", "direct", "cell_cached", budget, arithmetic=arithmetic))
                label = f"{arithmetic}-{budget}"
                if arithmetic == "support":
                    policies = BASIC
                else:
                    # Fix the value subset from the already recorded support comparison.
                    candidates = [runs["support", budget, p] for p in POLICIES[1:-1]]
                    live = [r for r in candidates if r["result"]["status"] == "ok"
                            and r["configuration"]["selected_policy"] != "cell_cached"]
                    best = min(live, key=lambda r: r["result"]["kernel_dram_total_bytes"]) if live else None
                    policies = ["cell_cached", "adaptive"]
                    if best:
                        policies.append(best["configuration"]["policy"])
                base_prediction = None
                for policy in policies:
                    identity = f"{label}-{policy}"
                    path = args.output/f"case-{identity}.json"
                    if path.exists():
                        record = read(path)
                        if not record.get("baseline_check", {"passed": True})["passed"]:
                            missing = {d["field"] for d in record["baseline_check"]["differences"]}
                            if not args.resume_baseline_schema_repair or missing != {
                                    "/validation/statistics_match", "/validation/matches_exp011_float64_nnz"}:
                                raise ValueError(f"Cannot resume mismatching baseline {identity}")
                            check_baseline(record, audit, budget)
                            if not record["baseline_check"]["passed"]:
                                raise ValueError(f"Baseline still mismatches after schema repair {identity}")
                            persist(f"repaired-{identity}.json", record)
                        if record["result"]["status"] != "infeasible" and not record.get("validation", {}).get("passed"):
                            raise ValueError(f"Cannot resume failed checkpoint {identity}")
                        runs[arithmetic, budget, policy] = record
                        progress(f"REUSE {identity}")
                        continue
                    started = now()
                    tick, profile_start = perf_counter(), len(profile.rows)
                    progress(f"START {identity}")
                    try:
                        if policy not in CONTROLS and base_prediction is None:
                            with profile.stage(identity, "baseline_cost_prediction"):
                                base_prediction = estimate(prepared, footprint, config, Plan("cell_cached", (), True))
                        plan, compiled, prediction, rejected = None, None, None, None
                        if policy in CONTROLS:
                            scenario = settings(Case("phase3", "temp", policy, budget, arithmetic=arithmetic))
                            order = controls[policy]
                        else:
                            scenario = config
                            footprint.limit = config.capacity.accumulator
                            footprint.rejections = set()
                            if policy == "adaptive":
                                with profile.stage(identity, "adaptive_search_and_prediction"):
                                    plan, compiled, prediction = choose(prepared, footprint, config, policy,
                                                                         baseline=base_prediction)
                            else:
                                with profile.stage(identity, "group_search"):
                                    plan = build_plan(prepared, footprint, policy, footprint.limit)
                                with profile.stage(identity, "cost_prediction"):
                                    compiled = compile_groups(prepared, plan) if plan and plan.groups else None
                                    prediction = (estimate(prepared, footprint, config, plan, compiled)
                                                  if compiled else base_prediction if plan else None)
                            rejected = len(footprint.rejections)
                            footprint.rejections = None
                            order = compiled[1] if compiled else prepared.baseline
                        if reference is None:
                            with profile.stage(identity, "independent_csr"):
                                reference = independent_csr(prepared.work, prepared.canonical, "F18", arithmetic)
                        cfg = dict(policy=policy, budget_kib=budget, arithmetic=arithmetic, lookahead=32,
                                   max_group=16, scenario=asdict(scenario), cache_pct=0 if policy in CONTROLS else 25,
                                   selected_policy=policy if policy in CONTROLS else plan.policy if plan else None,
                                   output_path=(scenario.finalization if not compiled else
                                                "group_ordered" if plan.ordered else "group_temp_then_csr")
                                   if plan or policy in CONTROLS else None)
                        prior = next((other for (a, b, p), other in runs.items()
                                      if a == arithmetic and b == budget and policy not in CONTROLS
                                      and plan and other["configuration"]["selected_policy"] == plan.policy
                                      and other.get("validation", {}).get("passed")), None)
                        with profile.stage(identity, "reuse_datapath" if prior else "simulate"):
                            if prior:
                                result = prior["result"]
                            elif policy in CONTROLS:
                                result = simulate(prepared.work, order, scenario)
                                result.update(input=input_signatures(prepared.work, order),
                                              breakdown=breakdown(result["events"]))
                            elif plan is None:
                                result = dict(status="infeasible", reason="spill_free_group_bound")
                            else:
                                result = execute(prepared, plan, footprint, config, compiled)
                        record = dict(configuration=cfg, result=result, prediction=prediction,
                                      bound_rejected_candidate_groups=rejected,
                                      patch_fallback=bool(plan and not plan.groups and policy != "cell_cached"),
                                      fallback_reason=(prediction.get("fallback_reason") if policy == "adaptive" else
                                                       "all_singletons" if plan and not plan.groups
                                                       and policy != "cell_cached" else None))
                        if result["status"] == "ok":
                            with profile.stage(identity, "validate"):
                                if prior:
                                    record["validation"] = prior["validation"]
                                    record["reused_datapath_from"] = prior["configuration"]["policy"]
                                else:
                                    record["validation"] = validate(prepared, scenario, result, reference=reference)
                                    del result["csr"]
                                if sum(result["breakdown"].values()) != result["kernel_dram_total_bytes"]:
                                    raise AssertionError("Kernel breakdown does not balance")
                                if int(result["events"]["schedule_read"]["count"]) != len(prepared.work.bins):
                                    raise AssertionError("Edge contribution schedule count differs")
                                if result["events"]["input_read"]["count"] != result["events"]["x_pointer_read"]["count"]:
                                    raise AssertionError("Unpaired X payload and pointer reads")
                                schedule(prepared.work, order.order)
                                record["validated_raw_contributions"] = prepared.signatures["raw_contributions"]
                            if policy == "cell_cached" and arithmetic == "support":
                                check_baseline(record, audit, budget)
                            if policy == "cell_cached" and arithmetic == "value" and record["validation"]["output_nnz"] != 3836572:
                                record["validation"]["passed"] = False
                            with profile.stage(identity, "x_and_group_diagnostics"):
                                record["grouping"] = (prior["grouping"] if prior else
                                    x_diagnostics(prepared, footprint, scenario, order, result, plan, compiled))
                        record.update(started_utc=started, ended_utc=now(), seconds=perf_counter()-tick,
                                      profile=profile.rows[profile_start:])
                        persist(path.name, record)
                        runs[arithmetic, budget, policy] = record
                        progress(f"END {identity} {result['status']} DRAM={result.get('kernel_dram_total_bytes')} "
                                 f"seconds={record['seconds']:.2f}")
                        if (result["status"] == "ok" and not record["validation"]["passed"]
                                or policy in ("cell_cached", *CONTROLS) and result["status"] != "ok"
                                or not record.get("baseline_check", {"passed": True})["passed"]):
                            raise ValueError(f"Validation gate failed for {identity}")
                    except Exception as exc:
                        progress(f"FAILED {identity} {type(exc).__name__}: {exc}")
                        persist(f"failure-{identity}-{len(list(args.output.glob('failure-*')))+1}.json",
                                dict(case=identity, type=type(exc).__name__, ended_utc=now(), profile=profile.rows))
                        raise
        persist("input-audit.json", audit)
        persist(f"runtime-{len(list(args.output.glob('runtime-*')))+1}.json", profile.rows)
        progress(f"COMPLETE cases={len(runs)}")


if __name__ == "__main__":
    main()
