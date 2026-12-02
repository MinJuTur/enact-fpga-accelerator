"""Checkpointed EXP-013 development-patch matrix with EXP-012 evidence gates."""
import argparse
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
from experiments.exp012.phase7 import compare_case
from experiments.exp012.run import provenance
from experiments.exp012.validation import array_hash, compare_exp011, digest, independent_csr, input_signatures, patch_inputs
from experiments.exp012.whole_cell import simulate
from experiments.exp012.workload import load_assignment_c, schedule

from .grouping import POLICIES, Plan, Prepared, build_plan
from .model import breakdown, choose, compile_groups, estimate, execute, validate
from .phase3 import BASIC, CONTROLS, MeasuredFootprint, read, x_diagnostics

PATCHES = ("patch_5_5", "patch_3_5", "patch_1_2")
BUDGETS = (64, 512)
EVIDENCE = Path("results/exp012/evidence")
CASE_IDS = {
    "patch_5_5": ((17, 19, 22), (23, 25, 28)),
    "patch_3_5": ((4, 6, 9), (10, 12, 15)),
    "patch_1_2": ((30, 32, 35), (36, 38, 41)),
}
REFERENCE_POLICIES = (*CONTROLS, "cell_cached")
MODEL_SOURCES = ("whole_cell.py", "workload.py", "formats.py", "formats.json", "ledger.py", "validation.py")


def complete_support_audit(validation, arithmetic_statistics, expected_nnz):
    """Derive the EXP-012 checks from independently verified statistics and nnz."""
    statistics_match = arithmetic_statistics == validation["reference_statistics"]
    nnz_match = validation["output_nnz"] == expected_nnz
    return validation | dict(statistics_match=statistics_match, matches_exp011_float64_nnz=nnz_match,
                             passed=validation["passed"] and statistics_match and nnz_match)


def compact_signatures(signatures):
    return signatures | {"schedule_sha256": {k: signatures["schedule_sha256"][k]
                                             for k in ("permutation", "last")}}


def validate_result(prepared, scenario, result, reference, audit):
    checked = validate(prepared, scenario, result, reference=reference)
    stats = result.get("arithmetic_statistics")
    active = result.get("fanout_updates", (stats or {}).get("active_contributions"))
    if active != checked["reference_statistics"]["active_contributions"]:
        raise AssertionError("Active contributions differ from independent reference")
    if scenario.arithmetic == "support":
        expected = audit["full_metrics"]["expected_float64_output_nnz"]
        if stats is not None:
            checked = complete_support_audit(checked, stats, expected)
        elif checked["output_nnz"] != expected:
            raise AssertionError("Support nnz differs from EXP-011")
    return checked


def historical_case(patch, budget, policy, evidence):
    n = CASE_IDS[patch][BUDGETS.index(budget)][REFERENCE_POLICIES.index(policy)]
    relative = f"phase5/workers/{patch}-{budget}/case-{n:03}.json"
    path = EVIDENCE/relative
    assert digest(path) == evidence[relative]["sha256"], path
    return path, read(path)


