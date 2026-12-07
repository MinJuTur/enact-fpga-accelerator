"""Phase 8-B audit: seals, prior and Phase 8-A outputs, scope counts, acceptance counts, file inventory and regression.

Read-only on every prior result. Writes only under results/exp019/phase8b (and a scratch copy under results/tmp).
"""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from .evaluation_protocol import digest, patch_inputs, verify_seal
from .phase5 import PRIOR, RAW, REPO, read
from .phase6b import SEAL
from .phase8a_report import integrity, regression

OUT = PRIOR / "phase8b"
P8A = PRIOR / "phase8a"
MAIN8A = RAW / "exp019-phase8a/main"
REPLAY8A = RAW / "exp019-phase8a/replay"
PE_REFERENCE = REPO / "references/exp019_yeji_pe_reference.md"
PE_REFERENCE_SHA = "9de1cd9b73cca98ac340455a903abd3ba1cf44ff45bead65d189b92dca91af84"
DEV_PATCHES = ("patch_3_2", "patch_3_5", "patch_5_5", "patch_1_2")
TEXT = {".py", ".md", ".csv", ".json", ".svg", ".txt", ".ps1", ".cpp", ".sha256", ".toml", ".cfg"}
ACCEPTANCE = {"phase1b": "contract-checks.csv", "phase5": "acceptance.csv", "phase6a": "acceptance.csv",
              "phase6b": "acceptance-contract-checks.csv", "phase7 (Phase 6-B audit)": "phase6b-acceptance-audit.csv",
              "phase7": "phase7-acceptance.csv", "phase7a": "acceptance.csv", "phase8a": "acceptance.csv"}


