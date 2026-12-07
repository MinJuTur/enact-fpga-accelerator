"""Phase 7-A diagnostic: separate the effect of the whole-row LRU from the effect of cell-ordered B3 scheduling.

Runs the unchanged reference A kernel on development patches with the input cache at its normal size and with the
cache removed (its bytes added to the accumulator). It measures only; no policy is changed by this script.
"""
import argparse
from dataclasses import replace
import os
from pathlib import Path
import platform

from experiments.exp015.host import prepare_patch

from .integrated_host import audit, encode
from .integrated_kernel import CellKernel, capacity
from .phase1b import THREADS, equal
from .phase5 import PRIOR, RAW, patch_inputs, read, save, verify_prepared
from .phase7a import DEST, OLD_DEV

KEYS = ("x_payload", "x_pointer", "kernel_bytes", "cache_hits", "cache_misses", "adjacent_hits",
        "cache_evictions", "oversized_streamed_edges", "edges")


def measure(prepared, f, fmt, memory, width, cache_bytes):
    data, order, _, _ = encode(prepared, f, fmt)
    audit(data, prepared, order, f)
    base = capacity(memory)
    cap = base if cache_bytes is None else replace(base, cache=cache_bytes, accumulator=base.accumulator + base.cache - cache_bytes)
    kernel = CellKernel(data, f, width, memory, cap=cap)
    result = kernel.run()
    demand = kernel.demands(result)
    return {k: demand[k] for k in KEYS} | dict(cache_bytes=cap.cache, accumulator_bytes=cap.accumulator,
                                              peak_accumulator=result["peak"]["accumulator"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--patches", nargs="+", default=["patch_3_5", "patch_1_2"])
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(DEST.resolve()):
        parser.error("Use results/tmp/exp019-phase7a")
    equal(platform.python_version(), "3.11.9", "Python")
    equal({k: os.getenv(k) for k in THREADS}, dict.fromkeys(THREADS, "1"), "Threads")
    from experiments.exp010.validation import fingerprint
    h5 = fingerprint({"h5": args.data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    args.output.mkdir(parents=True, exist_ok=True)
    for patch in args.patches:
        prior = read(PRIOR / "phase2b/input-fingerprints.json")[patch]
        equal(patch_inputs(args.data_root, patch, h5), prior["files"], "Raw input fingerprints")
        prepared = prepare_patch(args.data_root, patch)
        verify_prepared(prepared, prior)
        normal = measure(prepared, 18, "B0", "M0", 4, None)
        old = read(OLD_DEV / patch / "baseline-A-F18-B0-M0-4B.json")["d"]
        equal({k: normal[k] for k in KEYS}, {k: old[k] for k in KEYS}, "Normal cache equals preserved Phase 5 A")
        none = measure(prepared, 18, "B0", "M0", 4, 0)
        save(args.output / f"{patch}.json", dict(patch=patch, normal=normal, no_cache=none))
        print(patch, "hits", normal["cache_hits"], "DRAM", normal["kernel_bytes"], "->", none["kernel_bytes"], flush=True)


if __name__ == "__main__":
    main()
