"""Restore byte-exact EXP-013 evidence and verify candidate Git blob bytes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

BASE = "21545031ba896d3aba25edb445950bf12387db37"
ROOT = Path("results/exp013/reproducibility")
MANIFEST = ROOT/"evidence-manifest.json"
ARCHIVE = ROOT/"evidence.zip"
BLOB_LIST = ROOT/"GIT-BLOB-SHA256SUMS.txt"
AUDIT = Path("results/exp013/final/final-audit.json")
PERSONAL_PATH = re.compile(r"(?i)[a-z]:[/\\]+Users[/\\]+|/home/|/Users/")
RAW_ARRAY = re.compile(r'"(?:csr|counts|weights|indices|indptr)"\s*:\s*\[')
MIXED_CHECKOUT = ("src/extract_counts.py","experiments/exp010/assignment.py",
                  "experiments/exp010/validation.py","experiments/exp011/inputs.py")


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def referenced_files(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from referenced_files(key)
            yield from referenced_files(child)
    elif isinstance(value, list):
        for child in value:
            yield from referenced_files(child)
    elif isinstance(value, str) and value.startswith("results/tmp/") and len(value) < 300:
        yield value


def evidence_paths():
    audit = read(AUDIT)
    sources = {name: "phase_1_to_6_archived_json" for name in audit["archived_json_sha256"]}
    publications = [AUDIT, Path("experiments/exp013/development-audit.json")]
    publications += [Path(f"results/exp013/{phase}/evidence.json") for phase in ("phase3","phase4","phase6")]
    for path in publications:
        for name in referenced_files(read(path)):
            if Path(name).is_file():
                sources.setdefault(name, "audit_dependency")
    logs = (
        "exp013-phase3-patch32/progress.log",
        "exp013-phase3-patch32/regression-tests.log",
        "exp013-phase4/patch_5_5/progress.log",
        "exp013-phase4/regression.log",
        *(f"exp013-phase4-run/{p}/progress.log" for p in ("patch_5_5","patch_3_5","patch_1_2")),
        "exp013-phase7/replays/manifest.json",
        "exp013-phase7/replays-resumed/summary.json",
        "exp013-phase7/replays-resumed/host-profile.json",
        "exp013-phase7/replay-resumed.log",
    )
    for name in logs:
        sources.setdefault(f"results/tmp/{name}", "failure_resume_or_replay_profile")
    return sources


def verify_member(name):
    path = PurePosixPath(name)
    if path.is_absolute() or path.parts[:2] != ("results","tmp") or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"Unsafe archive member: {name}")


def frozen_source_hashes():
    return read(Path("experiments/exp013/development-audit.json"))["sources_sha256"]


def checkout_recipes():
    frozen = frozen_source_hashes()
    recipes = {}
    for name in MIXED_CHECKOUT:
        raw=Path(name).read_bytes()
        if digest(raw)!=frozen[name]["working_tree"]:
            raise ValueError(f"Pack needs historical checkout bytes: {name}")
        lines=[i for i,line in enumerate(raw.split(b"\n"),1) if line.endswith(b"\r")]
        recipes[name] = frozen[name] | {"crlf_lines_1_based":lines}
    return recipes


def verified_checkout_updates(recipes):
    if set(recipes)!=set(MIXED_CHECKOUT):
        raise ValueError("Unexpected mixed-checkout recipe paths")
    frozen=frozen_source_hashes()
    updates={}
    for name, recipe in recipes.items():
        path=Path(name)
        raw=path.read_bytes()
        canonical=raw.replace(b"\r\n",b"\n")
        if any(recipe[k]!=frozen[name][k] for k in ("working_tree","lf_normalized")) or digest(canonical)!=recipe["lf_normalized"]:
            raise ValueError(f"Checkout changed beyond recorded line endings: {name}")
        lines=canonical.split(b"\n")
        positions=recipe["crlf_lines_1_based"]
        if len(set(positions))!=len(positions) or any(not 1<=line<len(lines) for line in positions):
            raise ValueError(f"Invalid CRLF line recipe: {name}")
        for line in positions:
            lines[line-1]+=b"\r"
        historical=b"\n".join(lines)
        if digest(historical)!=recipe["working_tree"]:
            raise ValueError(f"Restored checkout SHA-256 differs: {name}")
        if raw!=historical:
            updates[path]=historical
    return updates


def pack():
    audit = read(AUDIT)
    previous = audit["archived_json_sha256"]
    sources = evidence_paths()
    files = {}
    for name, role in sorted(sources.items()):
        verify_member(name)
        path = Path(name)
        raw = path.read_bytes()
        checksum = digest(raw)
        if name in previous and checksum != previous[name]:
            raise ValueError(f"Archived bytes changed: {name}")
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")
        if PERSONAL_PATH.search(text) or RAW_ARRAY.search(text):
            raise ValueError(f"Personal path or raw CSR/count array in {name}")
        if path.suffix not in (".json",".log",".txt"):
            raise ValueError(f"Unexpected evidence type: {name}")
        files[name] = dict(member=name,sha256=checksum,bytes=len(raw),purpose=role)
    ROOT.mkdir(parents=True,exist_ok=True)
    with ZipFile(ARCHIVE,"x",compression=ZIP_DEFLATED,compresslevel=9) as archive:
        for name in files:
            item=ZipInfo(name,date_time=(1980,1,1,0,0,0))
            item.compress_type=ZIP_DEFLATED
            archive.writestr(item,Path(name).read_bytes(),compresslevel=9)
    with MANIFEST.open("x",encoding="utf-8",newline="\n") as stream:
        json.dump(dict(version=1,archive=ARCHIVE.as_posix(),archive_sha256=digest(ARCHIVE.read_bytes()),
                       archived_phase_1_to_6_count=len(previous),files=files,
                       mixed_checkout_recipes=checkout_recipes()),stream,indent=2)
        stream.write("\n")
    print(f"Packed {len(files)} evidence files; all {len(previous)} archived JSON hashes retained")


def evidence(restore):
    manifest = read(MANIFEST)
    files = manifest["files"]
    prior = read(AUDIT)["archived_json_sha256"]
    if len(prior) != manifest["archived_phase_1_to_6_count"] or any(
        files.get(p,{}).get("sha256") != h for p,h in prior.items()
    ):
        raise ValueError("Incomplete historical audit coverage")
    if manifest["archive"] != ARCHIVE.as_posix() or digest(ARCHIVE.read_bytes()) != manifest["archive_sha256"]:
        raise ValueError("Evidence archive SHA-256 mismatch")
    updates=verified_checkout_updates(manifest["mixed_checkout_recipes"])
    missing = []
    with ZipFile(ARCHIVE) as archive:
        if sorted(archive.namelist()) != sorted(files):
            raise ValueError("Evidence archive member set differs from manifest")
        for name, item in files.items():
            verify_member(name)
            raw=archive.read(name)
            if item["member"]!=name or item["sha256"]!=digest(raw) or item["bytes"]!=len(raw):
                raise ValueError(f"Evidence member differs: {name}")
            if restore:
                path=Path(name)
                if not path.resolve().is_relative_to(Path.cwd().resolve()):
                    raise ValueError(f"Restore location escaped the repository: {name}")
                if path.exists():
                    if digest(path.read_bytes())!=item["sha256"]:
                        raise ValueError(f"Existing local evidence differs; retained: {name}")
                else:
                    missing.append(name)
        for name in missing:
            path=Path(name)
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as stream:
                stream.write(archive.read(name))
    for path, raw in updates.items() if restore else ():
        temp=path.with_name(f"{path.name}.{uuid4().hex}.pending")
        with temp.open("xb") as stream:
            stream.write(raw)
        temp.replace(path)
    print(f"Verified {len(files)} evidence files, including {len(prior)} historical JSON records; "
          f"restored {len(missing)}, historical line endings restored in {len(updates) if restore else 0} files")


def git(*args):
    return subprocess.check_output(["git","-c",f"safe.directory={Path.cwd().as_posix()}",*args])


def blob_files(tree):
    args = ["diff","--name-only","--diff-filter=ACMRT","-z"]
    if tree == "index":
        args += ["--cached",BASE]
    else:
        args += [BASE,tree]
    names=git(*args).decode("utf-8").strip("\0").split("\0")
    return sorted(p for p in names if p and p!=BLOB_LIST.as_posix())


def blob_lines(tree):
    prefix = "" if tree=="index" else tree
    return "".join(f"{digest(git('cat-file','blob',prefix+':'+p))}  {p}\n" for p in blob_files(tree))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("pack","verify-evidence","restore","write-blobs","verify-blobs"))
    parser.add_argument("--tree",default="index",help="index or a commit, e.g. HEAD after committing")
    args=parser.parse_args()
    if args.command=="pack":
        pack()
    elif args.command in ("verify-evidence","restore"):
        evidence(args.command=="restore")
    else:
        expected=blob_lines(args.tree)
        if args.command=="write-blobs":
            with BLOB_LIST.open("x",encoding="utf-8",newline="\n") as stream:
                stream.write(expected)
        elif BLOB_LIST.read_bytes() != expected.encode("utf-8"):
            raise ValueError("Git blob SHA-256 manifest differs from candidate contents")
        print(f"{args.command}: {len(expected.splitlines())} Git blob content SHA-256 entries")


if __name__=="__main__":
    main()
