"""Re-run representative EXP-013 cases and diagnose preserved capacity exclusions."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace

from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Case, Profile, settings, write_json
from experiments.exp012.phase5 import audit_patch
from experiments.exp012.phase7 import differences
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, patch_inputs
from experiments.exp012.workload import load_assignment_c

from .grouping import GROUP_HEADER, MEMBER_STATE, Footprint, Prepared, build_plan
from .model import compile_groups, execute
from .phase3 import now, read, x_diagnostics
from .phase4 import compact_signatures, validate_result
from .phase6 import FROZEN, preflight

REPRESENTATIVE = {
    "patch_3_2": (("support",64,"cell_cached"),),
    "patch_5_5": (("support",512,"cell_cached"),("support",512,"fixed16")),
    "patch_2_4": (("support",64,"cell_cached"),("support",64,"fixed16"),
                  ("value",512,"cell_cached"),("value",512,"fixed16")),
    "patch_6_0": (("support",64,"cell_cached"),("support",64,"fixed8")),
    "patch_5_0": (),
}
EXCLUDED = ("fixed8","fixed16","shared_count","shared_bytes")


def source_cases():
    rows = {}
    for key, record in read(Path("results/exp013/phase4/evidence.json"))["cases"].items():
        patch, case = key.split("/")
        mode, b, policy = case.split("-")
        rows[patch,mode,int(b),policy] = record
    for key, record in read(Path("results/exp013/phase6/evidence.json"))["cases"].items():
        patch, mode, b, policy = key.split("/")
        rows[patch,mode,int(b),policy] = record
    return rows


class TracedFootprint(Footprint):
    """Observe the existing planner's two rejection paths without changing its decisions."""

    def __init__(self, prepared, config):
        super().__init__(prepared, config)
        self.original_rows = self.row_bytes
        self.inside_bound = False
        self.last_seed = None
        self.last_group = None
        self.row_bytes = self

    def __getitem__(self, cell):
        if not self.inside_bound:
            self.last_seed = cell
        return self.original_rows[cell]

    def required(self, group):
        self.inside_bound = True
        try:
            size = super().required(group)
        finally:
            self.inside_bound = False
        self.last_group = tuple(group), size
        return size


def diagnose(prepared, config, policy, protocol, reference):
    trace = TracedFootprint(prepared,config)
    cap = config.capacity.accumulator
    options = {k:protocol["configuration"][k] for k in ("max_group","lookahead")}
    assert build_plan(prepared,trace,policy,cap,**options) is None
    seed = trace.last_seed
    if trace.original_rows[seed] > cap:
        gate = "single_cell_row_bound"
        group = (seed,)
        compared = trace.original_rows[seed]
        required = trace.required(group)
    else:
        gate = "final_group_bound"
        group, required = trace.last_group
        compared = required
    ptr = reference[0]["indptr"]
    fanout = Counter()
    for c in group:
        fanout.update(trace.bin_counts[c])
    vertex = [dict(cell_ordinal=c,upper_nnz=trace.row_nnz[c],row_bound_b=trace.original_rows[c],
                   independent_support_nnz=ptr[c+1]-ptr[c]) for c in group]
    row = sum(x["row_bound_b"] for x in vertex)
    descriptor = config.layout.edge_bytes*max(fanout.values(),default=0)
    group_state = GROUP_HEADER+MEMBER_STATE*len(group)
    assert required == row+descriptor+group_state and compared > cap
    return dict(gate=gate,group=vertex,capacity=asdict(config.capacity),reserve_b=config.capacity.reserve,
                row_bound_b=row,group_state_b=group_state,fanout_descriptors_b=descriptor,
                output_wait_b="Retained rows are included in row_bound_b; no separate observed occupancy",
                full_hypothetical_group_bound_b=required,checked_bound_b=compared,excess_b=compared-cap,
                group_peak_observed=False)


