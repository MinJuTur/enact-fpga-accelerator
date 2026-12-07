"""Phase 9-A release audit: preservation checks, publication safety scan, release inventory and manifest, public snapshot tests.

Read-only on every prior result. Writes under results/exp019/phase9a (published files) and results/tmp/exp019-phase9a (local logs).
No Git write operation is performed here. Subcommands:

  preserve     hash every file of the EXP-019 trees and verify seals and prior manifests (before and after the release work)
  scan         publication safety scan of the release candidates
  snapshot     build a snapshot of the release tree and run public tests, CLI help, imports, seal check
  inventory    write release-file-inventory.csv, release-excluded-files.csv and release-manifest.json
  index-check  compare the staged index with the working tree and run the seal check on an index checkout
  links        relative link check of selected documents against the release set
"""
import argparse
import csv
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "results/exp019/phase9a"
SCRATCH = REPO / "results/tmp/exp019-phase9a"
ROOTS = ("experiments/exp019", "results/exp019")
DOC_UPDATES = ("README.md", "docs/experiment-plan.md", ".gitattributes", ".gitignore")
PE_REFERENCE = "references/exp019_yeji_pe_reference.md"
PINS = dict(
    evaluation_protocol="5e7bef306a06b230caf33d5eaaa397f4b86913888a746169541c2ca78daff79c",
    source_manifest="68fea02cb7eeeea1610fb551fc9122018871475fa93b0b173620a1ec917161c0",
    phase5_protocol="a1831a4941421558ed438a7c3529f88c57ac9c64df0e4785db4a845da00da83d",
    pe_reference="9de1cd9b73cca98ac340455a903abd3ba1cf44ff45bead65d189b92dca91af84",
    phase7a_protocol="e861ac0d6590cf6f4152fcddebc142ec5c74e2442ebeb958b75383d345d4f97f",
    phase8a_protocol="abc2a49c040bf1c1785eae43cbb6fd4480333054d32b0a6fbe446769f322e2ea")
# Files that stay local. The reason is published; the file is not.
WITHHELD = {
    "results/exp019/phase2b/error-cases.csv": ("derived per-cell data, 95.7 MB, 744,950 rows", "size and per-cell detail; no code or test reads it"),
    "results/exp019/phase5/environment.json": ("machine description (CPU, RAM, package versions)", "kept out until the owner confirms; versions are published in the reproducibility guide"),
    "results/exp019/phase6b/environment.json": ("machine description (CPU, RAM, package versions)", "kept out until the owner confirms; versions are published in the reproducibility guide"),
    "results/exp019/phase7/contributions.md": ("team contribution statement from Phase 7 (same kind of content as the Phase 8-B file)", "needs review by both researchers; its own text says the final wording requires their review"),
    "results/exp019/phase8b/contributions.md": ("team contribution statement based on a private report", "needs review by both researchers (Phase 8-B criterion 13 is PARTIAL)"),
    "results/exp019/phase8b/joint-research-document-draft.md": ("joint research document draft", "needs review by both researchers"),
    "results/exp019/phase8b/experiment-record-draft.md": ("draft of the shared experiment record", "belongs to the shared record; needs review before any publication"),
}
# Detector sources contain the pattern text itself. Real values are never stored in them.
DETECTOR_SOURCES = {"experiments/exp019/phase8b_audit.py", "experiments/exp019/phase9a_release.py"}
# A shared virtual-environment location without an account name; EXP-010 already documents it in the public README.
ACCEPTED_DRIVE_PATH = re.compile(r"C:[\\/]+dev[\\/]+venvs\b", re.I)
TEXT = {".py", ".md", ".csv", ".json", ".svg", ".txt", ".cpp", ".sha256", ".gitattributes", ".gitignore"}
PATTERNS = {
    "drive_path": re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]+[^\s\"'<>|*?]*"),
    "home_directory": re.compile(r"[\\/]Users[\\/]|USERPROFILE|/home/", re.I),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "credential": re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY|password\s*[=:]|secret\s*[=:]|api[_-]?key\s*[=:])", re.I),
    "local_data_folder": re.compile(r"Downloads[\\/]", re.I),
    "ip_address": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
}
THREADS = {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "PYTHONIOENCODING": "utf-8"}


