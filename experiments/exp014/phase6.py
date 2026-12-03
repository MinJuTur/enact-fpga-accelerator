"""Audit EXP-014 historical runs, immutable inputs and transfer-boundary accounting."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from .compressed import FORMATS, checked_address
from .phase4 import csv_read, json_read, write_output
from .phase4_models import partition
from .phase5 import ROOT, git, lf, verify_protocol

SHAS = (
    "f81caf06482807f934591c0e4f0dad16f98391fd", "d57f2f2370dd159ade6a25f5b907b7692f969636",
    "3c8f8df9bf5c9242583ead4d4e6d93142644e77f", "51dc89649b90c46661ac4d8f1ea5e2e19969ee6a",
    "ef96705454d16474e6fc079217e1ec05bd5db2c5", "981692040211ac56a1ac1abf47e60e0eb0b917f4",
)
BASE = ROOT/"results/exp014"
TMP = BASE.parent/"tmp"
KEYS = ("x_payload","x_pointer","partial_read","partial_write","schedule_control","address_index","output","output_reorder")
FIELDS = ("header","linked_map","pointers","entries","edges","run_headers","padding")
HASHES = ("indptr","indices","values","overflow")


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def filehash(data):
    return sha256(data).hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def chain():
    rows = []
    for phase, (parent, commit) in enumerate(zip(SHAS,SHAS[1:]),1):
        require(git("rev-parse",f"{commit}^").decode().strip()==parent, f"Phase {phase} ancestry")
        rows.append(dict(phase=phase,parent=parent,commit=commit,files=git(
            "diff-tree","--no-commit-id","--name-status","-r",commit).decode().splitlines()))
    return rows


def source_audit():
    recipes = json_read(ROOT/"results/exp013/reproducibility/evidence-manifest.json")["mixed_checkout_recipes"]
    runs = [json_read(BASE/"b3-value-64.json")["provenance"]]
    runs.extend(json_read(BASE/f"phase{i}/run.json")["provenance"] for i in (2,3))
    records = []
    for phase in (4,5):
        items = json_read(BASE/f"phase{phase}/run.json")["patches"]
        require(len({item["provenance"]["git_head"] for item in items.values()})==1, "Mixed run bases")
        runs.append(next(iter(items.values()))["provenance"])
        for patch, part in items.items():
            require(part["provenance"]==runs[-1],f"{patch}: mixed source/host provenance")
    for phase, meta in enumerate(runs,1):
        require(meta["git_head"]==SHAS[phase-1],f"Phase {phase} executed base")
        shared = meta.get("source_hashes",{})
        historical = meta[f"phase{phase if phase>1 else 13}_source_sha256"]
        for name, expected in (shared | historical).items():
            if "/" not in name:
                name = f"experiments/exp014/{name}"
            blob = git("show",f"{SHAS[phase]}:{name}")
            expected_worktree = expected["working_tree_sha256"] if isinstance(expected,dict) else expected
            # Candidate commit may normalize CRLF. Compare reconstructed CRLF and
            # the preserved current file separately. Never treat unknown hashes as LF drift.
            current = (ROOT/name).read_bytes()
            styles = {"blob":blob,"blob_as_crlf":lf(blob).replace(b"\n",b"\r\n"),"current":current}
            if name in recipes and filehash(lf(blob))==recipes[name]["lf_normalized"]:
                parts = lf(blob).split(b"\n")
                for line in recipes[name]["crlf_lines_1_based"]:
                    parts[line-1] += b"\r"
                styles["historical_mixed_recipe"] = b"\n".join(parts)
            if isinstance(expected,dict) and expected.get("git_blob_sha256"):
                require(filehash(blob)==expected["git_blob_sha256"],f"{name}: recorded Git blob differs")
            matched = [k for k,b in styles.items() if filehash(b)==expected_worktree and lf(b)==lf(blob)]
            require(matched,f"Phase {phase}: unexplained source drift {name}")
            records.append(dict(phase=phase,path=name,run_base=meta["git_head"],source_commit=SHAS[phase],
                                working_sha256=expected_worktree,blob_sha256=filehash(blob),
                                current_lf_equal=lf(current)==lf(blob),reconciliation="+".join(matched)))
    return records


class Evidence:
    """Read the local original or its exact ZIP member, without restoring over files."""
    def __init__(self, archive=None):
        self.archive = archive
        self.members = {}
        if archive:
            self.members = json_read(archive.with_name("evidence-manifest.json"))["files"]
            require(filehash(archive.read_bytes())==json_read(archive.with_name("evidence-manifest.json"))["zip_sha256"],
                    "Evidence ZIP hash")
            with ZipFile(archive) as z:
                require(sorted(z.namelist())==sorted(self.members),"Evidence ZIP member inventory")
                for name, expected in self.members.items():
                    require(filehash(z.read(name))==expected,f"Evidence ZIP member hash: {name}")

    def read(self,path,expected=None):
        name = relative(path)
        if path.is_file():
            data = path.read_bytes()
        else:
            require(name in self.members, f"Missing evidence {name}")
            with ZipFile(self.archive) as z:
                data = z.read(name)
        if name in self.members:
            require(filehash(data)==self.members[name],f"Archived evidence drift {name}")
        if expected:
            require(filehash(data)==expected,f"Recorded hash mismatch {name}")
        return data


def fingerprint(case, patch, inputs, h5):
    f = case["fingerprints"]["sha256"]
    require(f["h5"]==h5 and all(f[k]==inputs[patch][f"{k}_sha256"] for k in ("bins","cells","lookup","reference")),
            f"{patch}: EXP-011 data hashes")
    stats = case["exp011"]["input_metrics"]
    require(stats["features"]==18085 and case["signatures"]["shape"]==[stats["bins"],18085],
            f"{patch}: feature scope")
    return f


def csrok(csr,active=None):
    require(csr["passed"] and csr["canonical"] and csr["arithmetic_mode"]=="value" and
            set(csr["sha256"])==set(HASHES) and all(csr[k]==0 for k in
                ("support_mismatches","value_mismatches","overflow_mismatches","max_abs_error")), "CSR evidence")
    if active is not None:
        require(int(active)==csr["reference_statistics"]["active_contributions"],"CSR active contribution mismatch")


def addrow(rows, **kw):
    # Uniform schema also makes empty/nonapplicable fields explicit.
    fields = ("phase","split","family","patch","precision","format","gene_bits","pointer_bits","budget_kib",
              "memory","reserve","cache","accumulator","route","address","alignment","executed","reused",
              "repriced","inferred","status","reason","input_sha256_ref","packet_sha256","csr_indptr","csr_indices",
              "csr_values","csr_overflow","run_git","raw_path","raw_sha256")
    rows.append({k:kw.get(k) for k in fields})


def evidence_ref(path, data):
    return dict(raw_path=relative(path),raw_sha256=filehash(data))


def ledgers_ok(ledger):
    part = ledger["breakdown"]
    require(sum(part.values())==ledger["kernel_dram_total_bytes"] and not any(ledger["live"].values()),"Model ledger sum")
    require(ledger["pcie"]["h2d_x"]+ledger["pcie"]["h2d_schedule"]==ledger["dma_dram"]["dma_preload"]
            and ledger["pcie"]["d2h"]==ledger["dma_dram"]["dma_readback"]==part["output"],"Model transfer boundaries")
    require(ledger["peak"]["accumulator"]<=ledger["capacity"]["accumulator"]
            and ledger["peak"]["total"]<=ledger["capacity"]["total"],"Model memory capacity")


def representative(evidence):
    p = TMP/"exp014-phase6-development/development.json"
    raw = evidence.read(p)
    dev = json.loads(raw)
    require(set(dev["results"])=={"B0","C3","C7"} and dev["patch"]=="patch_3_2" and dev["memory"]=="M1",
            "Development replay scope")
    old = json_read(BASE/"phase4/validation.json")["patch_3_2"]
    require(dev["trace_sha256"]==old["model_validation"]["64/M1"]["trace_sha256"],"Development trace hash")
    for fmt, item in dev["results"].items():
        csrok(item["csr"])
        require(item["csr"]==old["csr"]["B0"],"Development replay CSR")
        row = next(r for r in csv_read(BASE/"phase4/packets.csv")
                   if (r["patch"],r["precision"],r["format"])==("patch_3_2","F18",fmt))
        require(item["packet_sha256"]==row["sha256"] and item["packet_bytes"]==int(row["packet_bytes"]),
                "Development replay packet")
        row = next(r for r in csv_read(BASE/"phase4/traffic.csv") if
                   (r["patch"],r["budget_kib"],r["memory"],r["format"],r["route"])==("patch_3_2","64","M1",fmt,"B"))
        require(item["kernel_bytes"]==int(row["kernel_bytes"]) and item["map_bytes"]==int(row["map_lookup_bytes"])
                and item["breakdown"]=={k:int(row[k]) for k in KEYS},"Development replay ledger")
    for name in ("packets.csv","traffic.csv","alignment.csv","validation.json"):
        old = evidence.read(TMP/"exp014-phase5/patch_6_0"/name)
        repeat = evidence.read(TMP/"exp014-phase6-held/patch_6_0"/name)
        require(old==repeat,f"Isolated held-out deterministic mismatch: {name}")
    original = json.loads(evidence.read(TMP/"exp014-phase5/patch_6_0/run.json"))
    isolated = json.loads(evidence.read(TMP/"exp014-phase6-held/patch_6_0/run.json"))
    worktree_key = "protocol_worktree_sha256"
    require({k:v for k,v in original["integrity"].items() if k!=worktree_key}==
            {k:v for k,v in isolated["integrity"].items() if k!=worktree_key},"Isolated protocol proof")
    blob = git("show",f"{SHAS[4]}:experiments/exp014/evaluation-protocol.json")
    accepted = {filehash(lf(blob)),filehash(lf(blob).replace(b"\n",b"\r\n"))}
    require({original["integrity"][worktree_key],isolated["integrity"][worktree_key]}<=accepted,
            "Unexplained checkout protocol bytes")
    return dict(development=dict(patch="patch_3_2",precision="F18",budget_kib=64,memory="M1",
                                 formats=list(dev["results"]),raw_sha256=filehash(raw),trace_sha256=dev["trace_sha256"]),
                isolated_held_out=dict(patch="patch_6_0",checkout=isolated["provenance"]["git_head"],
                    checkout_status=isolated["provenance"]["git_status"],
                    protocol_worktree_original_sha256=original["integrity"][worktree_key],
                    protocol_worktree_isolated_sha256=isolated["integrity"][worktree_key],
                    matched_files=["packets.csv","traffic.csv","alignment.csv","validation.json"],
                    timings_excluded=True))


def audit(output,evidence):
    from .phase6_checks import early, index, late

    protocol, proof = verify_protocol()
    ancestry = chain()
    sources = source_audit()
    inputs = {r["patch"]:r for r in csv_read(ROOT/"results/exp011/all/patch_manifest.csv")}
    h5 = json_read(ROOT/"results/exp011/all/metadata.json")["h5_sha256"]
    rows = []
    histogram = early(evidence,rows,inputs,h5)
    counts = {str(n):late(n,evidence,rows,inputs,h5) for n in (4,5)}
    p3 = index(csv_read(BASE/"phase3/packets.csv"),"patch","precision","format")
    p4 = index(csv_read(BASE/"phase4/packets.csv"),"patch","precision","format")
    require(all(r["packet_sha256"]==p4[k]["sha256"] for k,r in p3.items()),"Phase 3/4 packet identity")
    require(set(protocol["patches"])=={r["patch"] for r in rows if r["split"]=="held_out"},"Frozen patch use")
    development = {r["patch"] for r in rows if r["phase"]==4}
    require(not development.intersection(protocol["patches"]),"Development and held-out overlap")
    expected_formats = {"B0","C3","C7"}
    grid = {(r["patch"],r["precision"],r["format"]) for r in rows if r["phase"]==5 and r["family"]=="packet"}
    require(grid=={(p,f,n) for p in protocol["patches"] for f in ("F18","F23") for n in expected_formats},
            "Held-out packet coverage")
    boundary_grid = {(r["patch"],int(r["budget_kib"]),r["memory"],r["format"],r["route"])
                     for r in rows if r["phase"]==5 and r["family"]=="boundary"}
    require(boundary_grid=={(p,b,m,n,a) for p in protocol["patches"] for b in protocol["budgets_kib"]
                           for m in ("M0","M1") for n in expected_formats for a in ("A1","A2","B")},
            "Held-out boundary coverage")
    rep = representative(evidence)
    output.mkdir(parents=True,exist_ok=False)
    write_output(output,"condition-manifest.csv",rows)
    write_output(output,"source-audit.csv",sources)
    write_output(output,"audit.json",dict(protocol=proof,ancestry=ancestry,counted_conditions=counts,
                 manifest_families=dict(Counter(r["family"] for r in rows)),
                 phase6_source_sha256={p.name:filehash(p.read_bytes()) for p in sorted(Path(__file__).parent.glob("phase6*.py"))},
                 phase3_phase4_matching_packets=len(p3),phase2_full_local_histogram_verified=histogram,
                 representative=rep))
    print("Audited",len(rows),"manifest rows;",counts,flush=True)


def pack(output):
    """Package compact raw evidence only, preserving its original bytes."""
    dirs = ("exp014-phase1","exp014-phase2-final","exp014-phase3","exp014-phase4","exp014-phase5",
            "exp014-phase6-held","exp014-phase6-development")
    names = {"b3-value-64.json","packets.csv","traffic.csv","alignment.csv","validation.json","run.json",
             "boundaries.csv","fallback-timing.json","development.json","candidates.csv","workload.csv",
             "alternate-streams.csv","cache-replay.json"}
    entries = sorted(p for name in dirs for p in (TMP/name).rglob("*") if p.is_file() and p.name in names)
    files = {}
    with ZipFile(output/"evidence.zip","x",compression=ZIP_DEFLATED) as z:
        for path in entries:
            data = path.read_bytes()
            require(not re.search(r"(?<![A-Za-z])[A-Za-z]:[/\\]|[/\\](?:Users|home)[/\\]",data.decode("utf-8")),
                    f"Absolute personal path in {relative(path)}")
            name = relative(path)
            files[name] = filehash(data)
            z.writestr(ZipInfo(name),data,compress_type=ZIP_DEFLATED)
    require(len(files)>0,"No evidence to package")
    write_output(output,"evidence-manifest.json",dict(files=files,zip_sha256=filehash((output/"evidence.zip").read_bytes())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--pack",action="store_true")
    args=parser.parse_args()
    audit(args.output,Evidence(args.archive))
    if args.pack:
        pack(args.output)


if __name__=="__main__":
    # Use the package module as the shared definitions when launched with -m.
    from .phase6 import main
    main()