def run(data_root, out, prior=None):
    protocol = preflight()
    known = source_cases()
    historical = Path("results/exp012/evidence/phase4/workers/core-3/case-015.json")
    old_012 = read(historical)
    refs = {}
    for patch, items in REPRESENTATIVE.items():
        keys = set(items)
        if patch in ("patch_6_0","patch_5_0"):
            keys.update(("support",64,p) for p in (*EXCLUDED,"cell_cached"))
        for mode,b,policy in keys:
            key = patch,mode,b,policy
            source = known[key]
            path = Path(source["path"])
            assert digest(path) == source["sha256"]
            row = read(path)
            cfg = row["configuration"]
            config = settings(Case("phase7","direct","cell_cached",b,arithmetic=mode))
            assert cfg["scenario"] == asdict(config) and cfg["policy"] == policy
            assert cfg["lookahead"] == protocol["configuration"]["lookahead"] == 32
            assert cfg["max_group"] == protocol["configuration"]["max_group"] == 16
            refs[key] = source,row
    out.mkdir(parents=True,exist_ok=False)
    metadata=provenance()
    assert metadata["python"] == protocol["environment"]["python"]
    for key,value in protocol["environment"]["thread_environment"].items():
        assert metadata["thread_environment"][key] == value
    write_json(out/"manifest.json",dict(started=now(),frozen_sha256=FROZEN,provenance=metadata,
        exp013_sources={p.as_posix():digest(p) for p in Path("experiments/exp013").glob("*.py")},
        historical_exp012=dict(path=historical.as_posix(),sha256=digest(historical)),
        requested_replays=[list((p,*case)) for p,cases in REPRESENTATIVE.items() for case in cases],
        command=["python","-B","-m","experiments.exp013.phase7","--data-root","<human_colorectal>",
                 "--output",out.as_posix()]+(["--prior",prior.as_posix()] if prior else []),rss_interval_seconds=.05))
    profile=Profile()
    results,exclusions,inputs={}, {}, {}
    for patch, items in REPRESENTATIVE.items():
        print(f"{now()} LOAD {patch}",flush=True)
        with profile.stage(patch,"input_fingerprint"):
            fingerprint=patch_inputs(data_root,patch)
            if patch in ("patch_2_4","patch_6_0","patch_5_0"):
                path=Path(f"results/tmp/exp013-phase6/{patch}/manifest.json")
                expected=read(path)["fingerprint"]
            elif patch=="patch_5_5":
                path=Path(f"results/tmp/exp013-phase4-run/{patch}/manifest.json")
                expected=read(path)["fingerprints"]
            else:
                path=Path("results/tmp/exp013-phase3-patch32/manifest-resume.json")
                expected=read(path)["fingerprints"]
            assert fingerprint==expected, patch
            inputs[patch]=dict(fingerprint=fingerprint,reference_manifest=path.as_posix(),
                               reference_manifest_sha256=digest(path))
        remaining = []
        for mode,b,policy in items:
            case = f"{patch}-{mode}-{b}-{policy}"
            old_record = prior/f"replay-{case}.json" if prior else None
            if old_record and old_record.is_file():
                checked=read(old_record)
                source,original=refs[patch,mode,b,policy]
                assert checked["source"]==source and checked["passed"] and not checked["differences"]
                assert all(checked[k]==original.get(k) for k in ("result","validation","grouping"))
                results[case]=dict(path=old_record.as_posix(),sha256=digest(old_record),passed=True,
                                   status=checked["result"]["status"],kernel_dram_b=checked["result"]["kernel_dram_total_bytes"],
                                   reused_phase7_checkpoint=True)
                print(f"{now()} REUSE {case}",flush=True)
            else:
                remaining.append((mode,b,policy))
        if not remaining and patch not in ("patch_6_0","patch_5_0"):
            continue
        with profile.stage(patch,"load_assignment_c"):
            works,xy=load_assignment_c(SimpleNamespace(data_root=data_root,patch=patch))
        with profile.stage(patch,"prepare_and_audit"):
            prepared=Prepared(works["all"],xy)
            audit=audit_patch(patch,works)
            audit["full_metrics"]=compare_exp011(prepared.work,patch,"all",prepared.signatures)
            del works
        references={}
        for mode in sorted({m for m,_,_ in remaining}|{"support"}):
            with profile.stage(f"{patch}-{mode}","independent_csr"):
                references[mode]=independent_csr(prepared.work,prepared.canonical,"F18",mode)
        if patch in ("patch_6_0","patch_5_0"):
            with profile.stage(patch,"diagnose_capacity"):
                config=settings(Case("phase7","direct","cell_cached",64))
                base=refs[patch,"support",64,"cell_cached"][1]["result"]
                for policy in EXCLUDED:
                    source,row=refs[patch,"support",64,policy]
                    assert row["result"] == {"status":"infeasible","reason":"spill_free_group_bound"}
                    exclusions[f"{patch}/{policy}"]=diagnose(prepared,config,policy,protocol,references["support"]) | dict(
                        prior=source,b3_peak=base["peak"],b3_spill_reload=base["spill_reload"])
            write_json(out/f"exclusions-{patch}.json", {k:v for k,v in exclusions.items() if k.startswith(patch+"/")})
        for mode,b,policy in remaining:
            case=f"{patch}-{mode}-{b}-{policy}"
            print(f"{now()} START {case}",flush=True)
            source,old=refs[patch,mode,b,policy]
            config=settings(Case("phase7","direct","cell_cached",b,arithmetic=mode))
            with profile.stage(case,"plan"):
                footprint=Footprint(prepared,config)
                plan=build_plan(prepared,footprint,policy,config.capacity.accumulator,max_group=16,lookahead=32)
                compiled=compile_groups(prepared,plan) if plan and plan.groups else None
            with profile.stage(case,"simulate"):
                result=(execute(prepared,plan,footprint,config,compiled) if plan else
                        dict(status="infeasible",reason="spill_free_group_bound"))
            proof=diagnostic=None
            if result["status"]=="ok":
                with profile.stage(case,"validate"):
                    proof=validate_result(prepared,config,result,references[mode],audit)
                    del result["csr"]
                    assert proof["passed"]
                with profile.stage(case,"diagnostics"):
                    diagnostic=x_diagnostics(prepared,footprint,config,compiled[1] if compiled else prepared.baseline,
                                             result,plan,compiled)
                    diagnostic=json.loads(json.dumps(diagnostic))
            changes=differences(old["result"],result,"/result")
            changes+=differences(old.get("validation"),proof,"/validation")
            changes+=differences(old.get("grouping"),diagnostic,"/grouping")
            if patch=="patch_3_2":
                changes+=differences(old_012["configuration"],asdict(config),"/exp012/config")
                changes+=differences(old_012["input"],compact_signatures(result["input"]),"/exp012/input")
                changes+=differences(old_012["result"],{k:result[k] for k in old_012["result"]},"/exp012/result")
                changes+=differences(old_012["validation"],proof,"/exp012/validation")
            content=dict(source=source,case=case,passed=not changes,differences=changes,
                         configuration=asdict(config),result=result,validation=proof,grouping=diagnostic)
            target=out/f"replay-{case}.json"
            write_json(target,content)
            results[case]=dict(path=target.as_posix(),sha256=digest(target),passed=not changes,
                               status=result["status"],kernel_dram_b=result.get("kernel_dram_total_bytes"))
            print(f"{now()} END {case} {result['status']} differences={len(changes)}",flush=True)
            if changes:
                write_json(out/"failure-profile.json",profile.rows)
                raise ValueError(f"Deterministic differences in {case}")
    write_json(out/"summary.json",dict(results=results,capacity_exclusions=exclusions,inputs=inputs,ended=now()))
    write_json(out/"host-profile.json",profile.rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--prior",type=Path)
    args=parser.parse_args()
    with threadpool_limits(limits=1):
        run(args.data_root,args.output,args.prior)


if __name__=="__main__":
    main()