def digest(path):
    h = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git(*args, check=False):
    done = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise RuntimeError(done.stderr.strip())
    return done.stdout


def relpath(p):
    return str(Path(p).relative_to(REPO)).replace("\\", "/")


def tree_files():
    out = []
    for root in ROOTS:
        for p in sorted((REPO / root).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out.append(relpath(p))
    return out


def included_files():
    """Files of the EXP-019 trees that are part of the release, plus the four updated repository documents."""
    return [f for f in tree_files() if f not in WITHHELD] + [d for d in DOC_UPDATES if (REPO / d).exists()]


def head_tracked():
    return [f for f in git("ls-files").split("\n") if f]


def kind_of(rel):
    parts = rel.split("/")
    name = parts[-1]
    if rel in DOC_UPDATES:
        return "repository document (updated)"
    if parts[0] == "experiments":
        if name.startswith("test_"):
            return "test"
        if name.endswith("_protocol.json") or name.endswith("protocol.json"):
            return "protocol"
        if name.endswith(".md"):
            return "contract or note"
        return "source"
    if rel.endswith(".svg"):
        return "figure"
    if rel.endswith(".md"):
        return "report"
    if name.endswith(".sha256"):
        return "digest"
    return "summary result"


def scan_text(rel, text, markers):
    flags = {}
    for name, rx in PATTERNS.items():
        hits = rx.findall(text)
        if name == "drive_path":
            hits = [h for h in hits if not ACCEPTED_DRIVE_PATH.match(h)]
        if hits:
            flags[name] = len(hits)
    low = text.lower()
    for name, value in markers.items():
        if value.lower() in low:
            flags[name] = flags.get(name, 0) + 1
    return flags


def local_markers(data_root):
    markers = {"user_profile_path": os.environ.get("USERPROFILE", ""), "computer_name": os.environ.get("COMPUTERNAME", "")}
    if data_root:
        root = Path(data_root).resolve()
        home = Path(os.environ.get("USERPROFILE", "~")).resolve()
        try:
            parts = root.relative_to(home).parts
        except ValueError:
            parts = root.parts[1:]
        for i, part in enumerate(parts[:2]):
            markers[f"data_root_component_{i}"] = part
    return {k: v for k, v in markers.items() if v and len(v) >= 4}


def grams(text, n=40):
    flat = re.sub(r"\s+", "", text).lower()
    return {flat[i:i + n] for i in range(0, max(len(flat) - n + 1, 0))}


def private_reference_grams():
    path = REPO / PE_REFERENCE
    if not path.exists():
        return None
    return grams(path.read_text(encoding="utf-8", errors="replace"))


# ------------------------------------------------------------------ preserve

def preserve(args):
    from .phase5 import read
    from .phase8a_report import integrity
    SCRATCH.mkdir(parents=True, exist_ok=True)
    hashes = {rel: digest(REPO / rel) for rel in tree_files()}
    state = dict(
        files=len(hashes), hashes=hashes,
        head=git("rev-parse", "HEAD").strip(), branch=git("branch", "--show-current").strip(),
        status=git("status", "--short").split("\n")[:-1], staged=git("diff", "--cached", "--name-only").strip(),
        tracked_diff=git("diff", "--name-only").strip(), remote=git("remote", "get-url", "origin").strip(),
        merge_in_progress=(REPO / ".git/MERGE_HEAD").exists(), rebase_in_progress=(REPO / ".git/rebase-merge").exists() or (REPO / ".git/rebase-apply").exists())
    seal = integrity(REPO / "results/tmp/exp019-phase8a/main")
    ok = dict(
        evaluation_protocol=seal["evaluation_protocol"] == PINS["evaluation_protocol"],
        source_manifest=seal["source_manifest"] == PINS["source_manifest"],
        phase5_protocol=seal["phase5_protocol"] == PINS["phase5_protocol"],
        pe_reference=seal["pe_reference"] == PINS["pe_reference"],
        phase7a_protocol=seal["phase7a_protocol_full_sha256"] == PINS["phase7a_protocol"],
        phase8a_protocol=seal["phase8a_protocol_sha256"] == PINS["phase8a_protocol"])
    manifests = {}
    for phase in ("phase7", "phase7a", "phase8a", "phase8b"):
        manifest = read(REPO / "results/exp019" / phase / "manifest.json")
        outputs = manifest["outputs"]
        changed = [n for n, h in outputs.items() if digest(REPO / "results/exp019" / phase / n) != h]
        manifests[phase] = dict(outputs=len(outputs), changed=changed, manifest_sha256=digest(REPO / "results/exp019" / phase / "manifest.json"))
    manifests["phase8b"]["protocol_note"] = "Phase 8-B has no protocol of its own"
    p8b = read(REPO / "results/exp019/phase8b/manifest.json")
    state.update(seal=seal, pins_equal=ok, manifests=manifests,
                 phase8b_regression=p8b["regression"], phase8b_acceptance=p8b["acceptance"],
                 sealed_sources=seal["sealed_sources"], artifacts=seal["artifacts"])
    target = SCRATCH / f"preserve-{args.tag}.json"
    target.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    print(args.tag, "files", len(hashes), "pins", all(ok.values()), "changed", {k: v["changed"] for k, v in manifests.items()},
          "seal", seal["sealed_sources"], seal["artifacts"], "head", state["head"][:12], state["branch"])
    if args.tag != "before":
        before = json.loads((SCRATCH / "preserve-before.json").read_text(encoding="utf-8"))["hashes"]
        changed = [f for f, h in before.items() if hashes.get(f) != h]
        added = sorted(set(hashes) - set(before))
        print("existing files changed since 'before':", changed, "| added:", len(added))
        (SCRATCH / f"preserve-{args.tag}-diff.json").write_text(json.dumps(dict(changed=changed, added=added), indent=1), encoding="utf-8")


# ------------------------------------------------------------------ scan

def added_lines(rel):
    """Added lines of an updated repository document (existing lines were published earlier and are not rescanned)."""
    diff = git("diff", "HEAD", "-U0", "--", rel)
    return "\n".join(l[1:] for l in diff.split("\n") if l.startswith("+") and not l.startswith("+++"))


def scan(args):
    markers = local_markers(args.data_root)
    reference = private_reference_grams()
    rows, blocking = [], []
    for rel in included_files() + list(WITHHELD):
        path = REPO / rel
        if not path.exists():
            continue
        flags, copied = {}, 0
        suffix = path.suffix.lower() or path.name
        if suffix in TEXT or path.name in {".gitattributes", ".gitignore"}:
            text = added_lines(rel) if rel in DOC_UPDATES else path.read_text(encoding="utf-8", errors="replace")
            flags = scan_text(rel, text, markers)
            if reference is not None:
                copied = len(grams(text) & reference)
        accepted = rel in DETECTOR_SOURCES
        has_accepted_path = False
        if rel not in WITHHELD and rel.endswith((".md", ".json", ".csv", ".py")):
            has_accepted_path = bool(ACCEPTED_DRIVE_PATH.search(path.read_text(encoding="utf-8", errors="replace")))
        verdict = "withheld" if rel in WITHHELD else ("clean" if not flags and not copied else ("detector source" if accepted and not copied else "blocking"))
        if verdict == "blocking":
            blocking.append(rel)
        rows.append(dict(path=rel, bytes=path.stat().st_size, flags=json.dumps(flags, ensure_ascii=False), private_reference_grams=copied,
                         accepted_venv_path=has_accepted_path, verdict=verdict))
    sizes = [r["bytes"] for r in rows if r["verdict"] != "withheld"]
    summary = dict(files_scanned=len(rows), withheld=sum(r["verdict"] == "withheld" for r in rows), blocking=blocking,
                   detector_sources=[r["path"] for r in rows if r["verdict"] == "detector source"],
                   accepted_venv_path_files=sorted(r["path"] for r in rows if r["accepted_venv_path"] and r["verdict"] != "withheld"),
                   private_reference_present=reference is not None, markers_checked=sorted(markers),
                   total_bytes_included=sum(sizes), max_bytes_included=max(sizes), largest_included=max((r for r in rows if r["verdict"] != "withheld"), key=lambda r: r["bytes"])["path"])
    SCRATCH.mkdir(parents=True, exist_ok=True)
    (SCRATCH / "scan.json").write_text(json.dumps(dict(summary=summary, rows=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 1 if blocking else 0


# ------------------------------------------------------------------ snapshot tests

def build_snapshot(target, release):
    if target.exists():
        raise SystemExit(f"Refusing to overwrite {relpath(target)}")
    for rel in release:
        src = REPO / rel
        if src.exists():
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def run_py(cwd, *argv, timeout=900):
    env = os.environ | THREADS
    return subprocess.run([sys.executable, "-B", *argv], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)


def sanitize(text, root):
    text = text.replace(str(root), "<snapshot>").replace(str(root).replace("\\", "/"), "<snapshot>").replace(str(REPO), "<repo>")
    text = re.sub(r"[A-Za-z]:[\\/][^\s'\"]*", "<path>", text)
    return text


def test_modules(root):
    mods = []
    for d in sorted((root / "experiments").iterdir()):
        if d.is_dir():
            mods += [f"experiments.{d.name}.{t.stem}" for t in sorted(d.glob("test*.py"))]
    return mods


def run_tests(root, mods):
    results = {}
    for mod in mods:
        done = run_py(root, "-m", "unittest", "-q", mod)
        ran = re.search(r"Ran (\d+) tests?", done.stderr)
        lines = [l for l in done.stderr.strip().splitlines() if l.strip()]
        error = ""
        if done.returncode:
            exc = [l for l in lines if re.match(r"\w*(Error|Exception)\b|\w+\.\w*Error", l)]
            error = sanitize(exc[-1] if exc else (lines[-1] if lines else ""), root)[:240]
        results[mod] = dict(tests=int(ran.group(1)) if ran else None, ok=done.returncode == 0, error=error)
    return results


def classify(a, b):
    out = {}
    for mod in a:
        if a[mod]["ok"]:
            out[mod] = "public: runs from the release files alone"
        elif b[mod]["ok"]:
            out[mod] = "public after creating the git-ignored scratch folder results/tmp"
        elif re.search(r"data[-_ ]root|ENACT_supporting|\.h5|filtered_feature", a[mod]["error"], re.I):
            out[mod] = "needs the original ENACT data"
        else:
            out[mod] = "needs a local historical file that is not released"
    return out


def snapshot(args):
    SCRATCH.mkdir(parents=True, exist_ok=True)
    release = sorted(set(head_tracked()) | set(included_files()))
    release = [r for r in release if r not in WITHHELD and not r.startswith(("results/tmp/", "references/"))]
    stamp = args.name
    root_a, root_b = SCRATCH / f"{stamp}-A", SCRATCH / f"{stamp}-B"
    build_snapshot(root_a, release)
    build_snapshot(root_b, release)
    (root_b / "results/tmp").mkdir(parents=True, exist_ok=True)
    mods = test_modules(root_a)
    res_a, res_b = run_tests(root_a, mods), run_tests(root_b, mods)
    classes = classify(res_a, res_b)
    seal_cmd = ("from pathlib import Path; from experiments.exp019.evaluation_protocol import verify_seal; "
                "p=verify_seal(Path('results/exp019/phase6a')); print('seal ok', len(p['artifact_sha256']))")
    seal = run_py(root_a, "-c", seal_cmd)
    exp019 = sorted(p.stem for p in (root_a / "experiments/exp019").glob("*.py") if p.stem not in {"__init__"} and not p.stem.startswith("test_"))
    imports = {}
    code = ("import importlib, json, sys\nout={}\nfor m in sys.argv[1:]:\n  try:\n    importlib.import_module('experiments.exp019.'+m); out[m]='ok'\n"
            "  except BaseException as e:\n    out[m]=type(e).__name__+': '+str(e)[:160]\nprint(json.dumps(out))")
    done = run_py(root_a, "-c", code, *exp019)
    try:
        imports = json.loads(done.stdout.strip().splitlines()[-1])
    except Exception:
        imports = {"error": sanitize(done.stderr[-300:], root_a)}
    cli = {}
    for m in args.cli_modules:
        h = run_py(root_a, "-m", f"experiments.exp019.{m}", "--help")
        cli[m] = dict(returncode=h.returncode, usage=" ".join(h.stdout.split("\n\n")[0].split())[:200])
    extra = {}
    for label, argv in {"phase8b_report (final tables and figures)": ["-m", "experiments.exp019.phase8b_report"]}.items():
        d = run_py(root_a, *argv)
        last = [l for l in d.stderr.strip().splitlines() if l.strip()]
        extra[label] = dict(returncode=d.returncode, last_line=sanitize(last[-1], root_a)[:200] if last and d.returncode else "")
    n_ok_a = sum(r["ok"] for r in res_a.values())
    out = dict(python=platform.python_version(), system=platform.system(), threads=THREADS, snapshot_files=len(release),
               condition_A="release files only (no results/tmp folder)", condition_B="release files plus an empty results/tmp folder",
               modules=len(mods), modules_ok_A=n_ok_a, tests_ok_A=sum(r["tests"] or 0 for r in res_a.values() if r["ok"]),
               modules_ok_B=sum(r["ok"] for r in res_b.values()), tests_ok_B=sum(r["tests"] or 0 for r in res_b.values() if r["ok"]),
               seal_check=dict(returncode=seal.returncode, output=seal.stdout.strip(), error=sanitize(seal.stderr[-300:], root_a) if seal.returncode else ""),
               imports_ok=sum(v == "ok" for v in imports.values()), imports_total=len(imports), import_failures={k: v for k, v in imports.items() if v != "ok"},
               cli=cli, extra_commands=extra, classes={m: classes[m] for m in mods}, results_A=res_a, results_B=res_b,
               not_run=["full regression with the original data", "any command that needs --data-root", "Phase 8-A/8-B report regeneration that reads results/tmp raw checkpoints",
                        "private PE reference checks"],
               note="Same local interpreter as the research runs, so this is not a clean-environment check.")
    target = Path(args.output) if args.output else OUT / "public-test-results.json"
    target.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print("modules", len(mods), "ok A", n_ok_a, "tests A", out["tests_ok_A"], "ok B", out["modules_ok_B"], "tests B", out["tests_ok_B"], "| seal", seal.stdout.strip() or seal.stderr[-120:],
          "| imports", out["imports_ok"], "/", out["imports_total"], "| cli rc", {m: v["returncode"] for m, v in cli.items() if v["returncode"]})
    from collections import Counter
    print(Counter(classes.values()))
    for m, c in classes.items():
        if not c.startswith("public: "):
            print(" ", m, "|", c, "|", res_a[m]["error"][:130])


# ------------------------------------------------------------------ links

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def links(args):
    release = set(head_tracked()) | set(included_files())
    release = {r for r in release if r not in WITHHELD}
    docs = [d for d in (args.docs or []) if (REPO / d).exists()]
    report = {}
    for rel in docs:
        text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        broken = []
        for target in LINK.findall(text):
            if re.match(r"[a-z]+://|mailto:|#", target):
                continue
            path = target.split("#")[0]
            if not path:
                continue
            resolved = os.path.normpath(os.path.join(os.path.dirname(rel), path)).replace("\\", "/")
            if resolved not in release:
                broken.append(target)
        report[rel] = broken
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return 1 if any(report.values()) else 0


# ------------------------------------------------------------------ inventory

def references_to_withheld(text):
    return sorted({Path(w).name for w in WITHHELD if Path(w).name in text})


def inventory(args):
    OUT.mkdir(parents=True, exist_ok=True)
    scan_rows = {r["path"]: r for r in json.loads((SCRATCH / "scan.json").read_text(encoding="utf-8"))["rows"]}
    self_files = {"results/exp019/phase9a/release-manifest.json", "results/exp019/phase9a/release-file-inventory.csv"}
    excluded = []
    for rel, (what, why) in sorted(WITHHELD.items()):
        p = REPO / rel
        excluded.append(dict(path=rel, present_locally=p.exists(), bytes=p.stat().st_size if p.exists() else "", sha256=digest(p) if p.exists() else "",
                             description=what, reason=why, handling="not staged; stays in the working tree", review_needed="yes"))
    fixed = [
        ("results/tmp/", "raw per-condition checkpoints, Host JSON, scratch, snapshots", "large local data; git-ignored", "local only; not touched", "no"),
        (PE_REFERENCE, "private report-based PE reference (SHA-256 in the manifest of Phase 6-A)", "private reference of a team member; never copied or published", "git-ignored by .git/info/exclude; not touched", "no"),
        ("<local ENACT supporting files>", "H5, geometry, lookup, reference CSV", "raw input data; redistribution rights are not established by public availability", "outside the repository; passed by --data-root", "no"),
        (".venv/, C:/dev/venvs/", "virtual environments", "local environment", "git-ignored or outside the repository", "no"),
        ("**/__pycache__/", "Python byte-code", "build artifact", "git-ignored", "no"),
        (".idea/", "IDE settings", "machine-specific", "git-ignored", "no"),
        ("<external paper PDFs>", "licensed reference PDFs", "redistribution not allowed", "none present; *.pdf is git-ignored", "no")]
    for path, what, why, handling, review in fixed:
        excluded.append(dict(path=path, present_locally="", bytes="", sha256="", description=what, reason=why, handling=handling, review_needed=review))
    with (OUT / "release-excluded-files.csv").open("w", newline="", encoding="utf-8") as stream:
        w = csv.DictWriter(stream, fieldnames=list(excluded[0]))
        w.writeheader()
        w.writerows(excluded)
    release = [f for f in included_files() if f not in self_files]
    rows = []
    for rel in sorted(release):
        p = REPO / rel
        text = p.read_text(encoding="utf-8", errors="replace") if (p.suffix.lower() in TEXT or p.name.startswith(".git")) else ""
        refs = references_to_withheld(text)
        s = scan_rows.get(rel, {})
        scope = "new" if rel not in head_tracked() else "update"
        rows.append(dict(path=rel, kind=kind_of(rel), bytes=p.stat().st_size, sha256=digest(p), change=scope,
                         safety=s.get("verdict", "doc update (checked by the staged diff review)"),
                         links_or_mentions_withheld_file=";".join(refs),
                         reproducibility_dependency=("none" if rel.startswith(("experiments/", "docs/")) or rel in DOC_UPDATES else "published result; its raw inputs are local")))
    fields = list(rows[0])
    with (OUT / "release-file-inventory.csv").open("w", newline="", encoding="utf-8") as stream:
        w = csv.DictWriter(stream, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    sizes = [r["bytes"] for r in rows]
    historical = {ph: f"results/exp019/{ph}/manifest.json" for ph in ("phase2a", "phase2b", "phase3", "phase4", "phase5", "phase6b", "phase7", "phase7a", "phase8a", "phase8b")}
    manifest = dict(
        phase="EXP-019 Phase 9-A", kind="release manifest of the files committed to the experiment branch; separate from the historical research manifests",
        self_reference_rule="this file and release-file-inventory.csv are not listed in themselves; every other release file is hashed",
        generator="experiments/exp019/phase9a_release.py inventory", python=platform.python_version(),
        totals=dict(files=len(rows), bytes=sum(sizes), max_file_bytes=max(sizes), max_file=rows[sizes.index(max(sizes))]["path"],
                    new_files=sum(r["change"] == "new" for r in rows), updated_files=sum(r["change"] == "update" for r in rows)),
        withheld=[dict(path=e["path"], bytes=e["bytes"], sha256=e["sha256"]) for e in excluded if e["review_needed"] == "yes"],
        historical_manifests=dict(note="These Phase manifests describe the full local research evidence, including files that are not released. "
                                       "Their hashes still match the local files. They cannot be fully re-verified from the released files alone.",
                                  paths=historical),
        pins=PINS,
        files=[dict(path=r["path"], sha256=r["sha256"], bytes=r["bytes"], kind=r["kind"], scope="public", change=r["change"],
                    dependency=r["reproducibility_dependency"]) for r in rows])
    (OUT / "release-manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print("release files", len(rows), "bytes", sum(sizes), "max", max(sizes), manifest["totals"]["max_file"], "withheld", len(WITHHELD))


# ------------------------------------------------------------------ index check

def index_check(args):
    staged = [l.split("\t") for l in git("diff", "--cached", "--name-status").split("\n") if l]
    paths = [p[-1] for p in staged]
    target = SCRATCH / args.name
    if target.exists():
        raise SystemExit(f"Refusing to overwrite {relpath(target)}")
    target.mkdir(parents=True)
    git("checkout-index", "-a", "--prefix=" + str(target).replace("\\", "/") + "/", check=True)
    mismatched, missing = [], []
    for rel in paths:
        work, copy = REPO / rel, target / rel
        if not copy.exists():
            missing.append(rel)
        elif rel.startswith(ROOTS) and digest(work) != digest(copy):
            mismatched.append(rel)
    blob_mismatch = []
    for rel in paths:
        if rel.startswith(ROOTS):
            blob = subprocess.run(["git", "cat-file", "blob", ":" + rel], cwd=REPO, capture_output=True).stdout
            if sha256(blob).hexdigest() != digest(REPO / rel):
                blob_mismatch.append(rel)
    seal = run_py(target, "-c", "from pathlib import Path; from experiments.exp019.evaluation_protocol import verify_seal; p=verify_seal(Path('results/exp019/phase6a')); print('seal ok', len(p['artifact_sha256']))")
    out = dict(staged=len(paths), index_checkout_missing=missing, working_vs_checkout_mismatch=mismatched, blob_vs_working_mismatch=blob_mismatch,
               seal_check=dict(returncode=seal.returncode, output=seal.stdout.strip(), error=sanitize(seal.stderr[-300:], target) if seal.returncode else ""))
    if args.tests:
        mods = test_modules(target)
        res = run_tests(target, mods)
        out.update(modules=len(mods), modules_ok=sum(r["ok"] for r in res.values()), tests_ok=sum(r["tests"] or 0 for r in res.values() if r["ok"]),
                   failing={m: r["error"] for m, r in res.items() if not r["ok"]})
    (SCRATCH / f"{args.name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print({k: (v if not isinstance(v, dict) or k in ("seal_check",) else len(v)) for k, v in out.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preserve")
    p.add_argument("--tag", required=True)
    p = sub.add_parser("scan")
    p.add_argument("--data-root", type=Path)
    p = sub.add_parser("snapshot")
    p.add_argument("--name", required=True)
    p.add_argument("--output", type=Path)
    p.add_argument("--cli-modules", nargs="*", default=["input_audit", "phase1b", "phase2a", "phase2b", "phase3", "phase4", "phase5", "phase6a",
                                                         "heldout_evaluation", "summarize_heldout", "plot_heldout", "phase7", "phase7a", "phase7a_cache_audit",
                                                         "phase7a_report", "phase8a", "phase8a_report", "phase8b_audit", "phase8b_report", "phase9a_release"])
    sub.add_parser("inventory")
    p = sub.add_parser("index-check")
    p.add_argument("--name", required=True)
    p.add_argument("--tests", action="store_true")
    p = sub.add_parser("links")
    p.add_argument("docs", nargs="*")
    args = parser.parse_args()
    rc = dict(preserve=preserve, scan=scan, snapshot=snapshot, inventory=inventory, links=links)
    func = {**rc, "index-check": index_check}[args.cmd]
    sys.exit(func(args) or 0)


if __name__ == "__main__":
    main()
