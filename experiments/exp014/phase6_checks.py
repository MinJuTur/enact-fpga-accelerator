"""Cross-check EXP-014 condition rows against measured packets and value ledgers."""
import csv
import io
import json

from .phase6 import (BASE, TMP, ROOT, SHAS, KEYS, FIELDS, FORMATS, addrow, checked_address, csrok, evidence_ref,
                     filehash, fingerprint, ledgers_ok, partition, require)
from .phase4 import csv_read, json_read
from .phase3 import PHASE2_NAMES


def raw_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def index(rows, *keys):
    result = {tuple(str(r[k]) for k in keys):r for r in rows}
    require(len(result)==len(rows),"Duplicate condition rows")
    return result


def integer(r,*names):
    return tuple(int(r[k]) for k in names)


def packet_ok(row):
    size = int(row["packet_bytes"])
    require(sum(int(row[k]) for k in FIELDS)==size and integer(row,"header","padding")==(64,0),"Packed section arithmetic")
    ends = [int(k) for k in row["section_offsets"].split(":")]
    sizes = integer(row,"header","linked_map","pointers","entries")
    require(ends[0]==0 and ends[-1]==size and tuple(b-a for a,b in zip(ends,ends[1:]))==
            (*sizes,sum(integer(row,"edges","run_headers"))),"Packet offsets")
    request = FORMATS[row["format"]]
    require(integer(row,"gene_bits","pointer_bits","identifier")==
            (16 if request.gene16 else 32,32 if request.pointer32 else 64,request.identifier),"Selected format drift")
    stride = request.entry_dtype.itemsize
    require(sizes[3]%stride==0 and checked_address(ends[3],sizes[3]//stride,stride)==ends[4],"Payload addressing")
    require(sizes[1]%4==0 and sizes[2]==(sizes[1]//4+1)*request.pointer_dtype.itemsize
            and int(row["run_headers"])==8*int(row["run_count"]),"Directory/run size")


def early(evidence, rows, inputs, h5):
    p = TMP/"exp014-phase1/b3-value-64.json"
    data = evidence.read(p)
    primary = json_read(BASE/"b3-value-64.json")
    require(json.loads(data)==primary,"Phase 1 compact vs raw")
    check = primary["results"][0]["validation"]
    csrok(check)
    ledgers_ok(primary["results"][0]["result"])
    fp = primary["input_fingerprints"]["sha256"]
    require(fp["h5"]==h5 and all(fp[k]==inputs["patch_3_2"][f"{k}_sha256"] for k in
            ("bins","cells","lookup","reference")),"Phase 1 EXP-011 fingerprint")
    addrow(rows,phase=1,split="development",family="historical_value",patch="patch_3_2",precision="F18 value",
           budget_kib=64,memory="M0",reserve=1600,cache=15984,accumulator=47952,executed=True,status="pass",
           input_sha256_ref=json.dumps(fp,sort_keys=True),run_git=SHAS[0],**evidence_ref(p,data),**csr_fields(check))
    packed = json_read(BASE/"phase2/workload-details.json")
    original = TMP/"exp014-phase2-final/workload-details.json"
    full_verified = original.exists()
    if full_verified:
        evidence.read(original,packed["local_details_sha256"])
    # The bounded summary is committed; the full ordinal histogram remains local.
    for patch, case in packed["patches"].items():
        f = fingerprint(case,patch,inputs,h5)
        p = BASE/"phase2/workload-details.json"
        for frac, record in case["modes"].items():
            m = record["measured"]
            require(sum(m["breakdown"].values())==m["total_bytes"] and m["round_trip_passed"] and m["exp013_h2d_match"],
                    "Phase 2 packet")
            csr = m.get("decoded_csr")
            if csr:
                csrok(csr,m["active"])
            addrow(rows,phase=2,split="development",family="historical_packet",patch=patch,precision=f"F{frac}",
                   format="B0",gene_bits=32,pointer_bits=64,executed=True,status="pass",
                   input_sha256_ref=json.dumps(f,sort_keys=True),
                   packet_sha256=m["sha256"],run_git=SHAS[1],**evidence_ref(p,p.read_bytes()),**csr_fields(csr))
    path = TMP/"exp014-phase3/packets.csv"
    raw = evidence.read(path)
    require(raw_rows(raw)==csv_read(BASE/"phase3/packets.csv"),"Phase 3 raw/committed packets")
    pathv = TMP/"exp014-phase3/validation.json"
    ver = json.loads(evidence.read(pathv))
    require(ver==json_read(BASE/"phase3/validation.json"),"Phase 3 raw/committed validation")
    inputs3 = json_read(BASE/"phase3/run.json")["inputs"]
    for row in raw_rows(raw):
        packet_ok(row)
        require(row["difference_bytes"]=="0" and row["round_trip"]=="source_audit_passed","Phase 3 validation")
        csr = ver["csr"].get("/".join(row[k] for k in ("patch","precision","format")))
        if csr:
            csrok(csr,row["active_contributions"])
        f = fingerprint(inputs3[row["patch"]],row["patch"],inputs,h5)
        addrow(rows,phase=3,split="development",family="historical_packet",patch=row["patch"],
               precision=row["precision"],format=row["format"],gene_bits=row["gene_bits"],pointer_bits=row["pointer_bits"],
               packet_sha256=row["packet_sha256"],executed=True,status="pass",input_sha256_ref=json.dumps(f,sort_keys=True),
               run_git=SHAS[2],**evidence_ref(path,raw),**csr_fields(csr))
    for label, trace in ver["packet_access"].items():
        budget, fmt = label.split("KiB/")
        cap = partition(int(budget),"M0")
        require(trace["capacity"]==dict(total=cap.total,cache=cap.cache,accumulator=cap.accumulator,reserve=cap.reserve)
                and trace["map_read_bytes"]==trace["map_probes"]*4,"Phase 3 packet-backed trace")
        addrow(rows,phase=3,split="development",family="historical_packet_trace",patch="patch_3_2",precision="F18 value",
               format=fmt,budget_kib=budget,memory="M0",reserve=cap.reserve,cache=cap.cache,accumulator=cap.accumulator,
               route="B",executed=True,status="pass",address="miss-only sorted map",
               input_sha256_ref=json.dumps(inputs3["patch_3_2"]["fingerprints"]["sha256"],sort_keys=True),
               run_git=SHAS[2],**evidence_ref(pathv,evidence.read(pathv)))
    return full_verified


def csr_fields(check):
    return {f"csr_{k}":v for k,v in check["sha256"].items()} if check else {}


def audit_boundary(r,ledger,packet,base):
    route = r["route"]
    full = ledger["kernel_dram_total_bytes"]
    parts = {k:int(r[k]) for k in KEYS}
    size = int(packet["packet_bytes"])
    preload = size if route=="B" else ledger["dma_dram"]["dma_preload"]
    extra = size if route=="A2" else 0
    require(integer(r,"h2d_bytes","preload_bytes","staging_write_bytes","staging_read_bytes","ingress_dram_bytes")
            ==(size,preload,extra,extra,preload+2*extra),"Ingress accounting")
    require(int(r["staged_input_peak_bytes"])==preload+extra,"Input DRAM footprint")
    require(integer(r,"d2h_bytes","readback_bytes","kernel_bytes","same_partition_B0_kernel")
            ==(ledger["pcie"]["d2h"],ledger["dma_dram"]["dma_readback"],sum(parts.values()),full),"Kernel/output accounting")
    require(integer(r,"baseline_M0_kernel","partition_gain_bytes","format_gain_bytes","total_gain_bytes")
            ==(base,base-full,full-sum(parts.values()),base-sum(parts.values())),"Paired savings")
    require(int(r["kernel_including_map_sensitivity"])==sum(parts.values())+int(r["map_lookup_bytes"]),"Map sensitivity")
    expected = ledger["breakdown"].copy()
    if route=="B":
        expected["x_payload"] = expected["x_payload"]//6*(int(packet["gene_bits"])//8+2)
        expected["x_pointer"] = expected["x_pointer"]//8*(int(packet["pointer_bits"])//8)
        expected["schedule_control"] = sum(integer(packet,"header","edges","run_headers"))
    require(expected==parts,"Trace repricing")


def late(phase,evidence,manifest,inputs,h5):
    base = BASE/f"phase{phase}"
    split = "development" if phase==4 else "held_out"
    p = index(csv_read(base/"packets.csv"),"patch","precision","format")
    t = index(csv_read(base/"traffic.csv"),"patch","budget_kib","memory","format","route")
    a = index(csv_read(base/"alignment.csv"),"patch","budget_kib","memory","format")
    cases = json_read(base/"validation.json")
    run = json_read(base/"run.json")
    predictions = index([r for r in csv_read(BASE/"phase2/candidates.csv") if r["alignment"]=="packed"],
                        "patch","precision","format")
    counts = dict(packets=len(p),direct_csr=0,trace=0,B=0,full=0,reused=0,traffic=len(t))
    for patch,case in cases.items():
        require(not case.get("failures"),"Unexpected failure in successful release")
        f = fingerprint(case["inputs"],patch,inputs,h5)
        input_ref = json.dumps(f,sort_keys=True,separators=(",",":"))
        raw = TMP/f"exp014-phase{phase}"/patch
        hashes = run["raw_file_sha256"][patch] if phase==4 else case["raw_sha256"]
        files = {name:evidence.read(raw/name,h) for name,h in hashes.items()}
        require(json.loads(files["run.json"])==run["patches"][patch],"Aggregated run provenance")
        local = json.loads(files["validation.json"])
        require(local=={k:v for k,v in case.items() if k not in ("raw_sha256","raw_location")},"Aggregated validation")
        for name, keys, target in (("packets",("patch","precision","format"),p),
                                   ("traffic",("patch","budget_kib","memory","format","route"),t),
                                   ("alignment",("patch","budget_kib","memory","format"),a)):
            raw_table = raw_rows(files[name+".csv"])
            require(len(raw_table)==sum(k[0]==patch for k in target),"Raw/published condition cardinality")
            for row in raw_table:
                published = target[tuple(row[k] for k in keys)]
                require(all(published[k]==v for k,v in row.items()),"Raw/published row drift")
        for k, packet in p.items():
            if k[0]!=patch:
                continue
            _,prec,fmt = k
            packet_ok(packet)
            check = case["csr"].get(fmt) if prec=="F18" else None
            if check:
                csrok(check,packet["active_contributions"])
                require(check==case["csr"]["B0"],"F18 output equality")
                counts["direct_csr"]+=1
            ledger_check = check or (case["csr"]["B0"] if prec=="F18" else None)
            if phase==4:
                predicted = predictions[patch,prec,PHASE2_NAMES[fmt]]["candidate_bytes"]
                require(packet["delta_bytes"]=="0" and packet["round_trip"]=="executed_bit_exact"
                        and packet["packet_bytes"]==packet["expected_bytes"]==predicted,"Phase 4 packet evidence")
            addrow(manifest,phase=phase,split=split,family="packet",patch=patch,precision=prec,format=fmt,
                   gene_bits=packet["gene_bits"],pointer_bits=packet["pointer_bits"],status="pass",executed=True,
                   inferred=prec=="F18" and not check,alignment="packed",input_sha256_ref=input_ref,
                   packet_sha256=packet["sha256"],run_git=SHAS[phase-1],**csr_fields(ledger_check),
                   **evidence_ref(raw/"packets.csv",files["packets.csv"]))
        for bkey,ledger in case["ledgers"].items():
            budget,memory = bkey.split("/")
            model = case["model_validation" if phase==4 else "models"][bkey]
            csrok(model.get("model_csr",case["csr"]["B0"]))
            ledgers_ok(ledger)
            cap = partition(int(budget),memory)
            require(ledger["capacity"]["cache"]==cap.cache and ledger["capacity"]["accumulator"]==cap.accumulator
                    and ledger["peak"]["io"]+84<=cap.io and ledger["peak"]["total"]+84<=cap.total,"Same-total capacity")
            new = model["evidence"]=="executed_full_value"
            counts["full" if new else "reused"]+=1
            counts["trace"]+=1
            addrow(manifest,phase=phase,split=split,family="value_and_access_trace",patch=patch,precision="F18 value",
                   format="B0",gene_bits=32,pointer_bits=64,budget_kib=budget,memory=memory,reserve=cap.reserve,
                   cache=cap.cache,accumulator=cap.accumulator,status="pass",executed=new,reused=not new,
                   input_sha256_ref=input_ref,packet_sha256=p[patch,"F18","B0"]["sha256"],run_git=SHAS[phase-1],
                   **csr_fields(case["csr"]["B0"]),**evidence_ref(raw/"validation.json",files["validation.json"]))
        for k,r in t.items():
            if k[0]!=patch:
                continue
            _,budget,memory,fmt,route = k
            packet = p[patch,"F18",fmt]
            ledger=case["ledgers"][f"{budget}/{memory}"]
            parent=case["ledgers"][f"{budget}/M0"]["kernel_dram_total_bytes"]
            audit_boundary(r,ledger,packet,parent)
            if route=="B":
                counts["B"]+=1
                require(integer(r,"map_lookup_bytes","x_payload","x_pointer")==
                        integer(a[patch,budget,memory,fmt],"map_bytes","x_payload","x_pointer"),"B alignment anchor")
                base_map = a[patch,budget,memory,"B0"]
                require(integer(base_map,"map_bytes","map_probes","miss_lookups")==
                        integer(a[patch,budget,memory,fmt],"map_bytes","map_probes","miss_lookups")
                        and int(base_map["map_bytes"])==4*int(base_map["map_probes"]),"Common sorted-map traffic")
            addrow(manifest,phase=phase,split=split,family="boundary",patch=patch,precision="F18 value",format=fmt,
                   gene_bits=packet["gene_bits"],pointer_bits=packet["pointer_bits"],budget_kib=budget,memory=memory,
                   reserve=r["reserve_bytes"],cache=r["cache_bytes"],accumulator=r["accumulator_bytes"],route=route,
                   address="legacy + miss-only sorted map sensitivity",alignment="packed + 16/64 B sensitivity",
                   status="pass",executed=False,repriced=route=="B",inferred=route!="B",
                   input_sha256_ref=input_ref,packet_sha256=packet["sha256"],run_git=SHAS[phase-1],
                   **csr_fields(case["csr"]["B0"]),**evidence_ref(raw/"traffic.csv",files["traffic.csv"]))
    if phase==5:
        frozen = csv_read(base/"condition-manifest.csv")
        require(len(frozen)==80 and all(r["status"]=="pass" for r in frozen),"Phase 5 fixed condition matrix")
    return counts
