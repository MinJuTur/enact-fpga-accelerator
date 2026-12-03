"""Assemble the frozen evaluation matrix and aggregate distinct packet/traffic scopes."""
import argparse
from html import escape
from pathlib import Path
from statistics import mean, median

from experiments.exp012.validation import digest
from .phase4 import csv_read, json_read, write_output
from .phase5 import ROOT, ids, verify_protocol


def read_optional(path):
    return csv_read(path) if path.exists() else []


def timing_rows(patch, profile, formats, repeats, packets):
    entries = {(r["case"],r["phase"]):r for r in profile}
    if (patch,"linked_x") not in entries or (f"{patch}/F18","quantization") not in entries:
        return []
    shared = {stage:entries[patch,stage]["seconds"] for stage in (
        "load_assignment_c","schedule","linked_x","input_fingerprint","source_audit")}
    for stage in ("quantization","common_validation"):
        if (f"{patch}/F18",stage) not in entries:
            return []
        shared[stage] = entries[f"{patch}/F18",stage]["seconds"]
    host = sum(shared[k] for k in ("load_assignment_c","schedule","linked_x","quantization"))
    valid = {r["format"] for r in packets if r["precision"]=="F18"}
    rows = []
    for fmt in formats:
        if fmt not in valid:
            continue
        label = f"{patch}/F18/{fmt}"
        audit = entries[label,"source_audit_hash"]["seconds"]
        for i in range(1,repeats+1):
            run = {stage:entries[label,f"{stage}_{i}"] for stage in ("choose","sections","join","decode")}
            encode = sum(run[k]["seconds"] for k in ("choose","sections","join"))
            rows.append(dict(patch=patch,format=fmt,repeat=i,**shared,
                             **{k:r["seconds"] for k,r in run.items()},
                             source_audit_hash=audit,encode=encode,host_preparation_and_encode=host+encode,
                             host_plus_common_validation=host+encode+shared["common_validation"],
                             format_peak_sampled_rss=max(r["sampled_peak_rss_bytes"] for r in run.values()),
                             shared_peak_sampled_rss=max(entries[patch,k]["sampled_peak_rss_bytes"]
                                                        for k in ("load_assignment_c","schedule","linked_x"))))
    return rows


def budget_row(patch, budget, mode, record, model):
    e = record["events"]
    return dict(patch=patch,budget_kib=budget,memory=mode,evidence=model["evidence"],
                archive=model["archive"],archive_sha256=model["archive_sha256"],trace_sha256=model["trace_sha256"],
                **{k:e.get(k,{}).get("count",0) for k in (
                    "cache_hit","adjacent_hit","cache_evict","cache_fill","streamed_edge","x_pointer_read",
                    "zero_edge_skip")},
                spill_read_events=e.get("partial_read",{}).get("count",0),
                spill_write_events=e.get("partial_write",{}).get("count",0),
                kernel_bytes=record["kernel_dram_total_bytes"],**record["breakdown"],
                peak_cache=record["peak"]["cache"],peak_staging=record["peak"]["staging"],
                peak_accumulator=record["peak"]["accumulator"],peak_model_total=record["peak"]["total"],
                conservative_peak=model["conservative_peak"],io_peak=record["peak"]["io"],
                capacity_checks=record["capacity_checks"],output_nnz=model["model_csr"]["output_nnz"])


def timing_summary(rows,patches,formats):
    result = []
    for patch in patches:
        for fmt in formats:
            repeats = [r for r in rows if (r["patch"],r["format"])==(patch,fmt)]
            if not repeats:
                continue
            stats = {}
            for name in ("choose","sections","join","encode","decode","host_preparation_and_encode"):
                timings = [r[name] for r in repeats]
                stats.update({f"{name}_min_s":min(timings),f"{name}_median_s":median(timings),
                              f"{name}_max_s":max(timings)})
            result.append(dict(patch=patch,format=fmt,repeats=len(repeats),**stats,
                               peak_sampled_rss=max(max(r["format_peak_sampled_rss"],r["shared_peak_sampled_rss"])
                                                    for r in repeats)))
    return result


def outcome(failures,*keys):
    return next((failures[key] for key in keys if key in failures),
                {"status":"unverified","detail":"Missing or unverified prerequisite"})


def condition(patch,family,precision,budget,mode,fmt,evidence,success,issue,path):
    return dict(patch=patch,family=family,precision=precision,budget_kib=budget,memory=mode,format=fmt,
                status="pass" if success else issue["status"],detail="" if success else issue["detail"],
                evidence=evidence if success else "",raw_evidence=path)


