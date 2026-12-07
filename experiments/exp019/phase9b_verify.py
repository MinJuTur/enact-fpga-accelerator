"""Release manifest v2: hashes of the bytes stored in Git, and a verifier that works on a Git revision or on a checkout.

  generate  write results/exp019/phase9b/release-manifest-v2.json from the Git index (needs git; run after staging, before the commit)
  verify    check a Git revision (--git-rev) or a checkout folder (--worktree) against the manifest

Reference bytes are the Git blobs. Files under experiments/exp019 and results/exp019 have the text attribute unset
(.gitattributes: -text), so every checkout writes exactly the blob bytes. Four repository documents are stored with LF line
endings; a checkout may write LF or CRLF depending on the platform and eol settings, so both variants are accepted for them.
The manifest does not list itself. It is not a replacement for the historical research manifests.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("experiments/exp019/", "results/exp019/")
DOCS = (".gitattributes", ".gitignore", "README.md", "docs/experiment-plan.md")
MANIFEST = "results/exp019/phase9b/release-manifest-v2.json"
V1 = "results/exp019/phase9a/release-manifest.json"


def git(*args, raw=False):
    done = subprocess.run(["git", *args], cwd=REPO, capture_output=True)
    if done.returncode:
        raise SystemExit("git " + " ".join(args) + ": " + done.stderr.decode("utf-8", errors="replace").strip())
    return done.stdout if raw else done.stdout.decode("utf-8", errors="replace").strip()


def in_scope(path):
    return path != MANIFEST and (path.startswith(ROOTS) or path in DOCS)


def digest(data):
    return sha256(data).hexdigest()


def generate(args):
    entries = []
    for line in git("ls-files", "-s").split("\n"):
        meta, _, path = line.partition("\t")
        if not line or not in_scope(path):
            continue
        blob_sha1 = meta.split()[1]
        data = git("cat-file", "blob", blob_sha1, raw=True)
        attr = git("check-attr", "text", "--", path).rsplit(":", 1)[-1].strip()
        if attr == "unset":
            policy, accepted = "exact", [digest(data)]
        else:
            lf = data.replace(b"\r\n", b"\n")
            policy, accepted = "text-normalized", sorted({digest(lf), digest(lf.replace(b"\n", b"\r\n"))})
        entries.append(dict(path=path, blob_sha256=digest(data), blob_bytes=len(data), git_blob_sha1=blob_sha1,
                            line_ending_policy=policy, accepted_worktree_sha256=accepted))
    entries.sort(key=lambda e: e["path"])
    v1 = json.loads(git("cat-file", "blob", "HEAD:" + V1, raw=True).decode("utf-8"))
    manifest = dict(
        phase="EXP-019 Phase 9-B", schema=2,
        describes="the files of the commit that contains this manifest, except this manifest itself",
        reference_bytes="Git blob content (sha256 of the blob, not of a platform-specific checkout)",
        self_reference_rule="release-manifest-v2.json is not listed in itself",
        relation_to_v1=dict(v1_path=V1, v1_sha256=digest(git("cat-file", "blob", "HEAD:" + V1, raw=True)),
                            note="v1 hashes the Windows working-tree bytes at commit 1f038f8e6b8666527251d0c5eeabdd10596c1fe8. "
                                 "Files changed after that commit have new hashes here. v1 is kept unchanged."),
        line_ending_note="exact: .gitattributes marks the file -text, so any checkout writes the blob bytes. "
                         "text-normalized: the blob has LF; a checkout may write LF or CRLF, both are accepted.",
        platforms_exercised="Windows only (git, autocrlf=true). A Linux or macOS checkout was not run; LF checkouts of the text-normalized files "
                            "were only simulated by converting the line endings on Windows.",
        totals=dict(files=len(entries), bytes=sum(e["blob_bytes"] for e in entries),
                    exact=sum(e["line_ending_policy"] == "exact" for e in entries),
                    text_normalized=sum(e["line_ending_policy"] == "text-normalized" for e in entries)),
        withheld=v1["withheld"], historical_manifests=v1["historical_manifests"], pins=v1["pins"], files=entries)
    target = REPO / (args.output or MANIFEST)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print("files", len(entries), "bytes", manifest["totals"]["bytes"], "->", target.relative_to(REPO).as_posix())


def verify(args):
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    files = manifest["files"]
    bad, missing = [], []
    if args.worktree:
        root = Path(args.worktree)
        for e in files:
            p = root / e["path"]
            if not p.is_file():
                missing.append(e["path"])
            elif digest(p.read_bytes()) not in e["accepted_worktree_sha256"]:
                bad.append(e["path"])
        listed = {e["path"] for e in files}
        extra = sorted(str(q.relative_to(root)).replace("\\", "/") for r in ROOTS for q in (root / r).rglob("*")
                       if q.is_file() and "__pycache__" not in q.parts and str(q.relative_to(root)).replace("\\", "/") not in listed
                       and str(q.relative_to(root)).replace("\\", "/") != MANIFEST)
        source = f"worktree {root}"
    else:
        rev = args.git_rev
        for e in files:
            done = subprocess.run(["git", "cat-file", "blob", f"{rev}:{e['path']}"], cwd=REPO, capture_output=True)
            if done.returncode:
                missing.append(e["path"])
            elif digest(done.stdout) != e["blob_sha256"] or len(done.stdout) != e["blob_bytes"]:
                bad.append(e["path"])
        tracked = {l for l in git("ls-tree", "-r", "--name-only", rev).split("\n") if l}
        listed = {e["path"] for e in files}
        extra = sorted(p for p in tracked if in_scope(p) and p not in listed)
        source = f"git revision {rev}"
    print(json.dumps(dict(source=source, listed=len(files), hash_or_size_mismatch=bad, missing=missing,
                          in_scope_files_not_listed=extra if args.git_rev and not args.worktree else len(extra)), indent=1, ensure_ascii=False))
    return 1 if bad or missing or (args.strict and extra) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("generate")
    p.add_argument("--output")
    p = sub.add_parser("verify")
    p.add_argument("--manifest", default=str(REPO / MANIFEST))
    group = p.add_mutually_exclusive_group()
    group.add_argument("--git-rev", default="HEAD")
    group.add_argument("--worktree")
    p.add_argument("--strict", action="store_true", help="also fail when in-scope files are not listed")
    args = parser.parse_args()
    if args.cmd == "verify" and args.worktree:
        args.git_rev = None
    sys.exit({"generate": generate, "verify": verify}[args.cmd](args) or 0)


if __name__ == "__main__":
    main()
