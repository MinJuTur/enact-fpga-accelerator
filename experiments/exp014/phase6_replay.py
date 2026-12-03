"""Replay the preselected development condition and compare deterministic evidence."""
import argparse
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from threadpoolctl import threadpool_limits

from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, input_signatures, patch_inputs, independent_csr, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire
from .phase3 import ROOT, equal_packet
from .phase4 import csv_read, json_read, write_output
from .phase4_models import ledger_and_trace, partition, priced_x

PATCH = "patch_3_2"
BUDGET = 64
FORMATS = ("B0", "C3", "C7")


def replay(data_root):
    saved = ROOT/"results/exp014/phase4"
    record = json_read(saved/"validation.json")[PATCH]
    fingerprints = patch_inputs(data_root,PATCH)
    work, xy = load_assignment_c(SimpleNamespace(data_root=data_root,patch=PATCH))
    workload = work["all"]
    order = schedule(workload,xy=xy,mode="cell_cached")
    signatures = input_signatures(workload,order)
    exp011 = compare_exp011(workload,PATCH,"all",signatures)
    if record["inputs"] != dict(fingerprints=fingerprints,signatures=signatures,exp011=exp011):
        raise ValueError("Development replay input drift")
    oracle = independent_csr(workload,order,"F18","value")
    config = baseline_config(partition(BUDGET,"M1"),"value")
    model = ledger_and_trace(workload,order,oracle,BUDGET,"M1",None)
    ledger = model["result"]
    old = record["model_validation"]["64/M1"]
    if ledger != record["ledgers"]["64/M1"] or model["trace_sha256"] != old["trace_sha256"]:
        raise ValueError("Development replay model or trace drift")
    packet = wire.prepare(workload,order,18)
    results = {}
    packets = csv_read(saved/"packets.csv")
    traffic = csv_read(saved/"traffic.csv")
    common_map = None
    for name in FORMATS:
        data,chosen,sections = codec.encode(packet,codec.FORMATS[name])
        restored = codec.decode(data,64)
        active = wire.audit(workload,order,restored)
        if not equal_packet(packet,restored):
            raise ValueError("Decoded packet differs from canonical input")
        csr = validate_csr(workload,order,config,wire.decoded_csr(restored),reference=oracle)
        expected = next(r for r in packets if (r["patch"],r["precision"],r["format"])==(PATCH,"F18",name))
        signature = sha256(data).hexdigest()
        if (signature != expected["sha256"] or len(data) != int(expected["packet_bytes"])
                or active != int(expected["active_contributions"]) or chosen != codec.FORMATS[name]
                or not csr["passed"] or csr != model["validation"]):
            raise ValueError("Packet or CSR differs from development evidence")
        price = priced_x(codec.storage(data),model["misses"],common=common_map)
        if name=="B0":
            common_map = price
        parts = ledger["breakdown"] | dict(x_payload=price["x_payload"],x_pointer=price["x_pointer"],
                                           schedule_control=sum(sections[k] for k in ("header","edges","run_headers")))
        ref = next(r for r in traffic if (r["patch"],r["budget_kib"],r["memory"],r["format"],r["route"])
                   ==(PATCH,"64","M1",name,"B"))
        if sum(parts.values()) != int(ref["kernel_bytes"]) or any(v!=int(ref[k]) for k,v in parts.items()):
            raise ValueError("Replay traffic differs from development evidence")
        results[name] = dict(packet_bytes=len(data),packet_sha256=signature,csr=csr,
                             kernel_bytes=sum(parts.values()),breakdown=parts,map_bytes=price["map_bytes"])
        print(PATCH,name,"matched packet, direct CSR and M1 traffic",flush=True)
    return dict(patch=PATCH,budget_kib=BUDGET,memory="M1",fingerprints=fingerprints,
                trace_sha256=model["trace_sha256"],provenance=provenance(),results=results)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    with threadpool_limits(limits=1):
        write_output(args.output,"development.json",replay(args.data_root))


if __name__=="__main__":
    main()
