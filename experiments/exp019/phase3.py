"""Validate integrated A against the historical ledger and integer oracles."""
import argparse
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from time import perf_counter_ns

import numpy as np
import psutil

from experiments.exp010.validation import fingerprint
from experiments.exp012.validation import array_hash, independent_csr
from experiments.exp012.workload import Workload
from experiments.exp015.host import PreparedPatch, prepare_patch
from experiments.exp015.output_wire import pack_output

from .input_audit import REPO, csr_hash, git, write_json
from .integrated_host import audit, encode
from .integrated_kernel import CellKernel, CONTROL_DELTA, INGRESS_BOUND
from .integrated_output import pack, unpack
from .integrated_system import system
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase2a import read
from .stream import array_digest


PROTOCOL=Path(__file__).with_name("phase3_protocol.json")


def sample(prepared,ordinals):
    work=prepared.work
    mask=np.isin(work.cells,ordinals)
    return PreparedPatch(Workload(work.counts,work.bins[mask],np.searchsorted(ordinals,work.cells[mask]),
                                  work.weights[mask],len(ordinals)),prepared.xy,prepared.bin_ids,
                         prepared.cell_ids[ordinals],prepared.feature_ids,prepared.feature_names)


def validate(csr,reference):
    hashes={}
    for key,dtype in (("indptr","<u8"),("indices","<u4"),("values","<u8"),("overflow","|u1")):
        if not np.array_equal(csr[key],reference[key]):
            raise ValueError(f"Mismatch against integer reference: {key}")
        hashes[key]=array_hash(csr[key],dtype)
    return hashes


def history():
    path=REPO/"results/exp014/final/system-inputs.csv"
    with path.open(encoding="utf-8",newline="") as handle:
        return {(r["format"],r["memory"]):r for r in csv.DictReader(handle)
                if (r["patch"],r["budget_kib"],r["route"])==("patch_3_2","64","B")}


def historical(demand,result,kernel,packet_hash,hashes,archived):
    matched=[]
    keys=("h2d_bytes","d2h_bytes","preload_bytes","readback_bytes","kernel_bytes","x_payload",
          "x_pointer","partial_read","partial_write","schedule_control","address_index","output",
          "output_reorder","map_probes","map_lookup_bytes","active_contributions","raw_contributions",
          "inactive_contributions","active_nonunity_contributions","active_unity_contributions",
          "cache_hits","cache_misses","cache_evictions","adjacent_hits","oversized_streamed_edges",
          "spill_events","reload_events","output_nnz","peak_accumulator","peak_io_bytes")
    for k in keys:
        equal(demand[k],int(archived[k]),f"historical {k}")
        matched.append(k)
    equal(result["peak"]["total"]-CONTROL_DELTA,int(archived["peak_total_baseline_bytes"]),"legacy peak")
    equal(kernel.access_hash.hexdigest(),archived["cache_trace_sha256"],"legacy ordered cache accesses")
    equal(packet_hash,archived["packet_sha256"],"legacy packet bytes")
    equal(hashes,{k:archived[f"csr_{k}_sha256"] for k in hashes},"legacy CSR arrays")
    return matched+["legacy_peak","cache_trace_sha256","packet_sha256","csr_arrays"]