def reuse_control(patch, budget, policy, scenario, prepared, order, reference, audit, evidence, fingerprints):
    path, old = historical_case(patch, budget, policy, evidence)
    audit_path = path.with_name("input-audit.json")
    audit_relative = audit_path.relative_to(EVIDENCE).as_posix()
    old_audit = read(audit_path)
    historical_worker = Path("results/tmp/exp012-phase5-38ef0939/workers")/f"{patch}-{budget}"/"metadata.json"
    if not historical_worker.is_file():
        return None, "historical worker model provenance unavailable"
    historical_sources = read(historical_worker)["source_hashes"]
    hashes = {}
    for name in MODEL_SOURCES:
        source = Path("experiments/exp012")/name
        expected = historical_sources.get(source.as_posix(), {}).get("working_tree_sha256")
        raw = source.read_bytes()
        from hashlib import sha256
        actual = [sha256(raw).hexdigest(), sha256(raw.replace(b"\r\n", b"\n")).hexdigest()]
        if expected not in actual:
            return None, f"model provenance differs at {name}"
        hashes[source.as_posix()] = dict(historical=expected, working_tree=actual[0], lf_normalized=actual[1])
    csr, stats = reference
    historical_validation = old["validation"]
    checks = [
        digest(audit_path) == evidence[audit_relative]["sha256"],
        old["status"] == "ok",
        old_audit["files"]["sha256"] == fingerprints["sha256"],
        old["configuration"] == asdict(scenario),
        old["input"] == input_signatures(prepared.work, order),
        historical_validation["passed"] and historical_validation["statistics_match"]
        and historical_validation["matches_exp011_float64_nnz"],
        historical_validation["reference_statistics"] == stats,
        historical_validation["output_nnz"] == len(csr["indices"])
        == audit["full_metrics"]["expected_float64_output_nnz"],
        historical_validation["sha256"] == dict(indptr=array_hash(csr["indptr"], "<u8"),
                                               indices=array_hash(csr["indices"], "<u4")),
        old["result"]["arithmetic_statistics"] == stats,
    ]
    if not all(checks):
        return None, f"evidence checks failed at {[i for i, ok in enumerate(checks, 1) if not ok]}"
    return dict(result=old["result"] | dict(input=old["input"], breakdown=breakdown(old["result"]["events"])),
                validation=historical_validation,
                reuse=dict(kind="exp012", path=path.as_posix(), sha256=digest(path),
                           audit_path=audit_path.as_posix(), audit_sha256=digest(audit_path),
                           model_provenance=historical_worker.as_posix(),
                           model_provenance_sha256=digest(historical_worker), model_sources=hashes)), None


def checkpoint(path, data):
    temporary = path.with_suffix(".pending")
    write_json(temporary, data)
    temporary.replace(path)


