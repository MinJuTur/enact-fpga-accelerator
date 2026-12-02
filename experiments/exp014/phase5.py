"""Run the frozen EXP-014 held-out evaluation without changing development code."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Profile
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, input_signatures, patch_inputs, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire
from .phase3 import ROOT, equal_packet
from .phase4 import archived_condition, boundary, csv_read, json_read, timed, write_output
from .phase4_models import IO_LIVE_BOUND, ledger_and_trace, partition, priced_x

FROZEN = "ef96705454d16474e6fc079217e1ec05bd5db2c5"
EXP013 = "f81caf06482807f934591c0e4f0dad16f98391fd"
PROTOCOL = "experiments/exp014/evaluation-protocol.json"
PHASE6 = "results/exp013/phase6/evidence.json"
MANIFEST = "results/exp013/final/condition-manifest.csv"


def git(*args):
    return subprocess.check_output(["git", "-c", f"safe.directory={ROOT.as_posix()}", *args], cwd=ROOT)


def lf(data):
    return data.replace(b"\r\n", b"\n")


def verify_protocol():
    blob = git("show", f"{FROZEN}:{PROTOCOL}")
    live = (ROOT/PROTOCOL).read_bytes()
    if lf(blob) != lf(live):
        raise ValueError("Frozen protocol differs from the committed file")
    p = json_read(ROOT/PROTOCOL)
    if p["status"] != "frozen_before_exp014_held_out_execution":
        raise ValueError("Expected a frozen evaluation")
    verified = {}
    for group in ("source","result"):
        for name, expected in p["development"][group+"_lf_normalized_sha256"].items():
            historical = git("show", f"{FROZEN}:{name}")
            current = (ROOT/name).read_bytes()
            if sha256(lf(historical)).hexdigest() != expected or lf(current) != lf(historical):
                raise ValueError(f"Frozen development evidence differs: {name}")
            verified[name] = expected
    historical = (PHASE6, MANIFEST, "results/exp013/reproducibility/evidence-manifest.json",
                  "experiments/exp013/evaluation-protocol.json", "experiments/exp013/selection.json",
                  "results/exp011/all/patch_metrics.csv", "results/exp011/all/patch_manifest.csv",
                  "results/exp011/all/metadata.json")
    shared = [name.decode() for name in git("ls-tree","-r","--name-only","-z",EXP013,"--",
              "experiments/exp010","experiments/exp011","experiments/exp012","experiments/exp013","src").split(b"\0")
              if name and name.endswith((b".py",b".json"))]
    for name in (*historical,*shared):
        historical_blob = git("show", f"{EXP013}:{name}")
        if lf((ROOT/name).read_bytes()) != lf(historical_blob):
            raise ValueError(f"EXP-013 dependency changed: {name}")
    for budget in p["budgets_kib"]:
        for key in ("baseline","candidate_and_paired_B0"):
            entry = p["memory"][key]
            cap = partition(budget, entry["mode"])
            if (cap.reserve, [cap.cache,cap.accumulator]) != (
                    entry["reserve_bytes"],entry["cache_accumulator"][str(budget)]):
                raise ValueError("Implemented memory partition differs from frozen protocol")
    return p, dict(frozen_commit=FROZEN, protocol_git_blob=git("rev-parse",f"{FROZEN}:{PROTOCOL}").decode().strip(),
                   protocol_blob_sha256=sha256(blob).hexdigest(), protocol_worktree_sha256=sha256(live).hexdigest(),
                   development_lf_sha256=verified, exp013_commit=EXP013,
                   exp013_dependency_count=len(historical)+len(shared))


def ids(protocol):
    return tuple(protocol["formats"][k] for k in ("baseline","selected_default","predeclared_alternative"))


@contextmanager
def collect_failure(failures, condition):
    try:
        yield
    except (ValueError, AssertionError, RuntimeError, OSError, KeyError, StopIteration) as exc:
        message = str(exc).replace(str(ROOT), "<repo>")
        # OS errors may contain personal input paths.
        if isinstance(exc, OSError):
            message = exc.strerror or type(exc).__name__
        status = "infeasible" if message.startswith("Infeasible B3") or "capacity exceeded" in message else "failed"
        failures[condition] = dict(status=status, detail=message, error_type=type(exc).__name__)
        print(condition, status, message, flush=True)


def packet_row(patch, fraction, name, data, selected, sizes, raw, active, signatures, packet):
    sections = tuple(b-a for a,b in zip(raw.section_offsets,raw.section_offsets[1:]))
    request = codec.FORMATS[name]
    fallback = []
    if request.gene16 and not selected.gene16:
        fallback.append("gene_dimension_or_index")
    if request.pointer32 and not selected.pointer32:
        fallback.append("entry_offset")
    sched = sections[-1]
    blocks = (len(data)+4095)//4096
    return dict(patch=patch, precision=f"F{fraction}", format=name, identifier=selected.identifier,
                requested_gene_bits=16 if request.gene16 else 32, requested_pointer_bits=32 if request.pointer32 else 64,
                gene_bits=(raw.entries.dtype.itemsize-2)*8, pointer_bits=raw.pointers.dtype.itemsize*8,
                fallback_reason="+".join(fallback), feature_count=packet.features, cell_count=packet.cells,
                bin_count=packet.bins, linked_rows=len(raw.linked), linked_nnz=len(raw.entries),
                edge_count=raw.edge_count, run_count=raw.run_count, packet_bytes=len(data), **sizes,
                packet16_padding=(-len(data))%16, packet64_padding=(-len(data))%64,
                section16_padding=sum((-n)%16 for n in sections), section64_padding=sum((-n)%64 for n in sections),
                schedule_packed16_overfetch=(raw.section_offsets[-1]+15)//16*16-raw.section_offsets[-2]//16*16-sched,
                schedule_packed64_overfetch=(raw.section_offsets[-1]+63)//64*64-raw.section_offsets[-2]//64*64-sched,
                dma4096_blocks=blocks,dma4096_last64_padding=(-len(data))%64,
                dma4096_full_padding=4096*blocks-len(data), section_offsets=":".join(map(str,raw.section_offsets)),
                raw_contributions=signatures["raw_contributions"], active_contributions=active, sha256=sha256(data).hexdigest())


def run_patch(data_root, out, patch, protocol, preflight, metadata):
    out.mkdir(parents=True, exist_ok=False)
    profile = Profile()
    old = json_read(ROOT/PHASE6)
    records = {int(r["budget_kib"]):r for r in csv_read(ROOT/MANIFEST)
               if r["patch"]==patch and r["arithmetic"]=="value" and r["policy"]=="cell_cached" and r["status"]=="ok"}
    timings = protocol["host_timing"]
    budgets = protocol["budgets_kib"]
    formats = ids(protocol)
    failures, checks, ledgers, models = {}, {}, {}, {}
    packets, traffic, alignment = [], [], []
    inputs = {}
    stored = {}
    with collect_failure(failures, "input"):
        with profile.stage(patch,"input_fingerprint"):
            fingerprints = patch_inputs(data_root, patch)
        with profile.stage(patch,"load_assignment_c"):
            scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root,patch=patch))
            work = scopes["all"]
        with profile.stage(patch,"schedule"):
            order = schedule(work,xy=xy,mode="cell_cached")
        with profile.stage(patch,"source_audit"):
            signatures = input_signatures(work,order)
            exp011 = compare_exp011(work,patch,"all",signatures)
            exp011_row = next(r for r in csv_read(ROOT/"results/exp011/all/patch_metrics.csv")
                             if r["patch"]==patch and r["gene_mode"]=="full")
            degree = np.bincount(work.bins,minlength=work.counts.shape[0])
            linked, shared = int(np.count_nonzero(degree)), int(np.count_nonzero(degree>1))
            if [linked,shared] != [int(exp011_row[k]) for k in ("linked_bins","shared_bins")]:
                raise ValueError("Shared/linked bin metrics differ from EXP-011")
            if fingerprints["sha256"] != old["patch_provenance"][patch]["manifest"]["fingerprint"]["sha256"]:
                raise ValueError("EXP-013 input fingerprint mismatch")
            if work.counts.shape[1] != protocol["input"]["features"]:
                raise ValueError("Feature dimension differs from protocol")
            inputs = dict(fingerprints=fingerprints,signatures=signatures, exp011=exp011,
                          linked_bins=linked,shared_bins=shared,shared_bin_fraction=shared/linked)
        with profile.stage(patch,"linked_x"):
            x = wire.prepare_x(work)
        with profile.stage(patch,"independent_F18_oracle"):
            reference = independent_csr(work,order,"F18","value")
    if "input" not in failures:
        cfg = baseline_config(partition(64,"M0"),"value")
        for f in (18,23):
            key = f"{patch}/F{f}"
            with collect_failure(failures,f"F{f}"):
                with profile.stage(key,"quantization"):
                    edges = wire.prepare_edges(work,order,f)
                packet = wire.Packet(f,work.counts.shape[0],work.cell_count,work.counts.shape[1],*x,edges)
                with profile.stage(key,"common_validation"):
                    wire.validate(packet)
            if f"F{f}" in failures:
                continue
            for name in formats:
                label = f"{key}/{name}"
                with collect_failure(failures,f"F{f}/{name}"):
                    data,selected,sizes,decoded = timed(profile,label,packet,name,timings["repeats"] if f==18 else 0)
                    with profile.stage(label,"source_audit_hash"):
                        if not equal_packet(packet,decoded) or len(data)!=sum(sizes.values()):
                            raise ValueError("Packet content or section size mismatch")
                        active = wire.audit(work,order,decoded)
                        raw = codec.storage(data)
                        if raw.format != selected:
                            raise ValueError("Header does not describe selected format")
                        record = packet_row(patch,f,name,data,selected,sizes,raw,active,signatures,packet)
                    if f==18:
                        with profile.stage(label,"decoded_csr"):
                            actual = wire.decoded_csr(decoded)
                            check = validate_csr(work,order,cfg,actual,reference=reference)
                            del actual
                        if not check["passed"] or active != check["reference_statistics"]["active_contributions"]:
                            raise ValueError("Decoded CSR or active contributions differ from independent oracle")
                        checks[name] = check
                        stored[name] = (raw,sizes,len(data))
                    packets.append(record)
                    print(label,len(data),"bytes, validated",flush=True)
                    del data,decoded,raw
        for budget in budgets:
            paired = None
            for memory in ("M0","M1"):
                model_key = f"{budget}/{memory}"
                label = f"{patch}/{model_key}"
                with collect_failure(failures,model_key):
                    archived = None
                    archived_ref = records.get(budget) if memory=="M0" else None
                    if archived_ref is not None:
                        evidence = old["cases"][f"{patch}/value/{budget}/cell_cached"]
                        if (archived_ref["source"],archived_ref["sha256"]) != (evidence["path"],evidence["sha256"]):
                            raise ValueError("Archive source or provenance differs from EXP-013 Phase 6 evidence")
                        archived = archived_condition(archived_ref,signatures,checks["B0"])
                    with profile.stage(label,"value_and_access_trace"):
                        model = ledger_and_trace(work,order,reference,budget,memory,archived)
                    if any(check != model["validation"] for check in checks.values()):
                        raise ValueError("Model F18 CSR differs from decoded CSR")
                    result = model["result"]
                    if result["peak"]["io"]+84 > result["capacity"]["io"] or result["peak"]["total"]+84 > budget*1024:
                        raise ValueError("Infeasible B3 single-beat coexistence")
                    if memory=="M0":
                        paired = result["kernel_dram_total_bytes"]
                    ledgers[model_key] = result
                    models[model_key] = dict(evidence=model["evidence"],trace_sha256=model["trace_sha256"],
                        archive=archived_ref["source"] if archived_ref else None,
                        archive_sha256=archived_ref["sha256"] if archived_ref else None,
                        conservative_peak=result["peak"]["total"]+84,capacity_pass=True,
                        model_csr=model["validation"])
                    print(label,model["evidence"],result["kernel_dram_total_bytes"],"bytes",flush=True)
                if model_key in failures or paired is None or "B0" not in stored:
                    continue
                lookup = None
                for name,(raw,sizes,size) in stored.items():
                    with collect_failure(failures,f"{model_key}/{name}"):
                        with profile.stage(f"{label}/{name}","packet_access_reprice"):
                            actual = priced_x(raw,model["misses"],common=lookup)
                            if name=="B0":
                                lookup = actual
                            rows = list(boundary(patch,name,budget,memory,sizes,actual,size,model,paired))
                            traffic.extend(rows)
                            alignment.append(dict(patch=patch,budget_kib=budget,memory=memory,format=name,**actual))
    for name, value in (("packets.csv",packets),("traffic.csv",traffic),("alignment.csv",alignment)):
        if value:
            write_output(out,name,value)
    write_output(out,"validation.json",dict(inputs=inputs,csr=checks,models=models,ledgers=ledgers,failures=failures))
    write_output(out,"run.json",dict(provenance=metadata,integrity=preflight,profile=profile.rows))
    return bool(failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--patch",nargs="+")
    parser.add_argument("--verify-only",action="store_true")
    args = parser.parse_args()
    protocol, preflight = verify_protocol()
    print("Frozen protocol",preflight["protocol_blob_sha256"],"verified",flush=True)
    if args.verify_only:
        return 0
    patches = args.patch or protocol["patches"]
    if not args.data_root or not args.output or len(set(patches))!=len(patches) or set(patches)-set(protocol["patches"]):
        parser.error("Use a data root, new output and unique frozen patch names")
    with threadpool_limits(limits=protocol["host_timing"]["thread_limit"]):
        metadata = provenance()
        metadata["phase5_source_sha256"] = {name:digest(ROOT/name) for name in (
            "experiments/exp014/phase5.py","experiments/exp014/phase5.md",
            "experiments/exp014/phase3.py","experiments/exp014/packed_access.py")}
        metadata["command"] = ["-B","-m","experiments.exp014.phase5","--data-root","<human_colorectal>",
                               "--output","<new-directory>","--patch",*patches]
        failures = [run_patch(args.data_root,args.output/patch,patch,protocol,preflight,metadata) for patch in patches]
    return int(any(failures))


if __name__ == "__main__":
    raise SystemExit(main())
