"""Audit archived EXP-013 evidence and generate final publication inputs."""
import argparse
from collections import Counter
import csv
from html import escape
from itertools import product
from pathlib import Path

from experiments.exp012.phase4 import write_json
from experiments.exp012.validation import digest

from .grouping import POLICIES
from .phase3 import read
from .phase3_report import write_csv
from .phase4_report import verify_phase3_repair
from .phase6 import FROZEN, preflight
from .phase7 import source_cases

BASE = "cell_cached"
DEV = ("patch_3_2","patch_5_5","patch_3_5","patch_1_2")
BUDGETS = (64,512)
GROUP_POLICIES = POLICIES[1:-1]
DEV_POLICIES = ("row","tile32",*POLICIES)
BOUNDARIES = {
    "x_payload": ("input_read",),
    "x_pointer": ("x_pointer_read",),
    "partial_read": ("partial_read",),
    "partial_write": ("partial_write",),
    "schedule_control": ("kernel_header","schedule_read","group_schedule_read"),
    "address_index": ("index_init","index_read","index_update"),
    "output": ("final_write",),
    "output_reorder": ("temp_read","temp_write"),
}


def csv_rows(path):
    with Path(path).open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def matched_csv(rows, path, key_fields, numeric_fields):
    table = csv_rows(path)
    index = {tuple(str(r[k]) for k in key_fields):r for r in rows}
    assert len(table) == len(index) == len(rows), path
    seen = set()
    for row in table:
        key = tuple(row[k] for k in key_fields)
        assert key not in seen, key
        seen.add(key)
        expected = index[key]
        if "status" in row:
            assert row["status"] == expected["status"], key
        for field in numeric_fields:
            value = expected.get(field)
            assert row[field] == ("" if value is None else str(value)), (path,key,field)