def rows(path):
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write(path, items):
    items = list(items)
    fields = list(dict.fromkeys(k for r in items for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(items)


def phase8a_outputs():
    """Phase 8-A published outputs, raw checkpoints, replays and run manifest."""
    manifest = read(P8A / "manifest.json")
    changed = [n for n, h in manifest["outputs"].items() if digest(P8A / n) != h]
    raw_manifest = read(MAIN8A / "manifest.json")
    checkpoints = sorted(p for p in MAIN8A.rglob("*.json") if p.name != "manifest.json")
    status = Counter(read(p)["status"] for p in checkpoints)
    failures = sorted(str(p.relative_to(MAIN8A)) for p in MAIN8A.rglob("*") if p.is_file() and "fail" in p.name.lower())
    replays = sorted(p for p in REPLAY8A.rglob("*.json") if p.name != "manifest.json")
    src = Path(__file__).parent
    sources_now = {n: digest(src / n) == h for n, h in manifest["new_sources"].items()}
    run_sources_now = {n: digest(src / n) == h for n, h in raw_manifest["sources"].items()}
    return dict(outputs_checked=len(manifest["outputs"]), outputs_changed=changed,
                manifest_sha256=digest(P8A / "manifest.json"),
                run_manifest_copy_equals_raw=digest(P8A / "run-manifest.json") == digest(MAIN8A / "manifest.json"),
                protocol_sha256=digest(src / "phase8a_protocol.json"),
                protocol_equals_manifest=digest(src / "phase8a_protocol.json") == manifest["protocol_sha256"] == raw_manifest["protocol_sha256"],
                protocol_copy_equal=digest(P8A / "protocol.json") == digest(src / "phase8a_protocol.json"),
                phase7a_protocol_in_run=raw_manifest["phase7a_protocol_sha256"],
                new_sources_unchanged=sources_now, run_sources_unchanged=run_sources_now,
                raw_checkpoints=len(checkpoints), raw_status=dict(status), failure_files=failures,
                raw_checkpoint_sha256={str(p.relative_to(MAIN8A)).replace("\\", "/"): digest(p) for p in checkpoints},
                replay_checkpoints=len(replays),
                replay_checkpoint_sha256={str(p.relative_to(REPLAY8A)).replace("\\", "/"): digest(p) for p in replays},
                acceptance={s: n for s, n in Counter(r["status"] for r in rows(P8A / "acceptance.csv")).items()},
                gates={r["gate"]: r["result"] for r in rows(P8A / "gate-evaluation.csv")})


def probe_stream_identity():
    """Are the index streams of conditions that share patch and precision identical? (pooled counts repeat them)."""
    groups = defaultdict(list)
    for p in sorted(MAIN8A.rglob("*.json")):
        if p.name == "manifest.json":
            continue
        r = read(p)
        f = r["case"][2]
        ix = r["index"]
        key = {k: ix[k] for k in ("contributions", "lookup_probes", "hits", "inserts", "drain_probes", "drain_scan_words", "max_probe")}
        groups[r["patch"], f].append((r["case_id"], json.dumps(r["apply_probe_histogram"], sort_keys=True), json.dumps(key, sort_keys=True)))
    out = []
    for (patch, f), items in sorted(groups.items()):
        out.append(dict(patch=patch, fraction=f, conditions=len(items), histograms_identical=len({h for _, h, _ in items}) == 1,
                        index_counters_identical=len({k for _, _, k in items}) == 1,
                        contributions=json.loads(items[0][2])["contributions"]))
    return out


def scope_counts():
    """Row counts and unique patches of the published per-condition tables (no raw data needed)."""
    spec = {
        "phase1a conditions": ("phase1a/conditions.csv", None),
        "phase1b synthetic matrix": ("phase1b/synthetic-matrix.csv", None),
        "phase1b real smoke": ("phase1b/smoke-test.csv", None),
        "phase2a F18 control": ("phase2a/f18-control-results.csv", None),
        "phase2a F16 reproduction": ("phase2a/f16-reproduction.csv", None),
        "phase2a F23 diagnostic": ("phase2a/f23-diagnostic.csv", None),
        "phase2b precision sweep": ("phase2b/precision-sweep.csv", None),
        "phase2b FP32": ("phase2b/fp32-comparison.csv", None),
        "phase2b ENACT FP64 reference": ("phase2b/enact-reference-validation.csv", None),
        "phase3 functional": ("phase3/functional-validation.csv", None),
        "phase4 functional": ("phase4/functional-validation.csv", None),
        "phase5 functional": ("phase5/functional-validation.csv", None),
        "phase6a variant validation": ("phase6a/variant-validation.csv", None),
        "phase6b evaluation matrix": ("phase6b/evaluation-matrix-results.csv", None),
        "phase7a functional (bounded A, development)": ("phase7a/functional-validation.csv", None),
        "phase8a functional (bounded A, holdout)": ("phase8a/functional-validation.csv", None),
        "phase8a forced fixtures": ("phase8a/forced-fixtures.csv", None),
    }
    out = []
    for label, (path, _) in spec.items():
        p = PRIOR / path
        if not p.exists():
            out.append(dict(scope=label, file=path, rows=None, unique_patches=None, status_counts=None))
            continue
        rs = rows(p)
        cols = rs[0].keys() if rs else []
        pcol = next((c for c in ("patch", "patch_id") if c in cols), None)
        scol = next((c for c in ("status", "pass", "result") if c in cols), None)
        out.append(dict(scope=label, file=path, rows=len(rs),
                        unique_patches=len({r[pcol] for r in rs}) if pcol else None,
                        patches=";".join(sorted({r[pcol] for r in rs})) if pcol and len({r[pcol] for r in rs}) <= 10 else "",
                        status_counts=json.dumps(Counter(r[scol] for r in rs)) if scol else ""))
    rep6b = read(PRIOR / "phase6b/reproducibility.json")
    out.append(dict(scope="phase6b replays", file="phase6b/reproducibility.json", rows=len(rep6b),
                    status_counts=json.dumps(Counter(r["status"] for r in rep6b))))
    out.append(dict(scope="phase7a replays", file="phase7a/reproducibility.json", rows=len(read(PRIOR / "phase7a/reproducibility.json"))))
    out.append(dict(scope="phase8a replays", file="phase8a/reproducibility.json", rows=len(read(P8A / "reproducibility.json")["phase8a"])))
    return out


def acceptance_counts():
    out = {}
    for phase, name in ACCEPTANCE.items():
        folder = phase.split(" ")[0]
        rs = rows(PRIOR / folder / name)
        out[phase] = dict(file=f"results/exp019/{folder}/{name}", counts=dict(Counter(r["status"] for r in rs)),
                          not_pass=[{k: r[k] for k in list(r)[:3]} for r in rs if r["status"] != "PASS"])
    return out


def development_inputs(data_root):
    """File-level fingerprints of the four development patches against Phase 2-B (H5 hashed once)."""
    from .evaluation_protocol import fingerprint
    known = read(PRIOR / "phase2b/input-fingerprints.json")
    h5 = fingerprint({"h5": data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    return {p: patch_inputs(data_root, p, h5) == known[p]["files"] for p in DEV_PATCHES}


DATA_ROOT = None


def private_markers():
    """Strings that must not appear in public files. Only flag names are written, never the values.

    The account name is not a marker: it is also a researcher's name that the documents cite on purpose.
    Local folder names come from the --data-root argument, so no private path is written in this source.
    """
    markers = {"user_profile_path": os.environ.get("USERPROFILE", ""), "computer_name": os.environ.get("COMPUTERNAME", "")}
    if DATA_ROOT is not None:
        home = Path(os.environ.get("USERPROFILE", "~")).resolve()
        try:
            parts = DATA_ROOT.resolve().relative_to(home).parts
        except ValueError:
            parts = DATA_ROOT.resolve().parts[1:]
        for i, part in enumerate(parts[:2]):
            markers[f"data_root_component_{i}"] = part
    markers = {k: v for k, v in markers.items() if v and len(v) >= 4}
    patterns = {"windows_user_path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>]+", re.I),
                "token_like": re.compile(r"(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})")}
    return markers, patterns


def reference_lines():
    if not PE_REFERENCE.exists():
        return set()
    text = PE_REFERENCE.read_text(encoding="utf-8", errors="replace")
    return {line.strip() for line in text.splitlines() if len(line.strip()) >= 40}


def scan(path, markers, patterns, ref_lines):
    flags = []
    if path.suffix.lower() in TEXT:
        text = path.read_text(encoding="utf-8", errors="replace")
        flags += [k for k, v in markers.items() if v.lower() in text.lower()]
        flags += [k for k, p in patterns.items() if p.search(text)]
        if ref_lines:
            lines = {line.strip() for line in text.splitlines()}
            shared = len(ref_lines & lines)
            if shared:
                flags.append(f"verbatim_lines_from_private_pe_reference={shared}")
    return flags


def classify(rel):
    parts = rel.split("/")
    if parts[0] == "experiments":
        name = parts[-1]
        if name.startswith("test_"):
            return "test"
        if name.endswith(".json") and "protocol" in name:
            return "protocol"
        if name.endswith(".md"):
            return "contract or note"
        return "source"
    if parts[0] == "results":
        if rel.endswith(".svg"):
            return "figure"
        if rel.endswith(".md"):
            return "report"
        return "summary result"
    return "other"


def inventory():
    markers, patterns, ref_lines = *private_markers(), reference_lines()
    public, excluded = [], []
    roots = [REPO / "experiments/exp019", PRIOR]
    for root in roots:
        for p in sorted(root.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(REPO)).replace("\\", "/")
            flags = scan(p, markers, patterns, ref_lines)
            size = p.stat().st_size
            tracked = subprocess.run(["git", "ls-files", "--error-unmatch", rel], cwd=REPO, capture_output=True).returncode == 0
            ignored = subprocess.run(["git", "check-ignore", "-q", rel], cwd=REPO).returncode == 0
            review = []
            if flags:
                review.append("private-marker scan: " + ",".join(flags))
            if size > 2_000_000:
                review.append(f"large derived file ({size / 1e6:.1f} MB); exclude or replace by a summary")
            if rel.endswith("environment.json"):
                review.append("machine description (CPU, RAM, packages); no personal identifier found by the scan")
            public.append(dict(path=rel, kind=classify(rel), bytes=size, sha256=digest(p), git_tracked=tracked, git_ignored=ignored,
                               status="review" if review else "public candidate", review_reason="; ".join(review)))
    for name, path, reason in (
            ("private PE reference", PE_REFERENCE, "report-based private reference; .git/info/exclude; never publish or quote"),
    ):
        excluded.append(dict(item=name, path=str(path.relative_to(REPO)).replace("\\", "/"), present=path.exists(),
                             bytes=path.stat().st_size if path.exists() else None,
                             sha256_matches=digest(path) == PE_REFERENCE_SHA if path.exists() else None,
                             git_ignored=subprocess.run(["git", "check-ignore", "-q", str(path.relative_to(REPO))], cwd=REPO).returncode == 0,
                             reason=reason))
    tmp = RAW
    for folder in sorted(tmp.glob("exp019-*")):
        files = [p for p in folder.rglob("*") if p.is_file()]
        excluded.append(dict(item="raw checkpoints and scratch", path=str(folder.relative_to(REPO)).replace("\\", "/"), present=True,
                             files=len(files), bytes=sum(p.stat().st_size for p in files),
                             git_ignored=subprocess.run(["git", "check-ignore", "-q", str(folder.relative_to(REPO)) + "/x"], cwd=REPO).returncode == 0,
                             reason="raw per-condition checkpoints, Host JSON and scratch; local only (results/tmp in .gitignore)"))
    excluded.append(dict(item="ENACT supporting files (H5, geometry, lookup, reference CSV)", path="<local data root, outside the repository>",
                         present=None, reason="raw input data; publicly downloadable is not the same as redistributable; pass by --data-root"))
    excluded.append(dict(item="virtual environments", path="C:/dev/venvs/... and .venv", present=None, reason="local environment; .gitignore"))
    for rel in ("precision_pe",):
        p = REPO / rel
        if p.exists():
            excluded.append(dict(item="team member code location", path=rel, present=True,
                                 files=sum(1 for q in p.rglob("*") if q.is_file()),
                                 reason="team member area; not modified; only README present (not integrated code)"))
    return public, excluded


def cli_usage(modules):
    out = {}
    for m in modules:
        done = subprocess.run([sys.executable, "-B", "-m", f"experiments.exp019.{m}", "--help"], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=os.environ | {"PYTHONIOENCODING": "utf-8"})
        text = done.stdout.strip()
        out[m] = dict(returncode=done.returncode, usage=" ".join(text.split("\n\n")[0].split()) if text else done.stderr.strip()[-300:])
    return out


def clean_copy_tests(scratch):
    """Run every test module from a copy that holds only the public code experiments/ and src/ (no results/, references/ or data)."""
    if scratch.exists():
        raise SystemExit(f"Scratch folder exists, refusing to overwrite: {scratch}")
    for part in ("experiments", "src"):
        shutil.copytree(REPO / part, scratch / part, ignore=shutil.ignore_patterns("__pycache__"))
    results = {}
    for d in sorted((scratch / "experiments").iterdir()):
        if not d.is_dir():
            continue
        for t in sorted(d.glob("test*.py")):
            mod = f"experiments.{d.name}.{t.stem}"
            done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", mod], cwd=scratch, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  env=os.environ | {"PYTHONIOENCODING": "utf-8"})
            ran = re.search(r"Ran (\d+) tests", done.stderr)
            tail = done.stderr.strip().splitlines()[-1] if done.stderr.strip() else ""
            err = re.findall(r"^(\w*Error|FileNotFoundError|ModuleNotFoundError)[^\n]*", done.stderr, re.M)
            results[mod] = dict(tests=int(ran.group(1)) if ran else None, ok=done.returncode == 0, tail=tail,
                                first_error=(err[0][:160] if err else ""))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, help="local ENACT human_colorectal folder (input fingerprints only)")
    parser.add_argument("--scratch", type=Path, default=RAW / "exp019-phase8b/clean-copy")
    parser.add_argument("--skip-regression", action="store_true")
    parser.add_argument("--skip-clean-copy", action="store_true")
    args = parser.parse_args()
    global DATA_ROOT
    DATA_ROOT = args.data_root
    OUT.mkdir(parents=True, exist_ok=True)
    seal = integrity(MAIN8A)
    protocol = verify_seal(SEAL, args.data_root)
    audit = dict(
        sealed=seal,
        holdout_inputs_rehashed=args.data_root is not None, holdout_input_patches=sorted(protocol["input_fingerprints"]),
        development_inputs_equal_phase2b=development_inputs(args.data_root) if args.data_root else None,
        pe_reference_sha256_matches=digest(PE_REFERENCE) == PE_REFERENCE_SHA,
        phase7a_manifest_sha256=digest(PRIOR / "phase7a/manifest.json"),
        phase7a_protocol_sha256=read(PRIOR / "phase7a/manifest.json")["protocol_sha256"],
        phase8a=phase8a_outputs(),
        probe_stream_identity=probe_stream_identity(),
        scope_counts=scope_counts(),
        acceptance=acceptance_counts(),
        cli=cli_usage(("input_audit", "phase1b", "phase2a", "phase2b", "phase3", "phase4", "phase5", "phase6a", "heldout_evaluation",
                       "summarize_heldout", "plot_heldout", "phase7", "phase7a", "phase7a_cache_audit", "phase7a_report", "phase8a",
                       "phase8a_report", "phase8b_audit", "phase8b_report")),
        git=dict(head=subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip(),
                 branch=subprocess.run(["git", "branch", "--show-current"], cwd=REPO, capture_output=True, text=True).stdout.strip(),
                 status=subprocess.run(["git", "status", "--short"], cwd=REPO, capture_output=True, text=True).stdout.split("\n")[:-1],
                 staged=subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=REPO, capture_output=True, text=True).stdout.strip(),
                 tracked_diff=subprocess.run(["git", "diff", "--stat"], cwd=REPO, capture_output=True, text=True).stdout.strip()))
    if not args.skip_clean_copy:
        audit["clean_copy_tests"] = clean_copy_tests(args.scratch)
    public, excluded = inventory()
    write(OUT / "public-file-inventory.csv", public)
    write(OUT / "excluded-file-inventory.csv", excluded)
    (OUT / "integrity-audit.json").write_text(json.dumps(audit, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    reg = None if args.skip_regression else regression()
    if reg is not None:
        (OUT / "regression-results.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")
    p8 = audit["phase8a"]
    print("phase6b changed", seal["phase6b_changed"], "phase7", seal["phase7_changed"], "phase7a", seal["phase7a_changed"],
          "phase8a", p8["outputs_changed"], "raw", p8["raw_checkpoints"], p8["raw_status"], "replays", p8["replay_checkpoints"])
    print("dev inputs", audit["development_inputs_equal_phase2b"], "review files", sum(r["status"] == "review" for r in public), "regression", reg)


if __name__ == "__main__":
    main()
