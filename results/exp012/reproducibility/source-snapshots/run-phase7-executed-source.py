"""Orchestrate Phase 7 checks and keep prior artifacts read-only apart from the approved erratum."""
import argparse
import json
import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path.cwd()))
from experiments.exp012.run import provenance


def sha(data):
    return sha256(data).hexdigest()


def digest(path):
    return sha(path.read_bytes())


def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", "-c",
                                    f"safe.directory={Path.cwd().as_posix()}", *args])


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)


def preflight(base, out):
    assert git("rev-parse", "HEAD").decode().strip() == "38ef093901eaecfe61838f0aeb1ff6b68f5a9c94"
    assert git("branch", "--show-current").decode().strip() == "exp/012-memory-traffic"
    prior = {}
    for suffix in ("1", "3a", "3b-1", "3b-2", "4", "5", "6"):
        folder = base/f"exp012-phase{suffix}-38ef0939"
        prior.update({p.as_posix(): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()})
    for phase in ("3a", "3b1", "3b2", "4", "5", "6"):
        archive = base/f"exp012-phase{phase}-review/exp012-phase{phase}-review.zip"
        prior[archive.as_posix()] = digest(archive)
    hash_file = out/"prior-artifact-hashes.json"
    if hash_file.exists():
        assert json.loads(hash_file.read_bytes()) == prior
    else:
        save(hash_file, prior)

    summary = base/"exp012-phase6-38ef0939/Summary.md"
    original = summary.read_bytes()
    old = "1,701,326\u20133,567,902 B".encode()
    new = "920,262\u20133,567,902 B".encode()
    assert original.count(old) == 1
    with ZipFile(base/"exp012-phase6-review/exp012-phase6-review.zip") as z:
        assert z.read(summary.as_posix()) == original
    backup = out/"phase6-Summary-before.md"
    with backup.open("xb") as stream:
        stream.write(original)
    local = base/"exp012-phase4-38ef0939/workers/sensitivity-05.log"
    archive = base/"exp012-phase4-review/exp012-phase4-review.zip"
    with ZipFile(archive) as z:
        archived = z.read(local.as_posix())
    raw = local.read_bytes()
    normalized = raw.decode("utf-8").replace("\r\n", "\n")
    pattern = r'File "[A-Za-z]:[^"]*[\\/]([^"\\/]+)"'
    filtered, count = re.subn(pattern, r'File "\1"', normalized)
    metrics = Path("results/exp011/all/patch_metrics.csv")
    blob = git("show", "HEAD:results/exp011/all/patch_metrics.csv")
    references = ["metadata.json", "selection.json", "patch_metrics.csv", "patch_manifest.csv"]
    save(out/"exp011-basis.json", {name: digest(metrics.parent/name) for name in references})
    summary.write_bytes(original.replace(old, new))
    save(out/"phase6-corrections.json", dict(
        summary=dict(original_sha256=sha(original), corrected_sha256=digest(summary),
                     before_path=backup.as_posix(), corrected_path=summary.as_posix(), old=old.decode(),
                     new=new.decode(), reason="Minimum is patch_3_5 at 920,262 B in input-reuse-headroom.csv."),
        fp32_failure_log=dict(path=local.as_posix(), original_sha256=sha(raw), review_zip_sha256=sha(archived),
                             review_archive=archive.as_posix(), redacted_traceback_paths=count,
                             newline_normalized=raw != normalized.encode(),
                             normalization_and_redaction_exact_match=filtered.encode() == archived),
        exp011_patch_metrics=dict(working_tree_sha256=digest(metrics), git_blob_sha256=sha(blob),
                                  lf_equivalent=metrics.read_bytes().replace(b"\r\n", b"\n") == blob,
                                  git_lf_to_crlf_exact_match=blob.replace(b"\n", b"\r\n") == metrics.read_bytes())))
    print("Phase 6 original preserved; FP32 archive transform exact:", filtered.encode() == archived, flush=True)
    save(out/"preflight-metadata.json", provenance())


def tests(out):
    suite = ["experiments.exp012.test_phase5", "experiments.exp012.test_phase4", "experiments.exp012.test_model_c",
             "experiments.exp012.test_phase3b", "experiments.exp012.test_model_b",
             "experiments.exp011.test_workload", "experiments.exp010.test_assignment"]
    cmd = ["-B", "-m", "unittest", *suite, "-v"]
    test = subprocess.run([sys.executable, *cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = re.sub(r"(?m)[A-Za-z]:[^\r\n]*?[\\/]anndata[\\/]_core[\\/]anndata.py:",
                 "anndata/_core/anndata.py:", test.stdout)
    with (out/"tests.txt").open("x", encoding="utf-8") as stream:
        stream.write(log)
    save(out/"test-command.json", dict(command=["python", *cmd], exit_code=test.returncode))
    print(log[-135:], flush=True)
    if test.returncode:
        raise SystemExit(test.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--legacy-sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previous-root", type=Path, default=Path("results/tmp"))
    args = parser.parse_args()
    base, out = args.previous_root, args.output
    out.mkdir(exist_ok=True)
    preflight(base, out)
    tests(out)
    jobs = {}
    for batch in ("row", "direct-32", "direct-35", "direct-55", "direct-12", "value"):
        jobs[batch] = ["-B", "-m", "experiments.exp012.phase7", "--data-root", str(args.data_root),
                       "--previous-root", str(base), "--output", str(out/"workers"/batch), "--batch", batch]
    jobs["b0"] = ["-B", "-m", "experiments.exp012.run", "--stage", "B0", "--data-root", str(args.legacy_sample),
                  "--phase1", str(base/"exp012-phase1-38ef0939"), "--output", str(out/"b0-regression.json")]
    jobs["phase6"] = ["-B", "-m", "experiments.exp012.phase6", "--phase4", str(base/"exp012-phase4-38ef0939"),
                      "--phase5", str(base/"exp012-phase5-38ef0939"),
                      "--archive4", str(base/"exp012-phase4-review/exp012-phase4-review.zip"),
                      "--archive5", str(base/"exp012-phase5-review/exp012-phase5-review.zip"),
                      "--exp011", "results/exp011/all", "--output", str(out/"phase6-regenerated")]
    (out/"workers").mkdir()
    private = {str(args.data_root): "<data-root>", str(args.legacy_sample): "<legacy-sample>"}
    save(out/"worker-commands.json", {name: ["python", *[private.get(a, a) for a in cmd]]
                                     for name, cmd in jobs.items()})
    active = {}
    for name, cmd in jobs.items():
        stream = (out/"workers"/f"{name}.log").open("xb")
        child = subprocess.Popen([sys.executable, *cmd], stdout=stream, stderr=subprocess.STDOUT)
        active[child] = name, stream
        print("started", name, flush=True)
    exit_codes = {}
    while active:
        for child, (name, stream) in list(active.items()):
            code = child.poll()
            if code is not None:
                stream.close()
                exit_codes[name] = code
                del active[child]
                print("finished", name, code, flush=True)
        if active:
            time.sleep(3)
    save(out/"worker-exits.json", exit_codes)
    return int(any(exit_codes.values()))


if __name__ == "__main__":
    raise SystemExit(main())