def range_summary(dataset,scope,fmt,budget,records,expected):
    values = [100*(b-c)/b for b,c in records]
    bs = sum(b for b,_ in records)
    cs = sum(c for _,c in records)
    complete = len(records)==expected
    return dict(dataset=dataset,scope=scope,format=fmt,budget_kib=budget,passed=len(records),
                planned=expected,baseline_bytes=bs if complete else None,
                candidate_bytes=cs if complete else None,
                min_pct=min(values) if complete else None,max_pct=max(values) if complete else None,
                mean_patch_pct=mean(values) if complete else None,
                total_weighted_pct=100*(bs-cs)/bs if complete else None)


def aggregate(packets, main, formats, budgets, patches):
    dev = ROOT/"results/exp014/phase4"
    dp = read_optional(dev/"packets.csv")
    dt = [r for r in read_optional(dev/"traffic.csv") if r["route"]=="B"]
    out = []
    for dataset, ps, ts, size in (("development",dp,dt,4),("held_out",packets,main,len(patches))):
        bytes_ = {(r["patch"],r["format"]):int(r["packet_bytes"]) for r in ps if r["precision"]=="F18"}
        for fmt in formats[1:]:
            pairs = [(base,bytes_[patch,fmt]) for (patch,f),base in bytes_.items()
                     if f==formats[0] and (patch,fmt) in bytes_]
            out.append(range_summary(dataset,"H2D",fmt,None,pairs,size))
            for budget in budgets:
                for scope in ("kernel_vs_M0_B0","kernel_vs_M1_B0","kernel_map_vs_M0_B0"):
                    rows = [r for r in ts if r["format"]==fmt and int(r["budget_kib"])==budget
                            and r["memory"]=="M1" and r.get("kernel_bytes")]
                    values = []
                    for r in rows:
                        if scope=="kernel_map_vs_M0_B0":
                            base = next(x for x in ts if x["patch"]==r["patch"] and int(x["budget_kib"])==budget
                                        and (x["format"],x["memory"])==("B0","M0"))
                            b,c = base["kernel_including_map_sensitivity"],r["kernel_including_map_sensitivity"]
                        else:
                            field = "baseline_M0_kernel" if scope=="kernel_vs_M0_B0" else "same_partition_B0_kernel"
                            b,c = r[field],r["kernel_bytes"]
                        values.append((int(b),int(c)))
                    out.append(range_summary(dataset,scope,fmt,budget,values,size))
    return out


def break_even(main,timing,patches,budgets):
    result = []
    for patch in patches:
        times = {fmt:[float(r["encode"])*1000 for r in timing if r["patch"]==patch and r["format"]==fmt]
                 for fmt in ("C3","C7")}
        if not all(times.values()):
            continue
        host = median(times["C7"])-median(times["C3"])
        paired = [b-a for a,b in zip(times["C3"],times["C7"],strict=True)]
        for budget in budgets:
            rows = {r["format"]:r for r in main if r["patch"]==patch and int(r["budget_kib"])==budget
                    and r.get("kernel_bytes")}
            if not {"C3","C7"} <= rows.keys():
                continue
            c3,c7 = rows["C3"],rows["C7"]
            h,p,k = (int(c3[field])-int(c7[field]) for field in ("h2d_bytes","preload_bytes","kernel_bytes"))
            for bp,bd in ((4,8),(8,16),(16,32)):
                hms,pms,kms = h/(bp*1e6),p/(bd*1e6),k/(bd*1e6)
                serial = hms+pms+kms
                result.append(dict(patch=patch,budget_kib=budget,pcie_assumed_gbs=bp,dram_assumed_gbs=bd,
                                   h2d_gain_bytes=h,preload_gain_bytes=p,kernel_gain_bytes=k,
                                   h2d_ms=hms,preload_ms=pms,kernel_ms=kms,optimistic_serial_ms=serial,
                                   additional_host_encode_ms=host,paired_min_ms=min(paired),paired_max_ms=max(paired),
                                   residual_decoder_budget_ms=serial-host,
                                   host_median_below_serial_bound=host<=serial,
                                   paired_range_straddles_bound=min(paired)<=serial<max(paired)))
    return result


