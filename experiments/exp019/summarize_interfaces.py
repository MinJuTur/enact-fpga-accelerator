"""Publish bounded Phase 4 results with separate deterministic replay evidence."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from .input_audit import REPO, write_json
from .interface_system import events
from .phase1b import equal
from .phase2a import read
from .summarize_audit import write_csv


def stable(row):
    clean={k:v for k,v in row.items() if k not in ("post_ns","prep_ns","wall_ns","system","last")}
    clean["last"]={k:v for k,v in row["last"].items() if k!="prepare_ns"}
    clean["system"]=events(row["d"],row["policy"],row["case"][0],row["case"][3],
                           row["bounded_peak"],row["stats"],1000,1000)
    return clean


def digest(x):
    return sha256(json.dumps(x,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main",type=Path,required=True)
    parser.add_argument("--replay",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    manifests={name:read(path/"manifest.json") for name,path in (("main",args.main),("replay",args.replay))}
    equal(manifests["main"]["input"],manifests["replay"]["input"],"Replay inputs")
    equal(manifests["main"]["sources"],manifests["replay"]["sources"],"Replay sources")
    pairs=[]
    for f in sorted(args.replay.glob("full-[ABC]-*.json")):
        a,b=stable(read(args.main/f.name)),stable(read(f))
        equal(digest(a),digest(b),f"Deterministic replay {f.name}")
        pairs.append(dict(case=f.stem,sha256=digest(a),status="PASS"))
    equal(len(pairs),3,"Replay coverage")
    forced=read(args.main/"forced.json")
    equal(forced,read(args.replay/"forced.json"),"Spill fixture replay")
    tables={k:[] for k in ("functional-validation","abc-output-comparison","key-last-validation",
                           "key-last-overhead","slot-lifecycle","memory-partition","memory-occupancy",
                           "traffic-ledger","output-record-comparison","system-model-validation")}
    candidates={}
    for f in sorted(args.main.glob("*.json")):
        if not f.name.startswith(("full-","smoke-")):
            continue
        r=read(f)
        d=r["d"]
        frac,fmt,mem,width=r["case"]
        scope,policy=r["scope"],r["policy"]
        label=dict(case=f.stem,scope=scope,policy=policy,fraction=frac,format=fmt,memory=mem,width=width)
        equal(r["status"],"PASS",f.name)
        key=scope,frac
        equal(candidates.setdefault(key,r["hashes"]),r["hashes"],f"All {scope} F{frac} arrays")
        s=r["stats"]
        adj=r["last"].get("metadata_bytes",0)
        tables["functional-validation"].append(label|dict(status="PASS",evidence=r["evidence"],keys=r["completed"],
                    overflow=r["overflow"],empty_rows=r["zero_rows"],remaining=r["remaining"],
                    connected_cell_completions=r["completed_cells"],canonical_rows=d["cells"],
                    wall_ns=r["wall_ns"]))
        tables["abc-output-comparison"].append(label|r["hashes"]|dict(output_sha256=r["output_sha256"]))
        if policy!="A":
            tables["key-last-validation"].append(label|dict(status="PASS",sha256=r["last_sha256"],active=r["last"]["active"],
                        one_last_per_key=r["last"]["keys"],algorithm=r["last"]["validation"]))
            tables["key-last-overhead"].append(label|r["last"])
        tables["slot-lifecycle"].append(label|s|dict(early_keys=r["early"],lead_edges=r["lead_edges"],
                 resident_acc_bytes=r["peak"]["accumulator"],completed=r["completed"]))
        cap=r["partition"]
        tables["memory-partition"].append(label|cap|dict(reserve=65536-cap["cache"]-cap["accumulator"]))
        tables["memory-occupancy"].append(label|r["peak"]|dict(conservative_peak=r["bounded_peak"],
                    live_slot_bytes=s.get("peak_slots",0)*16,live_row_bytes=s.get("peak_row_bytes",0),
                    simultaneous_slot_row_bytes=s.get("peak_overlap_bytes",0)))
        key_init=s.get("spill_cells",0)*(18085*width+16)
        row_init=s.get("row_spill_cells",0)*(18085*width+16)
        key_w=s.get("spills",0)*width
        key_r=s.get("reloads",0)*width
        row_r=s.get("row_spill_cells",0)*18085*width
        tables["traffic-ledger"].append(label|d|dict(base_packet_bytes=d["h2d_bytes"]-adj,last_bytes=adj,
              kernel_with_map=d["kernel_bytes"]+d["map_lookup_bytes"],key_init=key_init,row_init=row_init,
              key_spill_write=key_w,key_reload=key_r,key_clear=key_r,row_drain_read=row_r,
              row_spill_write=d["partial_write"]-key_w-key_init-key_r-row_init if policy=="C" else 0,
              lookup_access_bytes=2*(s.get("lookup_reads",0)+s.get("lookup_writes",0)),
              lookup_reset_bytes=s.get("lookup_reset_bytes",0),
              slot_state_bytes=8*(s.get("slot_state_reads",0)+s.get("slot_state_writes",0)),
              fifo_link_operations=s.get("fifo_ops",0),free_operations=s.get("free_ops",0),
              row_sram_reads=s.get("row_read",0),row_sram_writes=s.get("row_write",0)))
        tables["output-record-comparison"].append(label|dict(output_bytes=d["d2h_bytes"],
                    record_width=8+width if policy=="B" else None,host_post_ns=r["post_ns"],
                    host_post_array_estimate_bytes=r["host_post_arrays"]))
        sys=r["system"]
        tables["system-model-validation"].append(label|sys["work"]|dict(status="PASS",
                   diagnostic_increment_ns=sys["diagnostic_increment_ns"],rates=sys["rates"],
                   completed_events=len(sys["simulation"]["events"]),host_prep_ns=r["prep_ns"],
                   host_post_ns=r["post_ns"],bound_sram=sys["simulation"]["peak"]["sram"]))
    equal(len(tables["functional-validation"]),36,"18 full and 18 smoke")
    for scope in ("smoke","full"):
        for frac in (18,23):
            group=[x for x in tables["key-last-validation"] if x["scope"]==scope and x["fraction"]==frac]
            equal(len({x["sha256"] for x in group}),1,"B/C and B0/C3 shared last")
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in tables.items():
        write_csv(out/f"{name}.csv",rows)
    prior=REPO/"results/exp019/phase3/baseline-comparison.csv"
    (out/"baseline-regression.csv").write_bytes(prior.read_bytes())
    src=Path(__file__).parent
    (out/"protocol.json").write_bytes((src/"phase4_protocol.json").read_bytes())
    (out/"interface-contract.md").write_bytes((src/"interface_contract.md").read_bytes())
    write_json(out/"assumptions.json",read(out/"protocol.json")|{"event_rates":"diagnostic only",
        "C_sort":"sequential scratch proxy","A_retention":"Phase 3 source and raw execution retained"})
    write_json(out/"manifest.json",manifests|{"publisher_sha256":sha256(Path(__file__).read_bytes()).hexdigest(),
        "diagnostics_sha256":sha256((src/"test_interface_diagnostics.py").read_bytes()).hexdigest()})
    write_json(out/"reproducibility.json",dict(representatives=pairs,forced=forced))


if __name__=="__main__":
    main()
