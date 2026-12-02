"""Independent Phase 6-B rollups from the byte-verified Phase 4/5 evidence."""
import argparse
from collections import Counter
import json
from math import isclose
from pathlib import Path
from statistics import mean, median

from .phase4 import csv_read, json_read, write_output
from .phase6 import BASE, TMP, Evidence, evidence_ref, filehash, require
from .phase6_checks import index, raw_rows
from .phase4_models import partition

FORMATS = ("B0","C3","C7")
BUDGETS = (64,512)
SHARED = ("load_assignment_c","schedule","linked_x","quantization")
ENCODE = ("choose","sections","join")


def range_stats(values):
    return dict(min=min(values),median=median(values),max=max(values))


def timings(split, patch, rows, published):
    stages = index(rows,"case","phase")
    def time(case, stage):
        return stages[case,stage]["seconds"]
    base = dict(load_assignment_c=time(patch,"load_assignment_c"),schedule=time(patch,"schedule"),
                linked_x=time(patch,"linked_x"),quantization=time(f"{patch}/F18","quantization"))
    production_common = sum(base.values())
    records, medians = [], {}
    for fmt in FORMATS:
        case = f"{patch}/F18/{fmt}"
        values = []
        for i in (1,2,3):
            by_stage = {stage:time(case,f"{stage}_{i}") for stage in ENCODE}
            encode = sum(by_stage.values())
            values.append(encode)
            pub = published[patch,fmt,str(i)]
            require(isclose(encode+production_common,float(pub["host_preparation_and_encode"]),abs_tol=1e-9),
                    f"{patch}: published host scope")
            require(all(isclose(value,float(pub[k]),abs_tol=1e-9) for k,value in (base | by_stage).items()),
                    f"{patch}: published host stage drift")
            records.append(dict(split=split,patch=patch,format=fmt,repeat=i,**base,**by_stage,
                input_fingerprint=time(patch,"input_fingerprint"),source_audit=time(patch,"source_audit"),
                independent_oracle=time(patch,"independent_F18_oracle"),
                common_validation=time(f"{patch}/F18","common_validation"),
                source_audit_hash=time(case,"source_audit_hash"),software_decode=time(case,f"decode_{i}"),
                decoded_csr=stages.get((case,"decoded_csr"),{}).get("seconds"),
                common_observations=1,additional_schedule_x_quant_encode_s=sum(base[k] for k in SHARED[1:])+encode,
                host_s=production_common+encode,encode_s=encode))
        medians[fmt] = values
    return records,medians


def costs(patch, split, packets, traffic, alignment, ledger, times, prior):
    result = []
    h2d = {fmt:int(packets["F18",fmt]["packet_bytes"]) for fmt in FORMATS}
    require(all(h2d[fmt]==int(packets["F23",fmt]["packet_bytes"]) for fmt in FORMATS),
            "Precision packet sizes differ")
    for fmt,size in h2d.items():
        result.append(dict(split=split,patch=patch,scope="H2D",budget_kib=None,format=fmt,baseline=h2d["B0"],bytes=size))
    trade, capacity = [], []
    for budget in BUDGETS:
        b = str(budget)
        for mode in ("M0","M1"):
            part = partition(budget,mode)
            original = ledger[f"{b}/{mode}"]
            c,p = original["capacity"],original["peak"]
            require((c["total"],c["cache"],c["accumulator"],c["control"])==
                    (part.total,part.cache,part.accumulator,part.control),"Reserve partition drift")
            require(part.reserve+part.cache+part.accumulator==part.total and p["io"]+84<=part.io
                    and p["total"]+84<=part.total and p["accumulator"]<=part.accumulator,"Conservative capacity exceeded")
            capacity.append(dict(split=split,patch=patch,budget_kib=budget,memory=mode,total=part.total,
                reserve=part.reserve,cache=part.cache,accumulator=part.accumulator,model_peak_total=p["total"],
                model_peak_io=p["io"],model_peak_accumulator=p["accumulator"],conservative_peak=p["total"]+84,
                cache_hit=original["events"].get("cache_hit",{}).get("count",0),
                cache_miss=original["events"].get("x_pointer_read",{}).get("count",0),
                cache_evict=original["events"].get("cache_evict",{}).get("count",0),
                spill_read=original["spill_reload"]["read_back_events"],spill_write=original["spill_reload"]["spill_events"]))
        measures = {}
        for fmt in FORMATS:
            mode = "M0" if fmt=="B0" else "M1"
            r = traffic[b,mode,fmt,"B"]
            a = alignment[b,mode,fmt]
            logical = int(r["kernel_bytes"])
            measures[fmt] = {"kernel":logical, "kernel_map":logical+int(r["map_lookup_bytes"])}
            packet = packets["F18",fmt]
            ends = [int(x) for x in packet["section_offsets"].split(":")]
            sched = ends[-1]-ends[-2]
            for granule in (16,64):
                for layout in ("packed","section"):
                    extra = ((ends[-1]+granule-1)//granule*granule-ends[-2]//granule*granule-sched
                             if layout=="packed" else (-sched)%granule)
                    measures[fmt][f"kernel_align_{layout}{granule}"] = (logical-int(r["x_payload"])-int(r["x_pointer"])
                          +int(a[f"x_amplified_{layout}{granule}"])+extra)
        for fmt,m in measures.items():
            for key,val in m.items():
                result.append(dict(split=split,patch=patch,scope=key,budget_kib=budget,format=fmt,
                                   baseline=measures["B0"][key],bytes=val))
        c3,c7 = (traffic[b,"M1",n,"B"] for n in ("C3","C7"))
        dh,dp,dk = (int(c3[k])-int(c7[k]) for k in ("h2d_bytes","preload_bytes","kernel_bytes"))
        serial = dh/8e6+(dp+dk)/16e6
        delta = 1000*(median(times["C7"])-median(times["C3"]))
        paired = [(b_-a)*1000 for a,b_ in zip(times["C3"],times["C7"],strict=True)]
        saved = prior[patch,b]
        for k,val in (("optimistic_serial_bound_ms" if split=="development" else "optimistic_serial_ms",serial),
                      ("host_encode_delta_ms" if split=="development" else "additional_host_encode_ms",delta),
                      ("host_paired_min_ms" if split=="development" else "paired_min_ms",min(paired)),
                      ("host_paired_max_ms" if split=="development" else "paired_max_ms",max(paired))):
            require(isclose(float(saved[k]),val,abs_tol=1e-9),"Reported C3/C7 trade-off")
        trade.append(dict(split=split,patch=patch,budget_kib=budget,h2d_gain_bytes=dh,dma_gain_bytes=dp,
                          kernel_gain_bytes=dk,serial_saving_ms=serial,encode_delta_ms=delta,
                          paired_min_ms=min(paired),paired_max_ms=max(paired),straddles=min(paired)<=serial<max(paired)))
    return result,trade,capacity