def audit_cases(protocol, metrics, manifests):
    sources, rows, hashes = source_cases(), {}, {}
    for key, source in sources.items():
        p, mode, b, policy = key
        path=Path(source["path"])
        assert digest(path)==source["sha256"]
        row=read(path)
        cfg,res=row["configuration"],row["result"]
        assert (cfg["arithmetic"],cfg["budget_kib"],cfg["policy"]) == (mode,b,policy)
        allowed=DEV_POLICIES if p in DEV else protocol["policies"]
        assert policy in allowed and b in BUDGETS and mode in ("support","value")
        assert cfg["lookahead"]==32 and cfg["max_group"]==16
        assert cfg["cache_pct"]== (0 if policy in ("row","tile32") else 25)
        assert cfg["scenario"]["layout"]==dict(mode="F18",aligned_x=False,aligned_edges=False)
        assert cfg["scenario"]["linked"] and cfg["scenario"]["finish"]
        reused=source.get("reuse")
        if reused:
            ref=Path(reused["path"])
            assert digest(ref)==reused["sha256"]
            if reused["kind"]=="exp012":
                assert read(ref)["result"]["events"]==res["events"]
                for k in ("audit","model_provenance"):
                    ref_path=Path(reused[f"{k}_path"] if k=="audit" else reused[k])
                    assert digest(ref_path)==reused[f"{k}_sha256"]
            elif reused["kind"]=="same_b3":
                assert read(ref)["result"]==res
            else:
                raise ValueError(f"Unknown reuse: {key}")
        if source.get("phase3_reuse"):
            assert cfg["selected_policy"]==BASE
        kind="excluded" if res["status"]=="infeasible" else (
             "exp012" if reused and reused["kind"]=="exp012" else
             "same_b3" if reused or source.get("phase3_reuse") else "model")
        entry=dict(dataset="development" if p in DEV else "held_out",patch=p,arithmetic=mode,
                   budget_kib=b,policy=policy,selected_policy=cfg["selected_policy"],
                   output_path=cfg["output_path"],cache_pct=cfg["cache_pct"],status=res["status"],
                   execution=kind,source=path.as_posix(),sha256=source["sha256"],
                   reused_source=reused["path"] if reused else None)
        if res["status"]=="infeasible":
            assert mode=="support" and b==64 and p in ("patch_6_0","patch_5_0")
            assert res["reason"]=="spill_free_group_bound"
            entry["reason"]=res["reason"]
        else:
            assert res["status"]=="ok"
            proof=row["validation"]
            assert proof["passed"] and proof["canonical"] and proof["support_mismatches"]==0
            if mode=="value":
                assert proof["value_mismatches"]==proof["overflow_mismatches"]==0
                assert {"indptr","indices","values","overflow"}==set(proof["sha256"])
            else:
                assert proof["output_nnz"]==int(metrics[p]["output_nnz"])
            hashes.setdefault((p,mode),proof["sha256"])
            assert hashes[p,mode]==proof["sha256"]
            assert row["validated_raw_contributions"]==int(metrics[p]["contributions"])
            assert res["input"]["raw_contributions"]==int(metrics[p]["contributions"])
            assert res["input"]["shape"][1]==18085
            manifest=manifests[p]["manifest"]
            input_audit=manifest.get("input_audit")
            if input_audit:
                assert res["input"]["identities"]==input_audit["identities"]["all"]
            act=res.get("fanout_updates",res.get("arithmetic_statistics",{}).get("active_contributions"))
            assert act==proof["reference_statistics"]["active_contributions"]
            assert res["events"]["schedule_read"]["count"]==int(metrics[p]["edges"])
            cap,peak=res["capacity"],res["peak"]
            assert cap==cfg["scenario"]["capacity"] and cap["total"]==b*1024
            assert sum(v for k,v in cap.items() if k!="total")==cap["total"]
            assert peak["total"]<=cap["total"] and peak["accumulator"]<=cap["accumulator"]
            assert all(peak[k]<=cap[k] for k in ("staging","fifo","io","control","pe","cache"))
            assert not any(res["live"].values())
            events=res["events"]
            event_bytes=lambda name:sum(events.get(name,{}).get(k,0) for k in ("payload","metadata"))
            expected={k:sum(map(event_bytes,names)) for k,names in BOUNDARIES.items()}
            assert res["breakdown"]==expected and sum(expected.values())==res["kernel_dram_total_bytes"]
            for boundary in ("pcie","dma_dram"):
                assert all(event_bytes(k)==v for k,v in res[boundary].items())
            assert event_bytes("dma_preload")==event_bytes("h2d_x")+event_bytes("h2d_schedule")
            assert event_bytes("dma_readback")==event_bytes("d2h")==expected["output"]
            assert sum(event_bytes(k) for k in events if k not in {*res["pcie"],*res["dma_dram"]}) == sum(expected.values())
            diag=row.get("grouping") or {}
            fanout=diag.get("within_group_dram_bytes_removed",{})
            entry.update(kernel_dram_b=sum(expected.values()),peak_total=peak["total"],peak_accumulator=peak["accumulator"],
                         output_nnz=proof["output_nnz"],overflow_count=proof["output_overflow_count"],
                         grouped=bool(diag.get("groups")),fanout_gain_b=sum(fanout.values()),
                         **{f"{k}_b":v for k,v in expected.items()},
                         **{f"pcie_{k}":v for k,v in res["pcie"].items()},
                         **{f"dma_{k}":v for k,v in res["dma_dram"].items()})
            if policy==BASE and mode=="support" and p in DEV:
                assert row["baseline_check"]["passed"] and not row["baseline_check"]["differences"]
        rows[key]=entry,row
    assert len(rows)==160 and Counter(k[1] for k in rows)=={"support":138,"value":22}
    required={(p,"support",b,policy) for p,b,policy in product(DEV,BUDGETS,DEV_POLICIES)}
    required.update((c["patch"],"support",c["budget_kib"],c["policy"]) for c in protocol["support_conditions"])
    assert {k for k in rows if k[1]=="support"}==required
    return rows