def alignment_comparison(main, alignment, packets):
    prices = {(r["patch"],int(r["budget_kib"]),r["memory"],r["format"]):r for r in alignment}
    sections = {(r["patch"],r["format"]):r for r in packets if r["precision"]=="F18"}
    result = []
    totals = {}
    for row in main:
        if not row.get("kernel_bytes"):
            continue
        patch, budget, fmt = row["patch"], int(row["budget_kib"]), row["format"]
        detail = prices[patch,budget,row["memory"],fmt]
        packet = sections[patch,fmt]
        logical_x = int(row["x_payload"])+int(row["x_pointer"])
        for width in (16,64):
            for location in ("packed","section"):
                x = int(detail[f"x_amplified_{location}{width}"])
                schedule = int(packet[f"schedule_packed{width}_overfetch" if location=="packed" else
                                      f"schedule_section{width}_padding"])
                cost = int(row["kernel_bytes"])-logical_x+x+schedule
                key = (patch,budget,width,location)
                if fmt=="B0":
                    totals[key] = cost
                baseline = totals[key]
                result.append(dict(patch=patch,budget_kib=budget,format=fmt,memory=row["memory"],
                                   granule_bytes=width,section_layout=location,modeled_x_and_pointer=x,
                                   schedule_overfetch=schedule,modeled_kernel_bytes=cost,
                                   corresponding_B0_bytes=baseline,gain_pct=100*(baseline-cost)/baseline,
                                   scope="independent_requests_no_coalescing_no_map_granule"))
    return result


def chart(out,main,packets,patches):
    p = {(r["patch"],r["format"]):int(r["packet_bytes"]) for r in packets if r["precision"]=="F18"}
    m = {(r["patch"],int(r["budget_kib"]),r["format"]):float(r["kernel_gain_pct"])
         for r in main if r.get("kernel_bytes")}
    colors = {"C3":"#126975","C7":"#b85635"}
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1030" height="400" viewBox="0 0 1030 400">',
           '<rect width="1030" height="400" fill="white"/>',
           '<g font-family="Arial,sans-serif" fill="#18232e" font-size="13">',
           '<text x="24" y="32" font-size="22" font-weight="bold">EXP-014 held-out savings</text>']
    for i, (title,budget) in enumerate((("Packed H2D",None),("Kernel DRAM · 64 KiB",64),("Kernel DRAM · 512 KiB",512))):
        x=24+i*336
        svg.append(f'<text x="{x}" y="73" font-size="16" font-weight="bold">{escape(title)}</text>')
        for tick in (0,10,20,30,40):
            tx=x+76+tick*5
            svg.append(f'<path d="M{tx} 88 V332" stroke="#e0e6ea"/>'
                       f'<text x="{tx}" y="351" text-anchor="middle">{tick}%</text>')
        for j,patch in enumerate(patches):
            y=101+j*47
            svg.append(f'<text x="{x}" y="{y+14}">{escape(patch)}</text>')
            for n,(fmt,color) in enumerate(colors.items()):
                if budget is None:
                    value = 100*(1-p[patch,fmt]/p[patch,"B0"]) if (patch,fmt) in p and (patch,"B0") in p else None
                else:
                    value = m.get((patch,budget,fmt))
                if value is not None:
                    svg.append(f'<rect x="{x+76}" y="{y+14*n}" width="{max(value,0)*5:.2f}" height="10" fill="{color}">'
                               f'<title>{fmt}: {value:.2f}%</title></rect>')
    svg.append('<text x="25" y="382">C3 (teal), C7 (orange). F18. Kernel uses B/M1 vs B0/M0, legacy map assumption.</text></g></svg>')
    (out/"comparison.svg").write_text("\n".join(svg)+"\n",encoding="utf-8",newline="\n")


