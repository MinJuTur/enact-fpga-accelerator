"""Publish compact Phase 3 audits and validate separate-process evidence."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

from .input_audit import REPO, write_json
from .integrated_system import system
from .phase1b import equal
from .phase2a import read
from .summarize_audit import write_csv


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def stable(row):
    data={k:v for k,v in row.items() if k not in ("wall_ns","system")}
    data["fixed_host_system"]=system(row["demands"],row["case"][0],row["case"][3],
                                     row["conservative_peak"],1000,1000)
    return data


def prior_services():
    path=REPO/"results/tmp/exp015-phase3-final/device-services.csv"
    with path.open(encoding="utf-8",newline="") as handle:
        return {(r["format"],r["memory"]):r for r in csv.DictReader(handle) if
                (r["patch"],r["budget_kib"],r["scenario"],r["traffic"])==
                ("patch_3_2","64","nominal","logical")}


def verify_services(observed,old):
    for k in ("kernel_ns","device_ns","multiplier_ns","bypass_ns","fill_drain_ns"):
        equal(observed[k],float(old[k]),f"EXP-015 {k}")
    for group in ("ingress","egress"):
        for k in ("link_bytes","dram_bytes","descriptors","link_ns","dram_ns",
                  "startup_ns","descriptor_ns","staging_ns","total_ns"):
            equal(observed[group][k],float(old[f"{group}_{k}"]),f"EXP-015 {group} {k}")
    for k,value in observed["work"].items():
        equal(value,int(old[f"work_{k}"]),f"EXP-015 work {k}")
    for k,value in observed["services_ns"].items():
        equal(value,float(old[f"kernel_{k}_ns"]),f"EXP-015 kernel service {k}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main",type=Path,required=True)
    parser.add_argument("--replay",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    files=sorted(args.main.glob("full-*.json"))+sorted(args.main.glob("smoke-*.json"))
    equal(len(files),14,"full and smoke coverage")
    rows=[read(p) for p in files]
    main=read(args.main/"manifest.json")
    replay=read(args.replay/"manifest.json")
    equal(main["input"],replay["input"],"replay input")
    equal(main["sources"],replay["sources"],"replay source hashes")
    pairs=[]
    for p in sorted(args.replay.glob("full-*.json")):
        recorded,observed=stable(read(args.main/p.name)),stable(read(p))
        equal(digest(observed),digest(recorded),f"replay {p.stem}")
        pairs.append({"case":p.stem,"sha256":digest(observed),"status":"PASS"})
    equal(len(pairs),3,"representative replays")
    gold={}
    validation,baselines,wires,outputs,ledgers,systems=[],[],[],[],[],[]
    archived=prior_services()
    for p,r in zip(files,rows):
        d=r["demands"]
        f,fmt,mem,width=r["case"]
        equal(r["status"],"PASS",p.stem)
        key=r["scope"],f
        equal(gold.setdefault(key,r["hashes"]),r["hashes"],"B0/C3/F23 storage independence")
        events=r["system"]["events"]
        s=r["system"]["service"]
        label={"case":p.stem,"scope":r["scope"],"fraction":f,"format":fmt,"memory":mem,"width":width}
        validation.append(label|{"status":"PASS","rows":d["cells"],"nnz":d["output_nnz"],
                                 "overflow":r["overflow"],"empty_rows":r["empty_rows"],
                                 "remaining":sum(r["live"].values()),"wall_ns":r["wall_ns"],**r["hashes"]})
        if r["historical_checks"]:
            verify_services(s,archived[fmt,mem])
            baselines.append(label|{"checks":len(r["historical_checks"]),"status":"PASS",
                                    "legacy_service":"MATCH","kernel_bytes":d["kernel_bytes"],
                                    "control_increment":16,"same_scope_peak":r["peak"]["total"]-16,
                                    "actual_peak":r["peak"]["total"]})
        wires.append(label|{"h2d_bytes":d["h2d_bytes"],"packet_sha256":r["packet_sha256"],
                            "schedule_sha256":r["schedule_sha256"],"active_contributions":d["active_contributions"],
                            **r["sizes"]})
        outputs.append(label|{"d2h_bytes":d["d2h_bytes"],"nnz":d["output_nnz"],
                              "output_sha256":r["output_sha256"],"padding":r["output_padding"]})
        ledgers.append(label|d|{"cache":r["capacity"]["cache"],"accumulator":r["capacity"]["accumulator"],
                              "reserve":65536-r["capacity"]["cache"]-r["capacity"]["accumulator"],
                              "bounded_peak":r["conservative_peak"],"external_segments":r["external_segments"],
                              "cache_trace_sha256":r["cache_sha256"],
                              "kernel_with_map_bytes":d["kernel_bytes"]+d["map_lookup_bytes"],
                              "internal_pe_payload_B_at_8B_per_active":8*d["active_contributions"]})
        systems.append(label|{"status":"PASS","events":len(events["events"]),
                              "resource_and_buffer_transitions":len(events["buffer_trace"]),
                              "rate_evidence":r["system"]["rate_evidence"],
                              "modeled_kernel_ns":s["kernel_ns"],"actual_host_prepare_ns":r["system"]["host_prepared_ns"],
                              "actual_host_post_ns":r["system"]["host_post_ns"],
                              "modeled_makespan_ns":events["makespan_ns"],
                              "peak_host":events["peak"]["host"],"peak_dram":events["peak"]["dram"],
                              "peak_sram":events["peak"]["sram"]})
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    for name,value in (("baseline-comparison",baselines),("functional-validation",validation),
                       ("input-wire-comparison",wires),("output-storage-comparison",outputs),
                       ("memory-ledger",ledgers),("system-model-validation",systems)):
        write_csv(out/f"{name}.csv",value)
    contract=REPO/"experiments/exp019/integration_contract.md"
    (out/"architecture-contract.md").write_bytes(contract.read_bytes())
    protocol=REPO/"experiments/exp019/phase3_protocol.json"
    (out/"protocol.json").write_bytes(protocol.read_bytes())
    write_json(out/"assumptions.json",read(protocol)|{"dense_spill":"external gene-indexed fallback",
        "sort_workspace":"reuse PE/FIFO scratch with sequential ordered read; physical sorter unresolved",
        "F23_device_rates":"unknown; F18 rates only exercise event topology"})
    write_json(out/"reproducibility.json",pairs)
    write_json(out/"manifest.json",{"main":main,"replay":replay,
        "publisher_sha256":sha256(Path(__file__).read_bytes()).hexdigest(),
        "contract_sha256":sha256(contract.read_bytes()).hexdigest()})


if __name__=="__main__":
    main()
