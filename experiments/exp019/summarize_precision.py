"""Check Phase 2-B checkpoints and generate compact reproducibility tables."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from .input_audit import REPO, write_json
from .phase2a import read
from .summarize_audit import write_csv


FRACTIONS = range(8, 25)
HISTORICAL = {14: (24,42,32,22,17),16:(37,42,34,30,9),17:(39,42,37,34,6),
              18:(42,42,38,38,5),20:(42,42,40,40,2),22:(42,42,41,41,1),23:(42,42,42,42,0)}


def stable(obj):
    return {k:v for k,v in obj.items() if k != "seconds"}


def storage(inputs, metrics, fp32):
    audit = [v["audit"] for v in inputs.values()]
    x = sum((row["bins"]+1)*4 + row["x_nnz"]*4 for row in audit)
    wp = sum((row["geometry_cells"]+1)*4 for row in audit)
    yn = {"FP32":sum(row["nnz"] for row in fp32)}
    for f in (18,23):
        yn[f"F{f}"] = sum(row["nnz"] for row in metrics if row["f"]==f)
    edges = sum(row["edges"] for row in audit)
    rows = []
    for label, weight, value, historical in (("FP32",4,4,0),("F18",3,4,-.22),
                                             ("F23",3,5,7.20),("F23",3,8,29.46)):
        w = wp+edges*(4+weight)
        y = wp+yn[label]*(2+value)
        rows.append(dict(format=label,weight_bytes=weight,value_bytes=value,x_bytes=x,w_bytes=w,
                         y_bytes=y,total_bytes=x+w+y,output_nnz=yn[label],historical_percent=historical))
    base = rows[0]["total_bytes"]
    for row in rows:
        row["percent_vs_fp32"] = 100*(row["total_bytes"]/base-1)
    return rows


def historical_table(audits, summaries, sweep, enact, fp32, storage_rows, minimum):
    rows=[]

    def add(name, reported, measured, status=None, note=""):
        rows.append(dict(metric=name,reported=reported,measured=measured,
                         status=status or ("MATCH" if reported==measured else "DIFFERENT"),note=note))

    for metric, old, new in (
        ("patches",42,len(audits)),("reference_cells",317101,sum(r["reference_cells"] for r in audits)),
        ("h5_bins",8731400,max(r["h5_bins"] for r in audits)),
        ("contributions",168144117,sum(r["contributions"] for r in audits)),
        ("count_max",439,max(r["count_max"] for r in audits)),
        ("patches_count_over_255",9,sum(r["count_over_255"]>0 for r in audits)),
        ("counts_over_255",32,sum(r["count_over_255"] for r in audits)),
        ("unit_bound",2024,max(r["unit_bound"] for r in audits)),
        ("ENACT_pass",42,sum(r["pass"] for r in enact)),
    ):
        add(metric,old,new)
    value=max(r["max_abs"] for r in enact)
    add("ENACT_max_abs","2.0e-11",value,"ROUNDED_MATCH" if format(value,".1e")=="2.0e-11" else "DIFFERENT",
        "1,089 aligned features")
    for f, vals in HISTORICAL.items():
        row=next(r for r in summaries if r["f"]==f)
        add(f"F{f}_C2",vals[0],row["c2_pass"])
        add(f"F{f}_C3",vals[1],row["c3_pass"])
        for key,v in zip(("C4","C2_to_C4","C4_changed_cells"),vals[2:]):
            add(f"F{f}_{key}",v,None,"BLOCKED","Historical C4 scoring contract unavailable")
    for key,f in (("c2",18),("c3",11),("c4",23),("c1_to_c4",23)):
        add(f"{key}_persistent_min_F",f,minimum.get(key,{}).get("persistent"),
            "BLOCKED" if key in ("c4","c1_to_c4") else None)
    f16=next(r for r in summaries if r["f"]==16)
    add("F16_C2_worst","6.4e-4",f16["max_cell_relative"],
        "ROUNDED_MATCH" if format(f16["max_cell_relative"],".1e")=="6.4e-04" else "DIFFERENT")
    add("F16_C3_lost_max","2.6e-5",f16["lost_max"],
        "ROUNDED_MATCH" if format(f16["lost_max"],".1e")=="2.6e-05" else "DIFFERENT")
    add("F16_C2_failing_cells",5,f16["c2_fail_cells"])
    for f, expected in {
        8:("0.489","2.2e-4","0.99","7.1e-3"),12:("0.0200","1.4e-5","0.25","2.7e-4"),
        14:("5.1e-3","3.5e-6","0.13","8.3e-5"),16:("9.4e-4","8.8e-7","0.084","2.0e-5"),
        20:("7.8e-5","5.5e-8","0.013","1.4e-6")}.items():
        from decimal import Decimal
        row=next(r for r in sweep if r["patch"]=="patch_3_2" and r["f"]==f)
        vals=(row["max_abs"],row["relative_l1"],100*row["lost_fraction"],row["max_cell_relative"])
        for metric,old,new in zip(("max_abs","relative_l1","lost_percent","c2_max"),expected,vals):
            reported=Decimal(old)
            rounded=Decimal(str(new)).quantize(Decimal(1).scaleb(reported.as_tuple().exponent))
            add(f"patch_3_2_F{f}_{metric}",old,new,"ROUNDED_MATCH" if rounded==reported else "DIFFERENT")
    p32=next(r for r in fp32 if r["patch"]=="patch_3_2")
    add("patch_3_2_FP32_max_abs","6.7e-5",p32["max_abs"],"SETTING_DIFF",
        "Historical FP32 summation order unavailable")
    initial=next(r for r in sweep if r["patch"]=="patch_3_2" and r["f"]==16)
    add("patch_3_2_F16_lost_max","1.3e-5",initial["lost_max"],
        "ROUNDED_MATCH" if format(initial["lost_max"],".1e")=="1.3e-05" else "DIFFERENT")
    for row in storage_rows[1:]:
        new, old=row["percent_vs_fp32"], row["historical_percent"]
        add(f"storage_{row['format']}_{row['value_bytes']}B_percent",old,new,
            "ROUNDED_MATCH" if round(new,2)==old else "SETTING_DIFF",
            "Explicit canonical CSR with measured support; historical pointer/index scope incomplete")
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=Path,required=True)
    parser.add_argument("--replay",type=Path,nargs="+",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    manifests=[read(f) for directory in [args.run,*args.replay] for f in directory.glob("manifest-*.json")]
    assert manifests and all(not m["failures"] for m in manifests)
    assert len({m["signature"] for m in manifests})==1
    inputs={p.name:read(p/"input.json") for p in sorted(args.run.glob("patch_*"))}
    assert len(inputs)==42
    sweep=[read(args.run/p/f"f{f}.json") for p in inputs for f in FRACTIONS]
    assert len(sweep)==714
    fp32=[read(args.run/p/"fp32.json") for p in inputs]
    audit=[v["audit"] for v in inputs.values()]
    enact=[{"patch":p,**v["enact"]} for p,v in inputs.items()]
    geometry=[{"patch":p,**{k:v for k,v in item["geometry"].items() if k!="fp64"},
               **{f"fp64_{k}":v for k,v in item["geometry"]["fp64"].items()}}
              for p,item in inputs.items()]
    summaries=[]
    for f in FRACTIONS:
        r=[row for row in sweep if row["f"]==f]
        summaries.append(dict(f=f,c1_pass=sum(x["c1"] for x in r),c2_pass=sum(x["c2"] for x in r),
            c3_pass=sum(x["c3"] for x in r),c4="BLOCKED",joint_c1_c3=sum(x["c1"] and x["c2"] and x["c3"] for x in r),
            max_abs=max(x["max_abs"] for x in r), max_relative_l1=max(x["relative_l1"] or 0 for x in r),
            max_cell_relative=max(x["max_cell_relative"] for x in r),max_cell_abs=max(x["max_cell_abs"] for x in r),
            lost_max=max(x["lost_max"] for x in r),lost=sum(x["lost"] for x in r),
            lost_sum=sum(x["lost_sum"] for x in r),gained=sum(x["gained"] for x in r),
            c2_fail_cells=sum(x["c2_fail_cells"] for x in r),changed_q=sum(x["changed_q"] for x in r)))
    minimum={}
    for key,column in (("c1","c1_pass"),("c2","c2_pass"),("c3","c3_pass"),("c1_to_c3","joint_c1_c3")):
        minimum[key]=dict(first=next((r["f"] for r in summaries if r[column]==42),None),
            persistent=next((r["f"] for i,r in enumerate(summaries)
                             if all(s[column]==42 for s in summaries[i:])),None))
    outputs=[]
    for patch in inputs:
        compare=read(args.run/patch/"tradeoff.json")
        a,b=(read(args.run/patch/f"f{f}.json") for f in (18,23))
        g0a,g0b=(read(args.run/patch/f"g0-f{f}.json") for f in (18,23))
        row={k:v for k,v in compare.items() if k not in ("signature","c2","c3")}
        for f,x,alt in ((18,a,g0a),(23,b,g0b)):
            for k in ("max_abs","relative_l1","max_cell_relative","lost","lost_max","nnz","c1","c2","c3"):
                row[f"f{f}_{k}"]=x[k]
            row[f"g0f{f}_integer_equal"]=alt["integer_equal"]
            for c in ("c1","c2","c3"):
                row[f"g0f{f}_{c}"]=alt[c]
        outputs.append(row)
    replay=[]
    for path in args.replay:
        for p in sorted(path.glob("patch_*/f*.json")):
            if not p.stem[1:].isdigit():
                continue
            observed=stable(read(p))
            baseline=stable(read(args.run/p.parent.name/p.name))
            assert observed==baseline,(p.parent.name,p.name)
            replay.append({"patch":p.parent.name,"f":observed["f"],"matched":True,
                           "sha256":hashlib.sha256(json.dumps(observed,sort_keys=True).encode()).hexdigest()})
    assert all((p,f) in {(x["patch"],x["f"]) for x in replay}
               for p in ("patch_3_2","patch_1_4","patch_1_1") for f in (18,23))
    storage_rows=storage(inputs,sweep,fp32)
    hist=historical_table(audit,summaries,sweep,enact,fp32,storage_rows,minimum)
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in (("input-audit",audit),("geometry-rule-comparison",geometry),
                      ("enact-reference-validation",enact),("precision-summary",summaries),
                      ("fp32-comparison",fp32),("f18-f23-comparison",outputs),
                      ("historical-comparison",hist),("storage-tradeoff",storage_rows)):
        write_csv(out/f"{name}.csv",rows)
    write_csv(out/"precision-sweep.csv",[{k:v for k,v in r.items() if k not in ("cell_cases","loss_cases")}
                                        for r in sweep])
    write_csv(out/"error-cases.csv", [{"patch":r["patch"],"f":r["f"],"kind":kind,
                                     "detail":json.dumps(case,separators=(",",":"))}
                                    for r in sweep for kind in ("cell_cases","loss_cases")
                                    for case in r[kind]])
    write_json(out/"minimum-f.json",minimum)
    write_json(out/"input-fingerprints.json",{p:{k:v for k,v in r.items()
        if k not in ("geometry","enact","audit","prepare_seconds")} for p,r in inputs.items()})
    write_json(out/"reproducibility.json",replay)
    write_json(out/"manifest.json",{"runs":manifests,
        "publication_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "patch_process_metrics":[read(args.run/p/"complete.json") for p in inputs]})
    source=REPO/"experiments/exp019/phase2b_protocol.json"
    (out/"protocol.json").write_bytes(source.read_bytes())
    write_json(out/"assumptions.json",read(source))


if __name__=="__main__":
    main()
