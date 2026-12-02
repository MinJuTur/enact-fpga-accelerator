"""Run the frozen held-out matrix with Phase 4 diagnostics and per-case checkpoints."""
import argparse
from dataclasses import asdict
from itertools import product
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Case, Profile, settings, write_json
from experiments.exp012.phase5 import audit_patch
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, patch_inputs
from experiments.exp012.workload import load_assignment_c

from .grouping import POLICIES, Plan, Prepared, build_plan
from .model import compile_groups, estimate, execute
from .phase3 import MeasuredFootprint, now, read, x_diagnostics
from .phase4 import validate_result

ROOT = Path("experiments/exp013")
FROZEN = {
    "design-decision.md": "69e3af92df5fce3ff3cd7049c4ba14b62b914b2f1d477576b74fda106f75cb2b",
    "evaluation-protocol.json": "6f3298da8fcad3c093c2f2e68dea9b88e1e16b5f317614b2fd306f36bad81ba4",
    "development-audit.json": "55a9b2eac27a1e44270dd1794b46354e195df72d1c20ac9ea83cfa48037c2812",
}


def preflight():
    for name, checksum in FROZEN.items():
        if digest(ROOT/name) != checksum:
            raise ValueError(f"Frozen SHA-256 mismatch: {name}")
    p = read(ROOT/"evaluation-protocol.json")
    audit = read(ROOT/"development-audit.json")
    for path, hashes in audit["sources_sha256"].items():
        if digest(Path(path)) != hashes["working_tree"]:
            raise ValueError(f"Phase 5 source or evidence changed: {path}")
    selected = read(ROOT/"selection.json")
    assert set(selected["evaluation"]) == set(p["evaluation_patches"])
    assert not set(selected["development"]) & set(p["evaluation_patches"])
    assert set(p["policies"]) <= set(POLICIES) and p["policies"][0] == "cell_cached"
    triples = list(product(p["evaluation_patches"], p["budget_kib"], p["policies"]))
    assert len(set(triples)) == p["support_count"] == 50
    assert triples == [(c["patch"], c["budget_kib"], c["policy"]) for c in p["support_conditions"]]
    for b in p["budget_kib"]:
        config = settings(Case("phase6", "direct", "cell_cached", b))
        assert asdict(config.capacity) == p["configuration"]["capacity_bytes"][str(b)]
        assert config.stage == "B3" and config.linked and config.finish
        assert config.layout.mode == p["configuration"]["layout"] == "F18"
        assert not config.layout.aligned_x and not config.layout.aligned_edges
        assert config.finalization == "ordered_direct_csr"
    return p


def persist(path, data):
    temp = path.with_name(f"{path.name}.{uuid4().hex}.pending")
    write_json(temp, data)
    temp.replace(path)


def value_plan(rows, budgets, policies):
    candidates = []
    wins = []
    for b in budgets:
        total = rows[b,"cell_cached"]["result"]["kernel_dram_total_bytes"]
        for policy in policies[1:]:
            row = rows[b,policy]
            if row["result"]["status"] == "ok" and row["configuration"]["selected_policy"] != "cell_cached":
                gain = total - row["result"]["kernel_dram_total_bytes"]
                candidates.append((-gain,b,policies.index(policy),policy))
                if gain > 0:
                    wins.append((b,policy))
    representative = min(candidates, default=None)
    budget = representative[1] if representative else min(budgets)
    values = {(budget,"cell_cached")}
    if representative:
        values.add((budget,representative[3]))
    for b,p in wins:
        values.update(((b,"cell_cached"),(b,p)))
    return dict(representative_group=(None if not representative else
                    dict(budget_kib=budget,policy=representative[3],support_gain_b=-representative[0])),
                selection_basis="post-support minimum candidate-minus-B3 bytes; tie by lower budget then frozen policy order",
                apparent_wins=[list(x) for x in wins],
                value_cases=[list(x) for x in sorted(values,key=lambda x:(x[0],policies.index(x[1])))])


