"""Generate publication figures and EXP-015 inputs from audited EXP-014 evidence."""
import argparse
from hashlib import sha256
from html import escape
from pathlib import Path

from .phase4 import csv_read, json_read, write_output
from .phase6 import BASE, ROOT, require

FORMATS = ("B0","C3","C7")
PHASE6 = BASE/"phase6"
SUPPLEMENT = PHASE6/"supplement"
COLORS = ("#576b80","#167a78","#bf5936","#725799")


def figure(path, title, note, patches, panels):
    """Draw horizontal, zero-based bars, with a signed scale for time deltas."""
    height = 110+len(patches)*31
    width = 130+len(panels)*345
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             f'<rect width="{width}" height="{height}" fill="white"/>',
             '<g font-family="Arial,sans-serif" fill="#182532" font-size="12">',
             f'<text x="18" y="26" font-weight="bold" font-size="19">{escape(title)}</text>',
             f'<text x="18" y="48">{escape(note)}</text>']
    for j,(patch,split) in enumerate(patches):
        y=95+j*31
        shade="#edf5f7" if split=="held_out" else "#f6f7f9"
        lines.append(f'<rect x="12" y="{y-1}" width="{width-24}" height="29" rx="2" fill="{shade}"/>'
                     f'<text x="21" y="{y+17}">{escape(patch)} · {"H" if split=="held_out" else "D"}</text>')
    for i,(label,series) in enumerate(panels):
        x=131+i*345
        lines.append(f'<text x="{x}" y="70" font-weight="bold">{escape(label)}</text>')
        values=[s[patch] for _,s in series for patch,_ in patches]
        low=min(0,min(values))
        high=max(0,max(values))
        scale=lambda v:x+(v-low)/(high-low or 1)*280
        z=scale(0)
        lines.append(f'<path d="M{z:.2f} 92 V{height-15}" stroke="#8b98a5"/>')
        for n,(name,series_values) in enumerate(series):
            color=COLORS[n]
            lx=x+n*max(67,325//len(series))
            lines.append(f'<rect x="{lx}" y="80" width="7" height="7" fill="{color}"/>'
                         f'<text x="{lx+10}" y="87" font-size="10">{escape(name)}</text>')
            for j,(patch,_) in enumerate(patches):
                value=series_values[patch]
                end=scale(value)
                y=96+j*31+n*7
                lines.append(f'<rect x="{min(z,end):.2f}" y="{y}" width="{abs(end-z):.2f}" height="5" fill="{color}">'
                             f'<title>{escape(name)} · {value:.6g}</title></rect>'
                             f'<text x="{max(z,end)+3:.2f}" y="{y+5}" font-size="7">{value:.3g}</text>')
    lines.append('</g></svg>')
    with path.open("x",encoding="utf-8",newline="\n") as f:
        f.write("\n".join(lines)+"\n")


def generate(output):
    output.mkdir(parents=True, exist_ok=False)
    source_hashes = {}

    def source(path,reader=csv_read):
        rel=path.relative_to(ROOT).as_posix()
        # Release references are portable across LF/CRLF checkouts.
        source_hashes[rel]=sha256(path.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
        return rel,reader(path)

    _, totals=source(SUPPLEMENT/"aggregate.csv")
    _, per=source(SUPPLEMENT/"per-condition.csv")
    _, trade=source(SUPPLEMENT/"trade-off.csv")
    timing_ref,_=source(SUPPLEMENT/"host-stages.csv")
    _, metrics=source(ROOT/"results/exp011/all/patch_metrics.csv")
    metrics={r["patch"]:r for r in metrics if r["gene_mode"]=="full"}
    patch_index=list(dict.fromkeys((r["patch"],r["split"]) for r in per))
    require(len(patch_index)==9,"Expected 9 distinct patch conditions")
    candidates=[r for r in per if r["scope"]=="H2D"]
    require({r["format"]:int(r["bytes"]) for r in totals if r["split"]=="all" and r["scope"]=="H2D"}==
            dict(B0=166138662,C3=114031644,C7=109271861),"Total input drift")
    rows=[]
    raw_files={}
    for phase,split in ((4,"development"),(5,"held_out")):
        base=BASE/f"phase{phase}"
        packet_ref,packets=source(base/"packets.csv")
        traffic_ref,traffic=source(base/"traffic.csv")
        validation_ref,validation=source(base/"validation.json",json_read)
        alignment_ref,align=source(base/"alignment.csv")
        run_ref,run=source(base/"run.json",json_read)
        for patch,case in validation.items():
            prefix=f"results/tmp/exp014-phase{phase}/{patch}/"
            hashes=run["raw_file_sha256"][patch] if phase==4 else case["raw_sha256"]
            raw_files.update({prefix+name:digest for name,digest in hashes.items()})
        raw={(r["patch"],r["format"]):r for r in packets if r["precision"]=="F18"}
        addresses={(r["patch"],r["budget_kib"],r["memory"],r["format"]):r for r in align}
        m={}
        for row in traffic:
            patch,fmt,budget,mem=(row[k] for k in ("patch","format","budget_kib","memory"))
            if fmt not in FORMATS:
                continue
            key=(patch,budget,mem)
            case=validation[patch]
            ledger=case["ledgers"][f"{budget}/{mem}"]
            check=case["csr"].get(fmt,case["csr"]["B0"])
            p=raw[patch,fmt]
            info=metrics[patch]
            q=check["reference_statistics"]
            require(int(info["unity_edges"])==q["exact_unity"] and q["rounded_unity"]==0,
                    "Cannot derive F18 active unity contributions")
            unity=int(info["unity_contributions"])
            active=int(p["active_contributions"])
            require(active==q["active_contributions"] and 0<=unity<=active and check["passed"],
                    "Unverified contribution or CSR evidence")
            if key not in m:
                model=case["model_validation" if phase==4 else "models"][f"{budget}/{mem}"]
                m[key]=dict(model_evidence=model["evidence"],total_sram_bytes=ledger["capacity"]["total"],
                    peak_total_baseline_bytes=ledger["peak"]["total"],peak_io_bytes=ledger["peak"]["io"],
                    spill_events=ledger["spill_reload"]["spill_events"],
                    reload_events=ledger["spill_reload"]["read_back_events"],
                    **{name:ledger["events"].get(event,{}).get("count",0) for name,event in
                       (("cache_hits","cache_hit"),("cache_misses","x_pointer_read"),
                        ("cache_evictions","cache_evict"),("adjacent_hits","adjacent_hit"),
                        ("oversized_streamed_edges","streamed_edge"))})
            a=addresses[patch,budget,mem,fmt]
            output_row=dict(row)
            for name,value in tuple(output_row.items()):
                if name not in ("patch","memory","format","route","evidence","cache_trace_sha256"):
                    output_row[name]=float(value) if name=="kernel_gain_pct" else int(value)
            rows.append(dict(split=split,arithmetic="F18_value_candidate",**output_row,**m[key],
                primary=(row["route"]=="B" and fmt=="C3" and mem=="M1"),
                packet_bytes=int(p["packet_bytes"]),packet_sha256=p["sha256"],round_trip_status="pass",
                gene_bits=int(p["gene_bits"]),pointer_bits=int(p["pointer_bits"]),
                fallback=False,
                **{k:int(p[k]) for k in ("section16_padding","section64_padding","padding","run_headers")},
                csr_status="pass",csr_evidence="direct_decoded_oracle" if fmt in case["csr"] else "identical_F18_input",
                **{f"csr_{k}_sha256":v for k,v in check["sha256"].items()},
                output_nnz=check["output_nnz"],output_csr_bytes=int(row["output"]),
                raw_contributions=int(p["raw_contributions"]),active_contributions=active,
                active_unity_contributions=unity,active_nonunity_contributions=active-unity,
                inactive_contributions=int(p["raw_contributions"])-active,
                **{k:int(v) for k,v in a.items() if k.startswith("x_amplified_") or k in ("map_probes","miss_lookups")},
                packet_source=packet_ref,traffic_source=traffic_ref,validation_source=validation_ref,
                address_source=alignment_ref,run_source=run_ref,host_timing_source=timing_ref))
        if phase==4:
            ablation=[dict(patch=r["patch"],format=r["format"],packet_bytes=int(r["packet_bytes"]),
                           gain_pct=100*(1-int(r["packet_bytes"])/int(raw[r["patch"],"B0"]["packet_bytes"])))
                      for r in packets if r["precision"]=="F18" and r["format"] in ("C1","C3","C7")]
    require(len(rows)==324 and sum(r["primary"] for r in rows)==18,"Handoff condition coverage")
    write_output(output,"system-inputs.csv",rows)
    write_output(output,"handoff.json",dict(schema_version=1,audited_commit="be7c3e177c2af7a7d1ee5024eac1f50f5647e6e1",
        primary=dict(format="C3",route="B",memory="M1",decoded_x_entry_bytes=6),
        wire=dict(header_bytes=64,endianness="little",gene_bits=16,count_bits=16,entry_bytes=4,
                  entry_offset_bits=32,linked_map_bits=32,edge_bytes=12,padding_bytes=0),
        capacity={"64":dict(total=65536,reserve=1696,decoder=96,cache=15960,accumulator=47880),
                  "512":dict(total=524288,reserve=1696,decoder=96,cache=130648,accumulator=391944)},
        units=dict(byte_columns="bytes",host_stage_times="seconds",bandwidths="decimal GB/s"),
        rows=len(rows),primary_rows=18,system_inputs="system-inputs.csv",host_timing=timing_ref,
        unmeasured={"pcie_gbs":None,"dram_gbs":None,"dma_startup_s":None,"pe_count":None,
                    "pe_rate":None,"decoder_rate":None,"clock_hz":None,"II":None,"fill_drain_s":None,
                    "double_buffer_bytes":None,"contention":None,"overlap":None},
        source_hash_type="SHA-256 of LF-normalized source bytes",sources=source_hashes,
        raw_source_hash_type="SHA-256 of original bytes in Phase 6 evidence.zip",raw_sources=raw_files))
    write_output(output,"summary.csv",totals)
    write_output(output,"development-ablation.csv",ablation)
    def panel(scope,budget,fmt,kind):
        return {r["patch"]:(int(r["bytes"])/1e6 if kind=="MB" else
                    100*(1-int(r["bytes"])/int(r["baseline"]))) for r in per
                if (r["scope"],r["budget_kib"],r["format"])==(scope,budget,fmt)}
    figure(output/"h2d.svg","Actual serialized input by patch","Packed wire bytes; D development, H held out",patch_index,
           [("Packet size (decimal MB)",[(n,panel("H2D","",n,"MB")) for n in FORMATS]),
            ("Savings vs B0 (%)",[(n,panel("H2D","",n,"%")) for n in ("C3","C7")])])
    figure(output/"ablation.svg","Development X layout and schedule ablation","Actual serialized packet sizes; D development",
           [x for x in patch_index if x[1]=="development"],
           [("Savings vs B0 (%)",[(n,{r["patch"]:r["gain_pct"] for r in ablation if r["format"]==n})
                                   for n in ("C1","C3","C7")])])
    figure(output/"kernel.svg","C3 kernel DRAM savings by budget","Logical trace accounting; C3/M1 vs B0/M0; D development, H held out",patch_index,
           [("Savings (%)",[(k+" KiB",panel("kernel",k,"C3","%")) for k in ("64","512")])])
    figure(output/"sensitivity.svg","C3 address and alignment sensitivity","Logical models; C3/M1 vs B0/M0; D development, H held out",patch_index,
           [(k+" KiB savings (%)",[(label,panel(scope,k,"C3","%")) for label,scope in
              (("Packed","kernel"),("Map","kernel_map"),("64 B align","kernel_align_section64"))]) for k in ("64","512")])
    comparison={r["patch"]:r for r in trade if r["budget_kib"]=="64"}
    figure(output/"trade-off.svg","C7 incremental savings and host cost","64 KiB; 8 GB/s PCIe and 16 GB/s DRAM assumed; D development, H held out",patch_index,
           [("Extra actual H2D saving (kB)",[("C7 vs C3",{p:int(r["h2d_gain_bytes"])/1000 for p,r in comparison.items()})]),
            ("Time (ms), measured vs modeled",[(label,{p:float(r[key]) for p,r in comparison.items()}) for label,key in
               (("Encode delta","encode_delta_ms"),("Serial upper bound","serial_saving_ms"))])])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    generate(parser.parse_args().output)


if __name__=="__main__":
    main()