def run_patch(patch, data_root, output):
    profile = Profile()
    output.mkdir(parents=True, exist_ok=True)
    files = read(EVIDENCE/"index.json")["files"]
    evidence = {entry["path"]: entry for entry in files.values()}
    meta = provenance()
    meta["exp013_sources"] = {p.as_posix(): digest(p) for p in sorted(Path("experiments/exp013").glob("*.py"))
                              if p.name != "phase4_report.py"}
    with profile.stage(patch, "fingerprint"):
        fingerprints = patch_inputs(data_root, patch)
    manifest = dict(patch=patch, fingerprints=fingerprints, provenance=meta, rss_interval_seconds=.05,
                    command=["python", "-B", "-m", "experiments.exp013.phase4", "--data-root",
                             "<human_colorectal>", "--output", output.parent.as_posix(), "--patch", patch])
    manifest_path = output/"manifest.json"
    if manifest_path.is_file():
        old = read(manifest_path)
        assert old["patch"] == patch and old["fingerprints"] == fingerprints
        for key in ("git_head", "source_hashes", "exp013_sources", "packages", "thread_environment"):
            assert old["provenance"][key] == meta[key], f"Resume provenance differs at {key}"
    else:
        checkpoint(manifest_path, manifest)
    attempt = len(list(output.glob("attempt-*.json")))+1
    started = datetime.now(timezone.utc).isoformat()

    def log(message):
        line = f"{datetime.now(timezone.utc).isoformat()} {patch} {message}"
        print(line, flush=True)
        with (output/"progress.log").open("a", encoding="utf-8") as stream:
            stream.write(line+"\n")

    case_name = "load"
    try:
        log("LOAD")
        with profile.stage(patch, "load_assignment_c"):
            works, xy = load_assignment_c(SimpleNamespace(data_root=data_root, patch=patch))
        with profile.stage(patch, "prepare_topology_and_audit"):
            prepared = Prepared(works["all"], xy)
            assert prepared.work.counts.shape[1] == 18085
            audit = audit_patch(patch, works)
            audit["full_metrics"] = compare_exp011(prepared.work, patch, "all", prepared.signatures)
            del works
        records = {}
        for arithmetic in ("support", "value"):
            prototype = settings(Case("phase4", "direct", "cell_cached", arithmetic=arithmetic))
            with profile.stage(arithmetic, "prepare_footprint"):
                footprint = MeasuredFootprint(prepared, prototype)
                footprint.rejections = None
            reference = None
            if arithmetic == "support":
                combinations = [(b,p) for b in BUDGETS for p in BASIC]
            else:
                choices = [(records["support", b, p]["result"]["kernel_dram_total_bytes"] -
                            records["support", b, "cell_cached"]["result"]["kernel_dram_total_bytes"], b, p)
                           for b in BUDGETS for p in POLICIES[1:-1]
                           if records["support", b, p]["result"]["status"] == "ok"
                           and records["support", b, p]["configuration"]["selected_policy"] != "cell_cached"]
                if not choices:
                    raise ValueError("No feasible representative group for value validation")
                _, b, p = min(choices)
                combinations = [(b,"cell_cached"), (b,p)]
            base_costs = {}
            for budget, policy in combinations:
                case_name = f"{arithmetic}-{budget}-{policy}"
                path = output/f"case-{case_name}.json"
                if path.exists():
                    record = read(path)
                    if record["result"]["status"] != "infeasible":
                        assert record["validation"]["passed"]
                    records[arithmetic,budget,policy] = record
                    log(f"CHECKPOINT {case_name}")
                    continue
                log(f"START {case_name}")
                tick, start = perf_counter(), len(profile.rows)
                row_started = datetime.now(timezone.utc).isoformat()
                config = settings(Case("phase4", "direct", "cell_cached", budget, arithmetic=arithmetic))
                if reference is None:
                    with profile.stage(arithmetic, "independent_csr"):
                        reference = independent_csr(prepared.work, prepared.canonical, "F18", arithmetic)
                plan = compiled = prediction = rejected = reuse = reuse_denied = None
                if policy in CONTROLS:
                    scenario = settings(Case("phase4", "temp", policy, budget, arithmetic=arithmetic))
                    order = schedule(prepared.work, xy=xy, mode=policy)
                    with profile.stage(case_name, "reuse_audit"):
                        reuse, reuse_denied = reuse_control(patch, budget, policy, scenario, prepared,
                                                           order, reference, audit, evidence, fingerprints)
                else:
                    scenario = config
                    if budget not in base_costs:
                        with profile.stage(case_name, "baseline_prediction"):
                            base_costs[budget] = estimate(prepared, footprint, config, Plan("cell_cached", (), True))
                    base_cost = base_costs[budget]
                    footprint.limit = config.capacity.accumulator
                    footprint.rejections = set()
                    if policy == "adaptive":
                        with profile.stage(case_name, "adaptive_search_and_prediction"):
                            plan, compiled, prediction = choose(prepared, footprint, config, policy, baseline=base_cost)
                    else:
                        with profile.stage(case_name, "group_search"):
                            plan = build_plan(prepared, footprint, policy, footprint.limit)
                        with profile.stage(case_name, "cost_prediction"):
                            compiled = compile_groups(prepared, plan) if plan and plan.groups else None
                            prediction = estimate(prepared, footprint, config, plan, compiled) if compiled else base_cost if plan else None
                    rejected = len(footprint.rejections)
                    footprint.rejections = None
                    order = compiled[1] if compiled else prepared.baseline
                    if plan and not plan.groups and policy != "cell_cached":
                        prior = records[arithmetic,budget,"cell_cached"]
                        prior_path = output/f"case-{arithmetic}-{budget}-cell_cached.json"
                        reuse = dict(result=prior["result"], validation=prior["validation"],
                                     reuse=dict(kind="same_b3", path=prior_path.as_posix(), sha256=digest(prior_path)))
                selected = policy if policy in CONTROLS else plan.policy if plan else None
                configuration = dict(policy=policy, patch=patch, budget_kib=budget, arithmetic=arithmetic,
                                     lookahead=32, max_group=16, cache_pct=0 if policy in CONTROLS else 25,
                                     scenario=asdict(scenario), selected_policy=selected,
                                     output_path=("group_ordered" if plan.ordered else "group_temp_then_csr")
                                     if compiled else scenario.finalization if selected else None)
                row = dict(configuration=configuration, prediction=prediction,
                           bound_rejected_candidate_groups=rejected, patch_fallback=selected == "cell_cached" and policy != selected,
                           fallback_reason=prediction["fallback_reason"] if policy == "adaptive" else
                           "all_singletons" if selected == "cell_cached" and policy != selected else None,
                           reuse_denied=reuse_denied)
                if reuse:
                    row.update(reuse)
                elif selected is None:
                    row["result"] = dict(status="infeasible", reason="spill_free_group_bound")
                else:
                    with profile.stage(case_name, "simulate"):
                        if policy in CONTROLS:
                            result = simulate(prepared.work, order, scenario)
                            if result["status"] == "ok":
                                result.update(input=input_signatures(prepared.work, order),
                                              breakdown=breakdown(result["events"]))
                        else:
                            result = execute(prepared, plan, footprint, config, compiled)
                    row["result"] = result
                    if result["status"] == "ok":
                        with profile.stage(case_name, "validate"):
                            row["validation"] = validate_result(prepared, scenario, result, reference, audit)
                            del result["csr"]
                result = row["result"]
                if result["status"] == "ok":
                    assert row["validation"]["passed"] and not any(result["live"].values())
                    assert result["events"]["schedule_read"]["count"] == len(prepared.work.bins)
                    assert sum(result["breakdown"].values()) == result["kernel_dram_total_bytes"]
                    assert result["peak"]["total"] <= scenario.capacity.total
                    assert result["peak"]["accumulator"] <= scenario.capacity.accumulator
                    row["validated_raw_contributions"] = prepared.signatures["raw_contributions"]
                    if arithmetic == "support" and policy == "cell_cached":
                        old_path, old = historical_case(patch, budget, policy, evidence)
                        compare = dict(status="ok", configuration=asdict(config), validation=row["validation"],
                                       input=compact_signatures(result["input"]), result={k: result[k] for k in old["result"]})
                        diffs = compare_case(old, compare)
                        row["baseline_check"] = dict(passed=not diffs, differences=diffs,
                                                     reference=old_path.as_posix(), reference_sha256=digest(old_path))
                        if diffs:
                            checkpoint(output/f"baseline-mismatch-{budget}.json", row)
                            raise ValueError(f"EXP-012 B3 mismatch at {budget} KiB")
                    with profile.stage(case_name, "x_and_group_diagnostics"):
                        row["grouping"] = (prior["grouping"] if reuse and reuse["reuse"]["kind"] == "same_b3"
                                           else x_diagnostics(prepared, footprint, scenario, order, result, plan, compiled))
                elif policy in REFERENCE_POLICIES or arithmetic == "value":
                    raise ValueError(f"Infeasible reference or representative value: {case_name}")
                row.update(started_utc=row_started, ended_utc=datetime.now(timezone.utc).isoformat(),
                           seconds=perf_counter()-tick, profile=profile.rows[start:])
                checkpoint(path, row)
                records[arithmetic,budget,policy] = row
                log(f"END {case_name} {result['status']} DRAM={result.get('kernel_dram_total_bytes')} "
                    f"reuse={row.get('reuse',{}).get('kind','none')} seconds={row['seconds']:.2f}")
        log(f"COMPLETE records={len(records)}")
    except Exception as exc:
        log(f"FAILED {case_name} {type(exc).__name__}: {exc}")
        checkpoint(output/f"attempt-{attempt:02d}.json",
                   dict(status="failed", stage=case_name, problem=type(exc).__name__, started_utc=started, profile=profile.rows))
        raise
    checkpoint(output/f"attempt-{attempt:02d}.json", dict(status="ok", started_utc=started,
               ended_utc=datetime.now(timezone.utc).isoformat(), input_audit=audit, profile=profile.rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--patch", choices=PATCHES)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        for patch in (args.patch,) if args.patch else PATCHES:
            run_patch(patch, args.data_root, args.output/patch)


if __name__ == "__main__":
    main()
