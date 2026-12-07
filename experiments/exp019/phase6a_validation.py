"""Validate the frozen B/C policies on the existing small development patch."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from experiments.exp010.validation import fingerprint

from .phase1b import equal
from .phase5 import PRIOR, RAW, PROTOCOL, case_id, patch_inputs, read, run_patch


PATCH = "patch_3_5"


def extension_cases():
    for policy in ("B", "C"):
        for fraction, width in ((18, 4), (23, 5), (23, 8)):
            for fmt, memory in (("B0", "M0"), ("C3", "M1"), ("B0", "M1")):
                if (fraction, fmt, memory) != (18, "B0", "M0"):
                    yield (policy, policy, fraction, fmt, memory, width)


def validate_extensions(root, out, workers):
    config = read(PROTOCOL)
    files = patch_inputs(root, PATCH, fingerprint(
        {"h5": root / "input_files/filtered_feature_bc_matrix.h5"})["h5"])
    out.mkdir(parents=True, exist_ok=True)
    cases = list(extension_cases())
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(run_patch, root, out, PATCH, cases[i::workers], config, files, False)
                for i in range(workers)]
        for task in jobs:
            task.result()
    for group, policy, f, fmt, memory, width in cases:
        name = case_id((group, policy, f, fmt, memory, width))
        record = read(out / PATCH / (name + ".json"))
        prefix = "control" if (fmt, memory) == ("B0", "M1") else "baseline"
        baseline = read(RAW / "exp019-phase5/development-v2" / PATCH /
                        (case_id((prefix, policy, f, fmt, memory, width)) + ".json"))
        for key in ("hashes", "packet_sha256", "last_sha256", "output_sha256", "cache_sha256"):
            equal(record[key], baseline[key], f"{name}: {key}")
        equal(record["overflow"], 0, "I11 overflow")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 5))
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(RAW.resolve() / "exp019-phase6a"):
        parser.error("Write checkpoints under results/tmp/exp019-phase6a")
    validate_extensions(args.data_root, args.output, args.workers)


if __name__ == "__main__":
    main()
