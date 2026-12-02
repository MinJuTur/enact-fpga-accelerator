"""Load one Assignment C patch and run several EXP-013 configurations."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace

from threadpoolctl import threadpool_limits

from experiments.exp012.formats import Capacity
from experiments.exp012.phase4 import Profile
from experiments.exp012.run import provenance
from experiments.exp012.validation import digest, independent_csr, patch_inputs
from experiments.exp012.workload import load_assignment_c

from .grouping import POLICIES, Footprint, Prepared, build_plan
from .model import baseline_config, choose, estimate, execute, validate


def run_cases(prepared, budgets, modes, policies, profile, *, max_group=16, lookahead=32):
    rows = []
    for arithmetic in modes:
        case = f"{arithmetic}/shared"
        with profile.stage(case, "prepare_footprint"):
            footprint = Footprint(prepared, baseline_config(Capacity.partition(
                min(budgets)*1024, "1/4", metadata=True), arithmetic))
        reference = None
        for budget in budgets:
            config = baseline_config(Capacity.partition(budget*1024, "1/4", metadata=True), arithmetic)
            with profile.stage(f"{arithmetic}/{budget}", "baseline_prediction"):
                base = build_plan(prepared, footprint, "cell_cached", config.capacity.accumulator)
                prediction = estimate(prepared, footprint, config, base)
            # Plan every requested policy before running any candidate at this budget.
            decisions = []
            for policy in policies:
                case = f"{arithmetic}/{budget}/{policy}"
                with profile.stage(case, "candidate_prediction"):
                    decisions.append((policy, *choose(prepared, footprint, config, policy, max_group=max_group,
                                                      lookahead=lookahead, baseline=prediction)))
            if reference is None:
                with profile.stage(f"{arithmetic}/shared", "independent_csr"):
                    reference = independent_csr(prepared.work, prepared.canonical, "F18", arithmetic)
            batch = []
            for policy, plan, compiled, decision in decisions:
                case = f"{arithmetic}/{budget}/{policy}"
                configuration = dict(b3_baseline_scenario=asdict(config), budget_kib=budget, lookahead=lookahead,
                                     max_group=max_group, requested_policy=policy,
                                     selected_policy=None if plan is None else plan.policy,
                                     output_path=(None if plan is None else "baseline_ordered_direct"
                                                  if not plan.groups else "group_ordered" if plan.ordered
                                                  else "group_temp_then_csr"))
                record = dict(configuration=configuration, prediction=decision)
                if plan is None:
                    record["result"] = dict(status="infeasible", reason="group bound exceeds accumulator partition")
                else:
                    with profile.stage(case, "simulate"):
                        result = execute(prepared, plan, footprint, config, compiled)
                    if result["status"] == "ok":
                        with profile.stage(case, "validate"):
                            record["validation"] = validate(prepared, config, result, reference=reference)
                        del result["csr"]
                    record["result"] = result
                batch.append(record)
            successful = [r for r in batch if r.get("validation", {}).get("passed")]
            base = next((r["result"] for r in successful
                         if r["configuration"]["selected_policy"] == "cell_cached"), None)
            for row in successful:
                if base is not None:
                    row["observed_delta_vs_baseline"] = {
                        key: n - row["result"]["breakdown"][key] for key, n in base["breakdown"].items()}
            # Diagnostic only: the complete static matrix has already executed.
            static_policies = POLICIES[:-1]
            if set(static_policies).issubset(policies):
                ranked = [r for r in successful if r["configuration"]["requested_policy"] in static_policies]
                if ranked:
                    best = min(ranked, key=lambda r: (
                        r["result"]["kernel_dram_total_bytes"],
                        static_policies.index(r["configuration"]["requested_policy"])))
                    best_cost = best["result"]["kernel_dram_total_bytes"]
                    for row in successful:
                        if row["configuration"]["requested_policy"] == "adaptive":
                            row["observed_static_oracle"] = dict(
                                policy=best["configuration"]["requested_policy"],
                                kernel_dram_total_bytes=best_cost,
                                adaptive_regret_bytes=row["result"]["kernel_dram_total_bytes"]-best_cost)
            rows.extend(batch)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=["cell_cached", "adaptive"])
    parser.add_argument("--budget-kib", type=int, nargs="+", choices=(64, 128, 256, 512), default=[64, 512])
    parser.add_argument("--arithmetic", nargs="+", choices=("support", "value"), default=["support"])
    parser.add_argument("--max-group", type=int, default=16)
    parser.add_argument("--lookahead", type=int, default=32)
    args = parser.parse_args()
    if not 1 <= args.max_group <= 16 or args.lookahead < args.max_group:
        parser.error("Require 1 <= max-group <= 16 and lookahead >= max-group")
    if args.output.exists():
        parser.error("Output path already exists")
    profile = Profile()
    with threadpool_limits(limits=1):
        metadata = provenance()
        metadata["phase13_source_sha256"] = {
            f"experiments/exp013/{path.name}": digest(path)
            for path in sorted(Path(__file__).parent.glob("*.py"))}
        with profile.stage(args.patch, "input_fingerprints"):
            fingerprints = patch_inputs(args.data_root, args.patch)
        with profile.stage(args.patch, "load_assignment_c"):
            work, xy = load_assignment_c(SimpleNamespace(data_root=args.data_root, patch=args.patch))
        with profile.stage(args.patch, "prepare_topology"):
            if work["all"].counts.shape[1] != 18085:
                raise ValueError("Full EXP-013 input must have 18,085 features")
            prepared = Prepared(work["all"], xy)
            del work
        rows = run_cases(prepared, args.budget_kib, args.arithmetic, args.policies, profile,
                         max_group=args.max_group, lookahead=args.lookahead)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    command = ["python", "-B", "-m", "experiments.exp013.run", "--data-root", "<human_colorectal>",
               "--patch", args.patch, "--output", "<new-json>", "--policies", *args.policies,
               "--budget-kib", *map(str, args.budget_kib), "--arithmetic", *args.arithmetic,
               "--max-group", str(args.max_group), "--lookahead", str(args.lookahead)]
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(dict(patch=args.patch, command=command, provenance=metadata, input_fingerprints=fingerprints,
                       profile=profile.rows, rss_interval_seconds=0.05, results=rows), stream, indent=2)
        stream.write("\n")
    return int(any(r["result"]["status"] == "ok" and not r["validation"]["passed"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
