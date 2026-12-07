"""Run bounded A/B/C accuracy, ledger and representative event validation."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import os
from pathlib import Path
import platform
from time import perf_counter_ns

import numpy as np
import psutil

from experiments.exp010.validation import fingerprint
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import array_hash, independent_csr
from experiments.exp015.host import prepare_patch

from .input_audit import REPO, csr_hash, git, write_json
from .integrated_host import audit, encode
from .integrated_output import pack, unpack
from .interface_kernel import KeyKernel
from .interface_output import canonical
from .interface_system import events
from .key_last import prepare
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase2a import read
from .phase3 import sample, validate
from .stream import array_digest


PROTOCOL=Path(__file__).with_name("phase4_protocol.json")
PHASE3=REPO/"results/tmp/exp019-phase3"
SOURCE=PROTOCOL.parent


def case_name(scope,policy,case):
    f,fmt,mem,width=case
    return f"{scope}-{policy}-F{f}-{fmt}-{mem}-{width}B"


def initialize(root,out,protocol):
    global PREP, SMOKE, OUT
    OUT=out
    prepared=prepare_patch(root,protocol["patch"])
    w=prepared.work
    prior=read(REPO/"results/exp019/phase2b/input-fingerprints.json")[protocol["patch"]]
    indices=np.lexsort((w.cells,w.bins))
    equal(csr_hash(w.counts,"<u2"),prior["x"],"G0-D0 count CSR")
    equal(array_digest(np.column_stack((w.bins[indices],w.cells[indices])),"<u4"),prior["g0_edges"],"G0-D0 edges")
    equal(array_digest(w.weights[indices],"<f8"),prior["g0_weights"],"G0-D0 weights")
    PREP=prepared
    SMOKE=sample(prepared,protocol["smoke_cells"])


def prior_a(scope,case):
    f,fmt,mem,w=case
    return PHASE3/"main"/f"{scope}-F{f}-{fmt}-{mem}-{w}B.json"


def a_record(scope,case,source):
    old=read(source)
    d=old["demands"]
    fraction,_,_,width=case
    sys=old["system"]
    return dict(scope=scope,policy="A",case=case,status="PASS",evidence="Phase 3 retained",
                hashes=old["hashes"],packet_sha256=old["packet_sha256"],last_sha256=None,
                d=d,peak=old["peak"],bounded_peak=old["conservative_peak"],
                partition=old["capacity"],stats={},last={},output_sha256=old["output_sha256"],
                zero_rows=old["empty_rows"],overflow=old["overflow"],remaining=sum(old["live"].values()),
                completed_cells=d["cells"],completed=d["output_nnz"],
                post_ns=sys["host_post_ns"],prep_ns=sys["host_prepared_ns"],wall_ns=old["wall_ns"],
                host_post_arrays=None,early=0,lead_edges=0,
                system=events(d,"A",fraction,width,old["conservative_peak"],{},
                              sys["host_prepared_ns"],sys["host_post_ns"]))


def bc_record(prepared,scope,policy,case,options=None):
    f,fmt,memory,width=case
    now=perf_counter_ns()
    data,order,_,prep=encode(prepared,f,fmt)
    active=audit(data,prepared,order,f)
    last,metrics=prepare(data)
    equal(metrics["active"],active,"key last issue count")
    kernel=KeyKernel(data,last,f,width,memory,policy,**(options or {}))
    result=kernel.run()
    d=kernel.demands(result)
    equal(d["active_contributions"],active,"PE issue count")
    shape=prepared.work.cell_count,prepared.work.counts.shape[1]
    post_start=perf_counter_ns()
    temp=None
    if policy=="B":
        output=bytes(kernel.records)
        restored,temp=canonical(output,shape,f,width)
    else:
        output=pack(result["csr"],shape,f,width)
        restored=unpack(output,shape,f,width)
    post=perf_counter_ns()-post_start
    equal(len(output),d["d2h_bytes"],"Output payload")
    equal(len(output),d["output"],"Device output ledger")
    equal(len(restored["indices"]),metrics["keys"],"All issued keys emitted")
    # Phase 3 per-array fingerprints were produced by a full independent
    # integer oracle. Phase 2-B additionally provides the sparse integer CSR.
    hashes={k:array_hash(restored[k],dtype) for k,dtype in (
        ("indptr","<u8"),("indices","<u4"),("values","<u8"),("overflow","|u1"))}
    anchor=read(prior_a(scope,case))
    equal(hashes,anchor["hashes"],"Full independent array hashes")
    equal(sha256(data).hexdigest(),anchor["packet_sha256"],"Shared wire packet")
    equal(kernel.access_hash.hexdigest(),anchor["cache_sha256"],"Shared LRU trace")
    if scope=="full":
        oracle=read(REPO/f"results/tmp/exp019-phase2b/main/patch_3_2/f{f}.json")
        arrays=__import__("json").loads(oracle["csr"])
        equal({k:hashes[k] for k in ("indptr","indices","values")},
              dict(indptr=arrays["indptr"],indices=arrays["indices"],values=arrays["data"]),
              "Phase 2-B integer oracle")
    peak=result["peak"]["total"]+84
    if peak>65536 or result["peak"]["io"]+84>128:
        raise ValueError("Bounded peak violates 64 KiB or ingress buffer")
    modeled=events(d,policy,f,width,peak,kernel.stats,prep+metrics["prepare_ns"],post)
    return dict(scope=scope,policy=policy,case=case,status="PASS",evidence="executed",
                hashes=hashes,packet_sha256=sha256(data).hexdigest(),
                last_sha256=sha256(last).hexdigest(),d=d,peak=result["peak"],bounded_peak=peak,
                partition=result["capacity"]|kernel.partition,stats=kernel.stats,last=metrics,
                output_sha256=sha256(output).hexdigest(),zero_rows=int(np.count_nonzero(np.diff(restored["indptr"])==0)),
                overflow=int(np.count_nonzero(restored["overflow"])),remaining=sum(result["live"].values()),
                completed=d["output_nnz"],completed_cells=len(kernel.finalized),
                post_ns=post,prep_ns=prep+metrics["prepare_ns"],wall_ns=perf_counter_ns()-now,
                host_post_arrays=temp,early=kernel.early,lead_edges=kernel.lead_edges,system=modeled)


def task(spec):
    scope,policy,case=spec
    name=case_name(scope,policy,case)
    path=OUT/f"{name}.json"
    if path.exists():
        raise ValueError("Use a fresh run directory")
    try:
        record=bc_record(PREP if scope=="full" else SMOKE,scope,policy,case)
    except Exception as exc:
        write_json(OUT/f"{name}-failed.json",dict(case=case,scope=scope,
                   policy=policy,status="FAIL",detail=str(exc)))
        raise
    write_json(path,record)
    return name,record["wall_ns"]/1e9


def run_a(out,scope,case,*,reexecute=False):
    path=prior_a(scope,case)
    if reexecute:
        from .phase3 import history,run
        f,fmt,mem,_=case
        run(PREP,case,scope,out,history()[fmt,mem] if f==18 else None,{})
        path=out/path.name
    record=a_record(scope,case,path)
    write_json(out/f"{case_name(scope,'A',case)}.json",record)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--representative",action="store_true")
    args=parser.parse_args()
    if not args.output.resolve().is_relative_to((REPO/"results/tmp").resolve()):
        parser.error("Use a new results/tmp directory")
    equal(platform.python_version(),"3.11.9","Python")
    equal({name:os.getenv(name) for name in THREADS},dict.fromkeys(THREADS,"1"),"threads")
    equal(fingerprint({"reference":REF})["reference"],REF_HASH,"reference file")
    cfg=read(PROTOCOL)
    start=perf_counter_ns()
    paths={k:args.data_root/"paper_results/chunks"/folder/f"{cfg['patch']}.csv"
           for k,folder in ROLE_DIRS.items()}
    paths["h5"]=args.data_root/"input_files/filtered_feature_bc_matrix.h5"
    hashes=fingerprint(paths)
    prior=read(REPO/"results/exp019/phase3/manifest.json")
    equal(hashes,prior["main"]["input"],"Phase 3 input files")
    for name,digest in prior["main"]["sources"].items():
        equal(fingerprint({name:SOURCE/name})[name],digest,f"Phase 3 source {name}")
    args.output.mkdir(parents=True,exist_ok=False)
    if args.representative:
        initialize(args.data_root,args.output,cfg)
        for policy,*case in cfg["representative"]:
            if policy=="A":
                run_a(args.output,"full",case,reexecute=True)
            else:
                print(task(("full",policy,case)),flush=True)
        from .test_interfaces import forced
        write_json(args.output/"forced.json",forced())
    else:
        with ProcessPoolExecutor(max_workers=args.workers,initializer=initialize,
                                 initargs=(args.data_root,args.output,cfg)) as pool:
            for scope in ("smoke","full"):
                for case in cfg["cases"]:
                    run_a(args.output,scope,case)
                futures=[pool.submit(task,(scope,policy,case))
                         for policy in ("B","C") for case in cfg["cases"]]
                for future in as_completed(futures):
                    print(*future.result(),flush=True)
        from .test_interfaces import forced
        write_json(args.output/"forced.json",forced())
    sources=fingerprint({p.name:p for p in SOURCE.iterdir() if p.name.startswith(
        ("interface_","key_last","phase4","test_interfaces"))})
    write_json(args.output/"manifest.json",dict(head=git("rev-parse","HEAD"),status=git("status","--short","--branch"),
        python=platform.python_version(),sources=sources,input=hashes,workers=args.workers,
        representative=args.representative,threads=dict.fromkeys(THREADS,"1"),
        wall_ns=perf_counter_ns()-start,coordinator_peak_wset=psutil.Process().memory_info().peak_wset))


if __name__=="__main__":
    main()
