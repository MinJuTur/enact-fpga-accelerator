"""Continue a Phase 5 policy shard without overwriting existing checkpoints."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import platform

from experiments.exp010.validation import fingerprint
from experiments.exp015.host import prepare_patch

from .phase1b import THREADS, equal
from .phase5 import PRIOR, PROTOCOL, RAW, SOURCE, case_id, cases, patch_inputs, read, run_case, save, verify_prepared


def run_shard(root, main, out, patch, policy):
    manifest = read(main / "manifest.json")
    config = read(PROTOCOL)
    equal(fingerprint({k: SOURCE / k for k in manifest["sources"]}), manifest["sources"], "Phase 5 source pins")
    files = patch_inputs(root, patch, fingerprint({"h5": root / "input_files/filtered_feature_bc_matrix.h5"})["h5"])
    equal(files, manifest["inputs"][patch], "Shard input files")
    prior = read(PRIOR / "phase2b/input-fingerprints.json")[patch]
    prepared = prepare_patch(root, patch)
    verify_prepared(prepared, prior)
    folder = main / patch
    folder.mkdir(exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    save(out / "manifest.json", dict(patch=patch, policy=policy, protocol=manifest["protocol"],
                                    source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), input=files))
    references = {}
    # Traverse from the tail so the regular coordinator can work from the head.
    for case in reversed([c for c in cases(config) if c[1] == policy]):
        name = case_id(case)
        destination = folder / (name + ".json")
        if destination.exists():
            continue
        path = out / destination.name
        if not path.exists():
            record = run_case(prepared, patch, case, references, config)
            save(path, record)
        try:
            os.link(path, destination)
        except FileExistsError:
            equal(read(path)["hashes"], read(destination)["hashes"], "Overlapping shard output")
        print(patch, name, "PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--patch", choices=read(PROTOCOL)["patches"], required=True)
    parser.add_argument("--policy", choices=("A", "B", "C"), required=True)
    args = parser.parse_args()
    base = RAW.resolve() / "exp019-phase5"
    if not all(p.resolve().is_relative_to(base) for p in (args.main, args.output)):
        parser.error("Use results/tmp/exp019-phase5")
    if platform.python_version() != "3.11.9" or any(os.getenv(k) != "1" for k in THREADS):
        parser.error("Use Python 3.11.9 with the fixed BLAS environment")
    run_shard(args.data_root, args.main, args.output, args.patch, args.policy)


if __name__ == "__main__":
    main()