def run_patch(patch, data_root, output, protocol, metadata, command):
    output.mkdir(parents=True, exist_ok=True)
    profile = Profile()
    budgets, policies = protocol["budget_kib"], protocol["policies"]
    lookahead, max_group = (protocol["configuration"][k] for k in ("lookahead","max_group"))
    attempt = len(list(output.glob("attempt-*.json"))) + 1
    attempt_path = output/f"attempt-{attempt:03d}.json"
    started = now()
    def log(message):
        line = f"{now()} {patch} {message}"
        print(line, flush=True)
        with (output/"progress.log").open("a",encoding="utf-8") as stream:
            stream.write(line+"\n")
    def audit_checkpoint(path, index):
        if path.name in index:
            checksum = digest(path)
            if checksum != index[path.name]:
                raise ValueError(f"Checkpoint hash mismatch: {path.name}")
            return read(path)
        if path.exists():
            raise ValueError(f"Unindexed checkpoint, preserve and investigate: {path.name}")
        return None

    current = "preflight"
    try:
        with profile.stage(patch,"input_fingerprint"):
            fingerprints = patch_inputs(data_root,patch)
        manifest = dict(patch=patch, fingerprint=fingerprints, frozen_sha256=FROZEN, provenance=metadata,
                        command=command, rss_interval_seconds=.05)
        manifest_path = output/"manifest.json"
        if manifest_path.exists():
            prior = read(manifest_path)
            assert prior["patch"] == patch and prior["fingerprint"] == fingerprints and prior["frozen_sha256"] == FROZEN
            for key in ("git_head","source_hashes","phase6_sources","packages","thread_environment","python"):
                assert prior["provenance"][key] == metadata[key], key
        else:
            persist(manifest_path,manifest)
        index_path = output/"case-index.json"
        index = read(index_path) if index_path.exists() else {}
        complete_path = output/"completion.json"
        if complete_path.exists():
            assert read(complete_path)["case_index_sha256"] == digest(index_path)
            for name in index:
                audit_checkpoint(output/name,index)
            log(f"COMPLETED CHECKPOINT audited {len(index)} records")
            return
        log("LOAD")
        with profile.stage(patch,"load_assignment_c"):
            works, xy = load_assignment_c(SimpleNamespace(data_root=data_root,patch=patch))
        with profile.stage(patch,"prepare_topology_and_input_audit"):
            prepared = Prepared(works["all"],xy)
            assert prepared.work.counts.shape[1] == protocol["configuration"]["features"]
            audit = audit_patch(patch,works)
            audit["full_metrics"] = compare_exp011(prepared.work,patch,"all",prepared.signatures)
            del works
        normal = {}
        selection = None
        for phase in ("support","value","confirmation"):
            arithmetic = "support" if phase != "value" else "value"
            if phase == "support":
                cases = list(product(budgets,policies))
            elif phase == "value":
                selection = value_plan(normal,budgets,policies)
                cases = [tuple(case) for case in selection["value_cases"]]
            else:
                extras = {tuple(case) for case in selection["apparent_wins"]}
                cases = sorted(extras | {(b,"cell_cached") for b,_ in extras},
                               key=lambda x:(x[0],policies.index(x[1])))
            if not cases:
                continue
            prototype = settings(Case("phase6","direct","cell_cached",arithmetic=arithmetic))
            with profile.stage(phase,"prepare_footprint"):
                footprint = MeasuredFootprint(prepared,prototype)
                footprint.rejections = None
            reference, base_estimates = None, {}
            for b,policy in cases:
                current = f"{phase}-{b}-{policy}"
                path = output/f"case-{current}.json"
                prior = audit_checkpoint(path,index)
                if prior is not None:
                    assert prior["configuration"]["patch"] == patch
                    assert prior["configuration"]["phase"] == phase
                    assert prior["configuration"]["budget_kib"] == b and prior["configuration"]["policy"] == policy
                    assert prior["result"]["status"] == "infeasible" or prior["validation"]["passed"]
                    if phase == "support":
                        normal[b,policy] = prior
                    log(f"REUSE CHECKPOINT {current}")
                    continue
                tick, rows_start, begin = perf_counter(),len(profile.rows),now()
                log(f"START {current}")
                config = settings(Case("phase6","direct","cell_cached",b,arithmetic=arithmetic))
                if reference is None:
                    with profile.stage(phase,"independent_csr"):
                        reference = independent_csr(prepared.work,prepared.canonical,"F18",arithmetic)
                if b not in base_estimates:
                    with profile.stage(current,"baseline_prediction"):
                        base_estimates[b] = estimate(prepared,footprint,config,Plan("cell_cached",(),True))
                footprint.limit = config.capacity.accumulator
                footprint.rejections = set()
                with profile.stage(current,"group_search"):
                    plan = build_plan(prepared,footprint,policy,footprint.limit,
                                      max_group=max_group,lookahead=lookahead)
                rejected = len(footprint.rejections)
                footprint.rejections = None
                with profile.stage(current,"compile_schedule"):
                    compiled = compile_groups(prepared,plan) if plan and plan.groups else None
                with profile.stage(current,"candidate_prediction"):
                    prediction = (estimate(prepared,footprint,config,plan,compiled) if compiled else
                                  base_estimates[b] if plan else None)
                selected = plan.policy if plan else None
                order = compiled[1] if compiled else prepared.baseline
                row = dict(configuration=dict(patch=patch,phase=phase,arithmetic=arithmetic,budget_kib=b,
                           policy=policy,selected_policy=selected,cache_pct=25,scenario=asdict(config),
                           lookahead=lookahead,max_group=max_group,
                           output_path=("group_ordered" if plan.ordered else "group_temp_then_csr") if compiled
                           else config.finalization if plan else None),
                           prediction=prediction,base_prediction=base_estimates[b],
                           bound_rejected_candidate_groups=rejected,patch_fallback=bool(
                               plan and not plan.groups and policy!="cell_cached"),
                           fallback_reason="all_singletons" if plan and not plan.groups and policy!="cell_cached" else None)
                with profile.stage(current,"simulate"):
                    result = (execute(prepared,plan,footprint,config,compiled) if plan else
                              dict(status="infeasible",reason="spill_free_group_bound"))
                row["result"] = result
                if result["status"] == "ok":
                    with profile.stage(current,"validate"):
                        row["validation"] = validate_result(prepared,config,result,reference,audit)
                        del result["csr"]
                        assert row["validation"]["passed"] and not any(result["live"].values())
                        assert result["events"]["schedule_read"]["count"] == len(prepared.work.bins)
                        assert result["peak"]["total"] <= config.capacity.total
                        assert result["peak"]["accumulator"] <= config.capacity.accumulator
                        assert sum(result["breakdown"].values()) == result["kernel_dram_total_bytes"]
                        row["validated_raw_contributions"] = prepared.signatures["raw_contributions"]
                    with profile.stage(current,"x_and_group_diagnostics"):
                        row["grouping"] = x_diagnostics(prepared,footprint,config,order,result,plan,compiled)
                    if phase == "confirmation":
                        original = normal[b,policy]
                        assert original["result"] == result and original["validation"] == row["validation"], current
                        row["confirmation_original_sha256"] = index[f"case-support-{b}-{policy}.json"]
                elif policy == "cell_cached" or phase == "confirmation":
                    raise ValueError(f"Reference or confirmation infeasible: {current}")
                row.update(started_utc=begin,ended_utc=now(),seconds=perf_counter()-tick,profile=profile.rows[rows_start:])
                persist(path,row)
                index[path.name] = digest(path)
                persist(index_path,index)
                if phase == "support":
                    normal[b,policy] = row
                log(f"END {current} {result['status']} DRAM={result.get('kernel_dram_total_bytes')} {row['seconds']:.2f}s")
        persist(attempt_path,dict(status="ok",started_utc=started,ended_utc=now(),profile=profile.rows))
        persist(complete_path,dict(patch=patch,case_index_sha256=digest(index_path),selection=selection,
                                  input_audit=audit,completed_utc=now()))
        log(f"COMPLETE {len(index)} cases")
    except Exception as exc:
        persist(attempt_path,dict(status="failed",case=current,error_type=type(exc).__name__,
                                  started_utc=started,ended_utc=now(),profile=profile.rows))
        log(f"FAILED {current} {type(exc).__name__}: {exc}")
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    protocol=preflight()
    command=["python","-B","-m","experiments.exp013.phase6","--data-root","<human_colorectal>",
             "--output",args.output.as_posix()]
    with threadpool_limits(limits=1):
        metadata=provenance()
        assert metadata["python"] == protocol["environment"]["python"]
        for k,v in protocol["environment"]["thread_environment"].items():
            assert metadata["thread_environment"][k] == v, k
        metadata["phase6_sources"]={p.as_posix():digest(p) for p in ROOT.glob("*.py")
                                   if p.name!="phase6_report.py"}
        for patch in protocol["evaluation_patches"]:
            run_patch(patch,args.data_root,args.output/patch,protocol,metadata,command)


if __name__ == "__main__":
    main()
