"""Replay two fixed held-out C3 conditions without retiming the experiment."""
import argparse
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from threadpoolctl import threadpool_limits

from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, independent_csr, input_signatures, patch_inputs, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire
from .phase3 import equal_packet
from .phase4 import csv_read, json_read, write_output
from .phase4_models import ledger_and_trace, partition, priced_x
from .phase6 import BASE, require

CASES = {
    "patch_2_4": (64, ("M0","M1"), (18,23), "Frozen low-sharing case with the recorded extra eviction"),
    "patch_1_3": (512, ("M1",), (18,), "Largest held-out B0 packed input in Phase 5"),
}


def replay(data_root, patch):
    budget, partitions, fractions, reason = CASES[patch]
    base = BASE/"phase5"
    old = json_read(base/"validation.json")[patch]
    fingerprints = patch_inputs(data_root,patch)
    scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root,patch=patch))
    work = scopes["all"]
    order = schedule(work,xy=xy,mode="cell_cached")
    signatures = input_signatures(work,order)
    exp011 = compare_exp011(work,patch,"all",signatures)
    require(all(old["inputs"][k]==v for k,v in dict(fingerprints=fingerprints,signatures=signatures,exp011=exp011).items()),
            "Input or B3 edge order drift")
    oracle = independent_csr(work,order,"F18","value")
    results = dict(patch=patch,budget_kib=budget,selection=reason,inputs=old["inputs"],packets={},models={},
                   run=provenance(),replay_source_sha256=sha256(Path(__file__).read_bytes()).hexdigest())
    expected = csv_read(base/"packets.csv")
    for frac in fractions:
        packet = wire.prepare(work,order,frac)
        data, selected, sizes = codec.encode(packet,codec.FORMATS["C3"])
        decoded = codec.decode(data,64)
        active = wire.audit(work,order,decoded)
        raw = codec.storage(data)
        original = next(r for r in expected if (r["patch"],r["precision"],r["format"])==(patch,f"F{frac}","C3"))
        signature = sha256(data).hexdigest()
        require(equal_packet(packet,decoded) and signature==original["sha256"] and
                len(data)==sum(sizes.values())==int(original["packet_bytes"]) and
                all(v==int(original[k]) for k,v in sizes.items()) and active==int(original["active_contributions"]) and
                selected==codec.FORMATS["C3"] and not original["fallback_reason"], "Packet validation drift")
        record = dict(packet_bytes=len(data),sha256=signature,sections=sizes,active_contributions=active,
                      round_trip="pass",fallback=False)
        results["packets"][f"F{frac}"] = record
        if frac==23:
            continue
        config = baseline_config(partition(budget,"M1"),"value")
        csr = validate_csr(work,order,config,wire.decoded_csr(decoded),reference=oracle)
        require(csr["passed"] and csr==old["csr"]["C3"],"Decoded C3 CSR drift")
        record["csr"] = csr
        prior = csv_read(base/"traffic.csv")
        for mode in partitions:
            key = f"{budget}/{mode}"
            model = ledger_and_trace(work,order,oracle,budget,mode,None)
            ledger = model["result"]
            observed = old["ledgers"][key]
            fields = ("events","breakdown","capacity","peak","capacity_checks","pcie","dma_dram",
                      "kernel_dram_total_bytes","arithmetic_statistics","spill_reload","live")
            require(all(ledger[k]==observed[k] for k in fields) and model["validation"]==csr and
                    model["trace_sha256"]==old["models"][key]["trace_sha256"],"WholeCell or access trace drift")
            priced = priced_x(raw,model["misses"])
            parts = ledger["breakdown"] | dict(x_payload=priced["x_payload"],x_pointer=priced["x_pointer"],
                        schedule_control=sum(sizes[k] for k in ("header","edges","run_headers")))
            ref = next(r for r in prior if (r["patch"],r["budget_kib"],r["memory"],r["format"],r["route"])
                       ==(patch,str(budget),mode,"C3","B"))
            require(all(v==int(ref[k]) for k,v in parts.items()) and sum(parts.values())==int(ref["kernel_bytes"])
                    and priced["map_bytes"]==int(ref["map_lookup_bytes"]), "C3 traffic drift")
            results["models"][mode] = dict(trace_sha256=model["trace_sha256"],model=ledger,
                       c3_kernel=sum(parts.values()),c3_breakdown=parts,map_bytes=priced["map_bytes"],
                       c3_h2d=len(data),c3_preload=len(data))
            print(patch,budget,mode,"verified",flush=True)
    if patch=="patch_2_4":
        events = [results["models"][m]["model"]["events"] for m in partitions]
        delta = events[1]["cache_evict"]["count"]-events[0]["cache_evict"]["count"]
        require(delta==1,"Low-sharing eviction delta")
        results["m1_additional_evictions"] = delta
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--patch",choices=CASES,nargs="+",default=tuple(CASES))
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    with threadpool_limits(limits=1):
        for patch in args.patch:
            write_output(args.output,patch+".json",replay(args.data_root,patch))


if __name__=="__main__":
    main()