def aggregate(rows):
    groups = {}
    for r in rows:
        for split in (r["split"],"all"):
            groups.setdefault((split,r["scope"],r["budget_kib"],r["format"]),[]).append(r)
    stats = []
    for (split,scope,budget,fmt),items in groups.items():
        base, size = (sum(r[k] for r in items) for k in ("baseline","bytes"))
        pct = [100*(r["baseline"]-r["bytes"])/r["baseline"] for r in items]
        require(len(items)=={"development":4,"held_out":5,"all":9}[split],"Aggregate denominator drift")
        stats.append(dict(split=split,scope=scope,budget_kib=budget,format=fmt,patches=len(items),
            baseline_bytes=base,bytes=size,saving_bytes=base-size,min_pct=min(pct),max_pct=max(pct),
            mean_patch_pct=mean(pct),weighted_pct=100*(base-size)/base))
    return stats


def run(out):
    root=BASE/"phase6"
    source=Evidence(root/"evidence.zip")
    audit=json_read(root/"audit.json")
    evidence_man=json_read(root/"evidence-manifest.json")
    require(len(evidence_man["files"])==62 and sum(audit["manifest_families"].values())==547,"Prior audit changed")
    timing, measures, trade, capacity = [],[],[],[]
    phases={}
    for phase,split in ((4,"development"),(5,"held_out")):
        saved=BASE/f"phase{phase}"
        published=index(csv_read(saved/"timing.csv"),"patch","format","repeat")
        prior=index([r for r in csv_read(saved/"break-even.csv") if r["pcie_assumed_gbs"]=="8" and
                      (phase==5 or r["memory"]=="M1")],"patch","budget_kib")
        state=Counter()
        for patch in json_read(saved/"validation.json"):
            raw=TMP/f"exp014-phase{phase}"/patch
            p,t,a,v,r = (source.read(raw/name) for name in ("packets.csv","traffic.csv","alignment.csv","validation.json","run.json"))
            v=json.loads(v)
            rows,times=timings(split,patch,json.loads(r)["profile"],published)
            timing.extend(rows)
            values,trades,caps=costs(patch,split,index(raw_rows(p),"precision","format"),
                     index(raw_rows(t),"budget_kib","memory","format","route"),
                     index(raw_rows(a),"budget_kib","memory","format"),v["ledgers"],times,prior)
            measures.extend(values)
            trade.extend(trades)
            capacity.extend(caps)
            state["direct_csr"]+=len(v["csr"])
            state["trace"]+=len(v["ledgers"])
            state["B"]+=sum(x["route"]=="B" for x in raw_rows(t))
            for record in v["model_validation" if phase==4 else "models"].values():
                state["full" if record["evidence"]=="executed_full_value" else "reused"]+=1
            state["packets"]+=len(raw_rows(p))
            state["fallback"]+=sum(x.get("fallback")=="True" or bool(x.get("fallback_reason")) for x in raw_rows(p))
            for failure in v.get("failures",{}).values():
                state[failure["status"]]+=1
        phases[split]=dict(state)
        require(all(state[k]==audit["counted_conditions"][str(phase)][k]
                    for k in ("packets","direct_csr","trace","B","full","reused")),"Audit counts drift")
    require(max(r["conservative_peak"] for r in capacity if (r["split"],r["memory"],r["budget_kib"])
                ==("held_out","M1",64))==57482,"Held-out 64 KiB peak")
    require(max(r["conservative_peak"] for r in capacity if (r["split"],r["memory"],r["budget_kib"])
                ==("held_out","M1",512))==172528,"Held-out 512 KiB peak")
    summary=aggregate(measures)
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in (("host-stages",timing),("per-condition",measures),("aggregate",summary),
                      ("trade-off",trade),("capacity",capacity)):
        write_output(out,name+".csv",rows)
    write_output(out,"scope-audit.json",dict(source_sha256=filehash(Path(__file__).read_bytes()),
                 prior_manifest_sha256=filehash((root/"condition-manifest.csv").read_bytes()),
                 prior_zip_sha256=evidence_man["zip_sha256"],counts=phases,shared_stage_observations_per_patch=1,
                 c3_format_encode_ranges_s={split:range_stats([median([r["encode_s"] for r in timing
                     if (r["patch"],r["format"])==(patch,"C3")]) for patch in
                     {r["patch"] for r in timing if r["split"]==split}]) for split in phases}))
    print("Verified 9 patches, original stages, ledger/packet rollups and both SRAM partitions.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    run(parser.parse_args().output)


if __name__=="__main__":
    main()