def manifest_audit(protocol):
    dev=read(Path("results/exp013/phase4/evidence.json"))
    held=read(Path("results/exp013/phase6/evidence.json"))
    p3=read(Path("results/exp013/phase3/evidence.json"))
    p3root=Path(p3["raw_root"])
    for f,k in (("manifest.json","manifest"),("manifest-resume.json","resume_manifest")):
        value=read(p3root/f)
        published=p3[k]
        expected_command=value["command"]+(["--resume-baseline-schema-repair"] if k=="resume_manifest" else [])
        assert published["command"]==expected_command and all(published[n]==v for n,v in value.items() if n!="command")
    p3_manifest=p3["resume_manifest"] | {"input_audit":read(p3root/"input-audit.json")}
    manifests={"patch_3_2":dict(path=(p3root/"manifest-resume.json").as_posix(),manifest=p3_manifest)}
    for p,manifest in dev["new_manifests"].items():
        path=Path("results/tmp/exp013-phase4-run")/p/"manifest.json"
        assert read(path)==manifest
        attempts=[read(f) for f in path.parent.glob("attempt-*.json")]
        audit=next(x["input_audit"] for x in attempts if x["status"]=="ok")
        manifests[p]=dict(path=path.as_posix(),manifest=manifest|{"input_audit":audit})
    for p in protocol["evaluation_patches"]:
        info=held["patch_provenance"][p]
        folder=Path("results/tmp/exp013-phase6")/p
        path=folder/"manifest.json"
        completion=folder/"completion.json"
        assert digest(path)==info["manifest_sha256"] and read(path)==info["manifest"]
        assert digest(completion)==info["completion_sha256"] and read(completion)==info["completion"]
        assert digest(folder/"case-index.json")==info["completion"]["case_index_sha256"]
        index=read(folder/"case-index.json")
        refs={Path(v["path"]).name:v["sha256"] for k,v in held["cases"].items() if k.startswith(p+"/")}
        assert index==refs
        manifests[p]=dict(path=path.as_posix(),manifest=info["manifest"]|{"input_audit":info["completion"]["input_audit"]})
    input_meta=read(Path("results/exp011/all/metadata.json"))
    patches={r["patch"]:r for r in csv_rows("results/exp011/all/patch_manifest.csv")}
    for p,record in manifests.items():
        m=record["manifest"]
        f=m.get("fingerprint") or m["fingerprints"]
        assert f["exp011_match"] and f["sha256"]["h5"]==input_meta["h5_sha256"]
        for role in ("bins","cells","reference","lookup"):
            assert f["sha256"][role]==patches[p][f"{role}_sha256"]
        record["sha256"]=digest(Path(record["path"]))
        record["inputs"]=f
        for path,checks in m["provenance"]["source_hashes"].items():
            if Path(path).is_file():
                assert digest(Path(path))==checks["working_tree_sha256"], path
        for path,checksum in m["provenance"].get("phase6_sources",{}).items():
            assert digest(Path(path))==checksum
    return manifests


def summarize(rows):
    context,prediction,adaptive=[],[],[]
    for key,(entry,row) in rows.items():
        p,mode,b,policy=key
        if entry["status"]!="ok":
            continue
        baseline,base=rows[p,mode,b,BASE]
        gain=baseline["kernel_dram_b"]-entry["kernel_dram_b"]
        entry.update(b3_b=baseline["kernel_dram_b"],gain_b=gain,gain_pct=100*gain/baseline["kernel_dram_b"])
        entry["x_gain_b"]=sum(baseline[k]-entry[k] for k in ("x_payload_b","x_pointer_b"))
        entry["other_increase_b"]=entry["x_gain_b"]-gain
        if row["prediction"] is not None:
            forecast=row["prediction"]
            if policy=="adaptive":
                assert row["patch_fallback"] and entry["selected_policy"]==BASE
                forecast=forecast["baseline"]
                if mode=="support":
                    phase=next(s for s in row["profile"] if s["phase"]=="adaptive_search_and_prediction")
                    adaptive.append(dict(patch=p,budget_kib=b,seconds=phase["seconds"],
                                         peak_rss_b=phase["sampled_peak_rss_bytes"],observed_gain_b=gain))
            estimate=sum(base["prediction"].values())-sum(forecast.values())
            prediction.append(dict(patch=p,arithmetic=mode,budget_kib=b,policy=policy,
                                   status=entry["status"],
                                   predicted_gain_b=estimate,observed_gain_b=gain,signed_error_b=estimate-gain,
                                   absolute_error_b=abs(estimate-gain)))
    for p,b in sorted({(p,b) for p,mode,b,_ in rows if mode=="support"}):
        batch=[entry for (v,m,k,_),(entry,_) in rows.items() if (v,m,k)==(p,"support",b)]
        valid=[r for r in batch if r["status"]=="ok"]
        smallest=min(r["kernel_dram_b"] for r in valid)
        ties=[r["policy"] for r in valid if r["kernel_dram_b"]==smallest]
        baseline=rows[p,"support",b,BASE][0]
        groups=[r for r in valid if r["grouped"]]
        best=max(groups,key=lambda r:r["gain_b"],default=None)
        assert BASE in ties and all(r["gain_b"]<0 for r in groups)
        if p in DEV:
            assert set(ties)=={BASE,"adaptive"}
            next(x for x in adaptive if (x["patch"],x["budget_kib"])==(p,b))["oracle_gap_b"]=0
        else:
            assert ties==[BASE]
        context.append(dict(dataset=baseline["dataset"],patch=p,budget_kib=b,scheduled=len(batch),feasible=len(valid),
                            excluded=len(batch)-len(valid),complete=len(valid)==len(batch),lowest_policies="|".join(sorted(ties)),
                            b3_b=baseline["kernel_dram_b"],best_group=best["policy"] if best else None,
                            best_group_gain_b=best["gain_b"] if best else None))
    return context,prediction,adaptive