def collate(source,out):
    protocol,proof = verify_protocol()
    out.mkdir(parents=True,exist_ok=False)
    patches,budgets,formats = protocol["patches"],protocol["budgets_kib"],ids(protocol)
    packets,traffic,alignment,validation,profiles,timing,models,manifest,main = [],[],[],{},{},[],[],[],[]
    source_ref = source.resolve()
    source_label = source_ref.relative_to(ROOT).as_posix() if source_ref.is_relative_to(ROOT) else "<raw-output>"
    for patch in patches:
        folder=source/patch
        raw = f"{source_label}/{patch}/"
        v=json_read(folder/"validation.json") if (folder/"validation.json").exists() else {"failures":{}}
        available={name:digest(folder/name) for name in (
            "packets.csv","traffic.csv","alignment.csv","validation.json","run.json") if (folder/name).exists()}
        if available.get("run.json"):
            run=json_read(folder/"run.json")
            if run["integrity"]!=proof:
                raise ValueError("Run and current frozen evidence differ")
            profiles[patch]=run
        validation[patch]=v|{"raw_sha256":available,"raw_location":raw}
        failures=v["failures"]
        ps,ts,al=(read_optional(folder/f"{k}.csv") for k in ("packets","traffic","alignment"))
        packet_baseline = {r["precision"]:int(r["packet_bytes"]) for r in ps if r["format"]==formats[0]}
        for item in ps:
            base=packet_baseline.get(item["precision"])
            gain=base-int(item["packet_bytes"]) if base is not None else None
            schedule_bytes=int(item["edges"])+int(item["run_headers"])
            item.update(baseline_packet_bytes=base,h2d_gain_bytes=gain,
                        h2d_gain_pct=100*gain/base if base is not None else None,
                        schedule_section16_padding=(-schedule_bytes)%16,
                        schedule_section64_padding=(-schedule_bytes)%64)
        packets.extend(ps)
        traffic.extend(ts)
        alignment.extend(al)
        timing.extend(timing_rows(patch,profiles.get(patch,{}).get("profile",[]),formats,
                                  protocol["host_timing"]["repeats"],ps))
        for f in ("F18","F23"):
            for fmt in formats:
                row=next((r for r in ps if (r["precision"],r["format"])==(f,fmt)),None)
                evidence="actual_round_trip_and_decoded_oracle" if f=="F18" else "actual_round_trip_input_only"
                manifest.append(condition(patch,"packet",f,None,None,fmt,evidence,row,
                                          outcome(failures,f"{f}/{fmt}",f,"input"),raw+"packets.csv"))
        for budget in budgets:
            for memory in ("M0","M1"):
                key=f"{budget}/{memory}"
                model=v.get("models",{}).get(key)
                if model:
                    models.append(budget_row(patch,budget,memory,v["ledgers"][key],model))
                manifest.append(condition(patch,"value_control","F18",budget,memory,"B0",
                                          model["evidence"] if model else "",model,
                                          outcome(failures,key,"input"),raw+"validation.json"))
            for fmt in formats:
                memory="M0" if fmt=="B0" else "M1"
                key=f"{budget}/{memory}"
                row=next((r for r in ts if (r["budget_kib"],r["memory"],r["format"],r["route"])==
                          (str(budget),memory,fmt,"B")),None)
                base=next((r for r in ts if (r["budget_kib"],r["memory"],r["format"],r["route"])==
                           (str(budget),"M0","B0","B")),None)
                ok=row and base
                state=condition(patch,"primary","F18",budget,memory,fmt,
                                row["evidence"] if row else "",ok,
                                outcome(failures,f"{key}/{fmt}",key,f"F18/{fmt}","F18","input"),raw+"traffic.csv")
                manifest.append(state)
                map_base=int(base["kernel_including_map_sensitivity"]) if ok else None
                main.append(dict(patch=patch,budget_kib=budget,format=fmt,memory=memory,
                                 status=state["status"],detail=state["detail"],
                                 h2d_gain_pct=100*(1-int(row["h2d_bytes"])/int(base["h2d_bytes"])) if ok else None,
                                 same_partition_kernel_gain_pct=100*int(row["format_gain_bytes"])/int(row["same_partition_B0_kernel"]) if ok else None,
                                 kernel_map_gain_pct=100*(1-int(row["kernel_including_map_sensitivity"])/map_base) if ok else None,
                                 **({k:v for k,v in row.items() if k not in ("patch","budget_kib","format","memory")} if ok else {})))
    if len(main)!=protocol["matrix"]["f18_main_patch_budget_format_conditions"]:
        raise ValueError("Matrix disagrees with protocol")
    keys = dict.fromkeys(k for r in main for k in r)
    main = [{k:r.get(k) for k in keys} for r in main]
    totals=aggregate(packets,main,formats,budgets,patches)
    comparisons=break_even(main,timing,patches,budgets)
    aligned=alignment_comparison(main,alignment,packets)
    for name,rows in (("packets",packets),("traffic",traffic),("alignment",alignment),("timing",timing),
                      ("baseline-ledgers",models),("condition-manifest",manifest),("primary",main),
                      ("development-held-out",totals),("break-even",comparisons),("alignment-comparison",aligned),
                      ("timing-summary",timing_summary(timing,patches,formats))):
        if rows:
            write_output(out,f"{name}.csv",rows)
    write_output(out,"validation.json",validation)
    write_output(out,"run.json",dict(protocol_integrity=proof,report_source_sha256=digest(Path(__file__)),patches=profiles))
    chart(out,main,packets,patches)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    collate(args.source,args.output)


if __name__=="__main__":
    main()