def run(prepared,case,scope,out,archived,reference_cache):
    fraction,fmt,memory,width=case
    start=perf_counter_ns()
    data,order,sizes,prep_ns=encode(prepared,fraction,fmt)
    active=audit(data,prepared,order,fraction)
    kernel=CellKernel(data,fraction,width,memory)
    result=kernel.run()
    demand=kernel.demands(result)
    equal(demand["active_contributions"],active,"active contributions")
    shape=(prepared.work.cell_count,prepared.work.counts.shape[1])
    key=(scope,fraction)
    if key not in reference_cache:
        reference_cache[key]=independent_csr(prepared.work,order,f"F{fraction}","value")[0]
    reference=reference_cache[key]
    hashes=validate(result["csr"],reference)
    post_start=perf_counter_ns()
    output=pack(result["csr"],shape,fraction,width)
    reconstructed=unpack(output,shape,fraction,width)
    post=perf_counter_ns()-post_start
    validate(reconstructed,reference)
    equal(len(output),demand["d2h_bytes"],"D2H")
    equal(len(output),demand["output"],"Device output ledger")
    if fraction==18:
        equal(sha256(output).digest(),sha256(pack_output(result["csr"],shape)).digest(),"legacy output bytes")
    packet_hash=sha256(data).hexdigest()
    matches=[]
    if archived is not None:
        matches=historical(demand,result,kernel,packet_hash,hashes,archived)
    peak=result["peak"]["total"]+INGRESS_BOUND
    if peak>65536 or result["peak"]["io"]+INGRESS_BOUND>kernel.config.capacity.io:
        raise ValueError("Ingress overlap bound exceeds budget")
    # The historical conservative service proxy retires each output row.
    demand["row_retire"]=shape[0]
    modeled=system(demand,fraction,width,peak,prep_ns,post)
    record={"case":case,"scope":scope,"status":"PASS","hashes":hashes,
            "schedule_sha256":array_digest(order.order,"<u8"),
            "packet_sha256":packet_hash,"output_sha256":sha256(output).hexdigest(),
            "cache_sha256":kernel.access_hash.hexdigest(),"sizes":sizes,"demands":demand,
            "historical_checks":matches,"capacity":result["capacity"],"peak":result["peak"],
            "conservative_peak":peak,"events":result["events"],"live":result["live"],
            "overflow":int(np.count_nonzero(reconstructed["overflow"])),
            "empty_rows":int(np.count_nonzero(np.diff(reconstructed["indptr"])==0)),
            "external_segments":kernel.external_segments,
            "output_padding":len(output)-64-8*(shape[0]+1)-(width+4)*len(reconstructed["indices"]),
            "system":modeled,"wall_ns":perf_counter_ns()-start}
    name=f"{scope}-F{fraction}-{fmt}-{memory}-{width}B"
    write_json(out/f"{name}.json",record)
    print(name,"PASS",f"{record['wall_ns']/1e9:.2f}s",flush=True)
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--representative",action="store_true")
    args=parser.parse_args()
    if not args.output.resolve().is_relative_to((REPO/"results/tmp").resolve()):
        parser.error("Use a fresh results/tmp directory")
    equal(platform.python_version(),"3.11.9","Python")
    equal({key:os.getenv(key) for key in THREADS},dict.fromkeys(THREADS,"1"),"threads")
    equal(fingerprint({"reference":REF})["reference"],REF_HASH,"reference digest")
    protocol=read(PROTOCOL)
    patch=protocol["patch"]
    prior=read(REPO/"results/exp019/phase2b/input-fingerprints.json")[patch]
    root=args.data_root
    from experiments.exp011.inputs import ROLE_DIRS
    paths={r:root/"paper_results/chunks"/folder/f"{patch}.csv" for r,folder in ROLE_DIRS.items()}
    paths["h5"]=root/"input_files/filtered_feature_bc_matrix.h5"
    input_hashes=fingerprint(paths)
    equal(input_hashes,prior["files"],"Phase 2-B input files")
    start=perf_counter_ns()
    timings={}
    prepared=prepare_patch(root,patch,timings)
    prepare_ns=perf_counter_ns()-start
    w=prepared.work
    order=np.lexsort((w.cells,w.bins))
    equal(csr_hash(w.counts,"<u2"),prior["x"],"Phase 2-B full X")
    equal(array_digest(np.column_stack((w.bins[order],w.cells[order])),"<u4"),prior["g0_edges"],"G0 edges")
    equal(array_digest(w.weights[order],"<f8"),prior["g0_weights"],"G0 weights")
    args.output.mkdir(parents=True,exist_ok=False)
    cases=protocol["representative" if args.representative else "cases"]
    archive=history()
    gold={}
    if not args.representative:
        for case in cases:
            run(sample(prepared,protocol["smoke_ordinals"]),case,"smoke",args.output,None,gold)
    for case in cases:
        fraction,fmt,memory,width=case
        result=run(prepared,case,"full",args.output,archive[fmt,memory] if fraction==18 else None,gold)
        prior_key=next(r for r in (REPO/"results/tmp/exp019-phase2b/main"/patch).glob(f"f{fraction}.json"))
        hashes=json.loads(read(prior_key)["csr"])
        equal({k:result["hashes"][k] for k in ("indptr","indices","values")},
              {"indptr":hashes["indptr"],"indices":hashes["indices"],"values":hashes["data"]},
              "Phase 2-B stored integer CSR")
        equal(result["overflow"],read(prior_key)["overflow"],"Phase 2-B overflow count")
    sources=fingerprint({p.name:p for p in Path(__file__).parent.iterdir()
                         if p.name.startswith(("integrated_","phase3","test_integration"))})
    write_json(args.output/"manifest.json",{"head":git("rev-parse","HEAD"),"status":git("status","--short","--branch"),
        "python":platform.python_version(),"threads":dict.fromkeys(THREADS,"1"),
        "input":input_hashes,"sources":sources,"prepare_ns":prepare_ns,"prepare_stages_ns":timings,
        "peak_working_set":psutil.Process().memory_info().peak_wset,
        "patch":patch,"cases":cases,"representative":args.representative})


if __name__=="__main__":
    main()