def raw_history(replay):
    base=Path("results/tmp")
    roots=[base/n for n in ("exp013-phase1-5b563175","exp013-phase3-patch32","exp013-phase4",
                             "exp013-phase4-run","exp013-phase6")]
    records={p.as_posix():digest(p) for r in roots for p in sorted(r.rglob("*.json"))}
    for p in base.glob("exp013-phase2-*.json"):
        records[p.as_posix()]=digest(p)
    early=roots[0]
    comparison=read(early/"comparison.json")
    assert comparison["passed"] and comparison["rows"][0]["current_sha256"]==digest(early/"case-direct-32.json")
    first=base/"exp013-phase4/patch_5_5/attempt-01.json"
    assert read(first)["status"]=="failed" and read(first)["problem"]=="NameError"
    assert "Prepared" in (first.parent/"progress.log").read_text(encoding="utf-8")
    repair=verify_phase3_repair(Path("results/exp013/phase3"),3837945)
    def log_text(path):
        raw=path.read_bytes()
        return raw.decode("utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig").replace("\r\n","\n")
    test=replay.parent/"regression.log"
    assert "Ran 52 tests" in log_text(test) and "\nOK\n" in log_text(test)
    first_replay=replay.parent/"replay.log"
    assert "TypeError:" in log_text(first_replay) and "str' and 'int'" in log_text(first_replay)
    return records,dict(phase1_comparison=early.as_posix(),phase3_repair=repair,
                        phase4_failed_attempt=first.as_posix(),phase4_resume="results/tmp/exp013-phase4-run",
                        phase4_failure="Prepared import missing before model execution",
                        phase7_attempt=dict(path=first_replay.as_posix(),sha256=digest(first_replay),
                            issue="JSON group-size dictionary keys are strings, in-memory keys were integers",
                            fix="Normalize only diagnostic serialization; retain verified prior checkpoint files"),
                        final_regression=dict(path=test.as_posix(),sha256=digest(test),tests=52,passed=True))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    protocol=preflight()
    metrics={r["patch"]:r for r in csv_rows("results/exp011/all/patch_metrics.csv") if r["gene_mode"]=="full"}
    manifests=manifest_audit(protocol)
    rows=audit_cases(protocol,metrics,manifests)
    contexts,prediction,adaptive=summarize(rows)
    comparison=read(args.replay/"summary.json")
    for record in comparison["results"].values():
        assert digest(Path(record["path"]))==record["sha256"] and record["passed"]
    assert Counter(r["status"] for r in comparison["results"].values())=={"ok":8,"infeasible":1}
    assert len(comparison["capacity_exclusions"])==8
    assert all(not x["group_peak_observed"] for x in comparison["capacity_exclusions"].values())
    for p,entry in comparison["inputs"].items():
        assert entry["fingerprint"]==manifests[p]["inputs"]
    entries=[r for r,_ in rows.values()]
    validations={phase:read(Path(f"results/exp013/{phase}/validation.json"))
                 for phase in ("phase3","phase4","phase6")}
    for (p,mode,b,policy),(entry,row) in rows.items():
        archived=(validations["phase4"][f"{p}/{mode}-{b}-{policy}"] if p in DEV else
                  validations["phase6"][f"{p}/{mode}/{b}/{policy}"])
        assert archived["status"]==entry["status"] and archived["validation"]==row.get("validation")
        if p=="patch_3_2":
            assert validations["phase3"][f"{mode}-{b}-{policy}"]["validation"]==row.get("validation")
    for label in ("development","held_out"):
        data=[r for r in entries if r["dataset"]==label]
        if label=="held_out":
            data=[r|{"phase":r["arithmetic"]} for r in data]
        path=f"results/exp013/{'phase4' if label=='development' else 'phase6'}/traffic_breakdown.csv"
        keys=("patch","arithmetic","budget_kib","policy")+(("phase",) if label=="held_out" else ())
        numbers=("kernel_dram_b",*tuple(f"{k}_b" for k in BOUNDARIES),
                 "pcie_h2d_x","pcie_h2d_schedule","pcie_d2h","dma_dma_preload","dma_dma_readback")
        matched_csv(data,path,keys,numbers)
        p=[r for r in prediction if (r["patch"] in DEV)==(label=="development")]
        if label=="held_out":
            p=[r|{"phase":r["arithmetic"]} for r in p]
        matched_csv(p,str(Path(path).with_name("prediction_accuracy.csv")),keys,
                    ("predicted_gain_b","observed_gain_b","signed_error_b","absolute_error_b"))
        matched_csv(data,str(Path(path).with_name("capacity.csv")),keys,("peak_total","peak_accumulator"))
    original_p3=[r for r in entries if r["patch"]=="patch_3_2"]
    p3keys=("arithmetic","budget_kib","policy")
    matched_csv(original_p3,"results/exp013/phase3/traffic_breakdown.csv",p3keys,numbers)
    matched_csv(original_p3,"results/exp013/phase3/capacity.csv",p3keys,("peak_total","peak_accumulator"))
    integrated=csv_rows("results/exp013/phase6/integrated_comparison.csv")
    assert len(integrated)==138
    for item in integrated:
        checked=rows[item["patch"],"support",int(item["budget_kib"]),item["policy"]][0]
        assert item["status"]==checked["status"] and item["kernel_dram_b"]==str(checked.get("kernel_dram_b",""))
    support=[r for r in entries if r["arithmetic"]=="support"]
    groups=[r for r in support if r.get("grouped")]
    assert len(groups)==88 and all(r["fanout_gain_b"]==0 for r in groups)
    assert Counter(r["execution"] for r in support)=={"model":110,"same_b3":8,"exp012":12,"excluded":8}
    assert Counter(r["status"] for r in support)=={"ok":130,"infeasible":8}
    assert len([r for r in entries if r["arithmetic"]=="value" and r["status"]=="ok"])==22
    archive,history=raw_history(args.replay)
    args.output.mkdir(parents=True,exist_ok=False)
    write_csv(args.output/"condition-manifest.csv",entries)
    write_csv(args.output/"context-summary.csv",contexts)
    write_csv(args.output/"prediction-audit.csv",prediction)
    write_json(args.output/"final-audit.json",dict(status="pass",frozen_sha256=FROZEN,total_conditions=len(entries),
        observed_support=dict(Counter(r["execution"] for r in support)),value_passed=22,fanout_zero=len(groups),
        manifests={p:{k:v for k,v in x.items() if k!="manifest"} for p,x in manifests.items()},
        adaptive=adaptive,history=history,archived_json_sha256=archive,representative=comparison,
        replay_manifest=dict(path=(args.replay/"manifest.json").as_posix(),sha256=digest(args.replay/"manifest.json")),
        source_sha256={p.as_posix():digest(p) for p in Path("experiments/exp013").glob("*.py")}))
    print(f"PASS audit {len(entries)} conditions, {len(archive)} archived JSONs, 9 representative decisions",
          flush=True)


if __name__=="__main__":
    main()
