"""Full-patch historical PE replay with independent verification and checkpoints."""
import argparse
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from time import perf_counter

import numpy as np
import psutil
import scipy
import shapely

from experiments.exp010.assignment import decode
from experiments.exp010.validation import fingerprint
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import identity_hash
from experiments.exp015.host import load_patch_inputs

from .input_audit import REPO, build_rule, csr_hash, git, product, stream_hashes, write_json
from .phase1b import REF, REF_HASH, THREADS, equal
from .replay import Replay, compile_kernel
from .stream import array_digest, cap_sums, check_last, exact_sums, from_edges, mark_and_verify, permutation
from .summarize_audit import write_csv
from .test_replay import differential, synthetic


SOURCE = Path(__file__).parent
PRIOR = REPO / "results/exp019/phase1a"
PROTOCOL = SOURCE / "phase2a_protocol.json"
PATCH_INDEX = "patch_3_2"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load(root, patch, h5_hash, fractions):
    start = perf_counter()
    old = read(PRIOR / "fingerprints.json")[patch]
    paths = {role: root / "paper_results/chunks" / folder / f"{patch}.csv"
             for role, folder in ROLE_DIRS.items()}
    files = fingerprint(paths) | {"h5": h5_hash}
    equal(files, old["input"]["file_sha256"], f"{patch} input file hashes")
    bins, cells, x, _, bin_ids, cell_ids, feature_ids, names = load_patch_inputs(root, patch, {})
    for name, ids in (("bins", bin_ids), ("cells", cell_ids),
                      ("feature_ordinal_id_name", zip(range(len(names)), feature_ids, names))):
        equal(identity_hash(ids), old["input"]["id_hashes"][name], f"{patch} {name}")
    equal(csr_hash(x, "<u2"), old["input"]["x_csr"], f"{patch} X")
    bg, cg = decode(bins.geometry, True), decode(cells.geometry, True)
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    order = np.lexsort((ci, bi))
    ci, bi = ci[order], bi[order]
    areas = shapely.area(shapely.intersection(bg[bi], cg[ci]))
    areas_bin = shapely.area(bg)
    if not np.isfinite(areas).all() or not np.all(np.isfinite(areas_bin) & (areas_bin > 0)):
        raise ValueError("Invalid geometry areas")
    edges = build_rule(bi, ci, areas, areas_bin, positive=True, per_bin=True)
    del bg, cg, bi, ci, areas, order, bins, cells
    prior = old["conditions"]["G1-D1"]
    edge_hash = array_digest(np.column_stack((edges.bins, edges.cells)), "<u4")
    weight_hash = array_digest(edges.weights, "<f8")
    equal(edge_hash, prior["edge_sha256"], f"{patch} edges")
    equal(weight_hash, prior["weight_sha256"], f"{patch} weights")
    data = from_edges(edges, x)
    count = len(cell_ids)
    unit = product(edges, np.ones(len(edges.bins), np.int64), x.astype(np.int64), count)
    bound = int(unit.data.max(initial=0))
    unit_codes = np.repeat(np.arange(count, dtype=np.uint64), np.diff(unit.indptr))
    unit_codes *= x.shape[1]
    unit_codes += unit.indices.astype(np.uint64)
    if not np.array_equal(unit_codes, data.key_codes):
        raise ValueError("Contribution key set differs from independent unit CSR")
    del unit, unit_codes
    with (PRIOR / "conditions.csv").open(encoding="utf-8", newline="") as handle:
        stats = next(row for row in csv.DictReader(handle)
                     if row["patch"] == patch and row["rule"] == "G1-D1")
    meta = {"files": files, "ordinals": old["input"]["id_hashes"], "x": old["input"]["x_csr"],
            "edge_sha256": edge_hash, "weight_sha256": weight_hash, "geometry": "G1-D1",
            "contributions": len(data.keys), "keys": len(data.key_codes), "cells": count,
            "count_max": int(x.data.max(initial=0)), "unit_bound": bound, "fractions": {}}
    for key, field in (("contributions", "contributions_all"), ("keys", "keys_all"),
                       ("unit_bound", "unit_upper_bound")):
        equal(meta[key], int(stats[field]), f"{patch} {key}")
    equal(meta["count_max"], old["input"]["count_max"], f"{patch} count max")
    qs = {f: np.rint(edges.weights * (1 << f)).astype(np.uint32) for f in fractions}
    signatures = stream_hashes(edges, np.lexsort((edges.bins, edges.cells)), x, qs)
    sums = {}
    for f in fractions:
        q = qs[f]
        sums[f], matrix = exact_sums(edges, x, data, f, count)
        equal(csr_hash(matrix, "<u8"), prior[f"f{f}_sum_csr"], f"{patch}/F{f} integer CSR")
        for scope in ("all", "effective"):
            name = f"f{f}_{scope}"
            equal(signatures[name], prior["stream_cell_first"][name], f"{patch} {name}")
        lengths = np.diff(x.indptr)[edges.bins]
        exact = edges.weights == 1
        rounded = (q == 1 << f) & ~exact
        detail = {"zero_contributions": int(lengths[q == 0].sum()), "positive_keys": matrix.nnz,
                  "zero_keys": len(data.key_codes) - matrix.nnz,
                  "exact_unity_edges": int(exact.sum()), "rounded_unity_edges": int(rounded.sum()),
                  "exact_unity_contributions": int(lengths[exact].sum()),
                  "rounded_unity_contributions": int(lengths[rounded].sum()),
                  "stream_sha256": signatures[f"f{f}_all"],
                  "effective_sha256": signatures[f"f{f}_effective"]}
        for field in detail.keys() - {"stream_sha256", "effective_sha256"}:
            equal(detail[field], int(stats[f"quantization.{f}.{field}"]), f"{patch}/F{f} {field}")
        meta["fractions"][str(f)] = detail
    meta["input_seconds"] = perf_counter() - start
    return data, qs, sums, meta, x.shape[1], edges.weights


def deterministic(record):
    return {key: value for key, value in record.items()
            if not key.endswith("_seconds") and key != "peak_working_set_bytes"}


def check_output(output, emitted, sums, codes, bits, genes, cells):
    start = perf_counter()
    expected = cap_sums(sums, bits)
    flag = np.uint64(1 << bits)
    cap = flag - np.uint64(1)
    missing = int(np.count_nonzero(output == np.iinfo(np.uint64).max))
    multiplicity = np.bincount(emitted, minlength=len(codes))
    duplicate = int(np.count_nonzero(multiplicity > 1))
    missing += int(np.count_nonzero((multiplicity == 0) & (output != np.iinfo(np.uint64).max)))
    a_error = int(np.count_nonzero((output & cap) != (expected & cap)))
    flag_error = int(np.count_nonzero((output & flag) != (expected & flag)))
    if missing or duplicate or a_error or flag_error:
        raise ValueError(f"Output mismatch: missing={missing}, duplicate={duplicate}, A={a_error}, flag={flag_error}")
    nonzero = (output & cap) != 0
    csr_codes = codes[nonzero]
    row_counts = np.bincount((csr_codes // genes).astype(np.int64), minlength=cells)
    pointers = np.r_[0, row_counts.cumsum()]
    return {"missing": missing, "duplicate": duplicate, "a_mismatches": a_error,
            "overflow_mismatches": flag_error, "zero_keys": int((~nonzero).sum()),
            "overflow_keys": int(np.count_nonzero(output & flag)),
            "saturated_keys": int(np.count_nonzero((output & cap) == cap)),
            "canonical_state_sha256": array_digest(output, "<u8"),
            "emission_sha256": array_digest(emitted, "<u4"),
            "csr_indptr_sha256": array_digest(pointers, "<u8"),
            "csr_indices_sha256": array_digest(csr_codes % genes, "<u4"),
            "csr_values_sha256": array_digest(output[nonzero] & cap, "<u8"),
            "validation_seconds": perf_counter() - start}


def run_patch(root, patch, h5_hash, config, dataset, engine, out, key, replay_from=None):
    fractions = {"f18": (18,), "extensions": (16, 23), "replay": (18,)}[dataset]
    data, qs, sums, meta, genes, weights = load(root, patch, h5_hash, fractions)
    count = len(data.key_codes)
    path = out / f"{patch}-{dataset}-input.json"
    if not path.exists():
        write_json(path, meta)
    if patch == PATCH_INDEX and dataset == "f18":
        pilot_path = out / "pilot.json"
        if not pilot_path.exists():
            prior = read(REPO / "results/exp019/phase1b/smoke-details.json")
            cells = sorted(set(prior["selection"].values()))
            selection = np.flatnonzero(np.isin(data.cell, cells))
            rows = [(int(data.cell[p]), int(data.bin[p]), int(data.gene[p]), int(data.count[p]),
                     float(weights[data.edge[p]])) for p in selection]
            equal(len(rows), sum(prior["contributions_by_cell"].values()), "Phase 1-B smoke contributions")
            write_json(pilot_path, {"signature": key, "synthetic_cases": synthetic(engine),
                                    "real_cases": differential(engine, rows, genes, (16, 18, 23), (0, 8)),
                                    "cells": cells, "contributions": len(rows)})
        equal(read(pilot_path)["signature"], key, "pilot checkpoint provenance")
    negatives = []
    if dataset == "extensions":
        canonical = permutation(data, "cell", config["seed"])
        stale = np.empty(len(canonical), dtype=np.uint8)
        stale[canonical] = mark_and_verify(data.keys, canonical, count)
    orders = ("bin",) if dataset == "replay" else config["orders"]
    for name in orders:
        start = perf_counter()
        order = permutation(data, name, config["seed"])
        order_seconds = perf_counter() - start
        start = perf_counter()
        last = mark_and_verify(data.keys, order, count)
        last_seconds = perf_counter() - start
        order_hash, last_hash = array_digest(order, "<u4"), array_digest(last)
        if dataset == "extensions" and name in ("bin", "random", "reverse"):
            flags = stale[order]
            incorrect = check_last(data.keys[order], flags, count)
            controller = "identical to verified bin last"
            if incorrect:
                try:
                    engine.run(data.keys, data.count, qs[16][data.edge], order, flags,
                               count, 16, 11, 4096)
                except ValueError as error:
                    if "Replay error 1:" not in str(error):
                        raise
                    controller = str(error)
                else:
                    raise ValueError("Controller accepted stale last")
            negatives.append({"order": name, "invalid_flags": incorrect,
                              "expected": "PASS" if name == "bin" else "FAIL",
                              "observed": "PASS" if incorrect == 0 else "FAIL",
                              "controller": controller})
        for fraction in fractions:
            if fraction == 23 and name != config["diagnostic_order"]:
                continue
            coeff = qs[fraction][data.edge]
            for integer in config["integers"]:
                for capacity in config["capacities"]:
                    if dataset == "replay" and (integer, capacity) != (6, 4096):
                        continue
                    if fraction == 23 and capacity != config["diagnostic_capacity"]:
                        continue
                    basename = f"{patch}-{fraction}-{name}-{integer}-{capacity}.json"
                    checkpoint = out / basename
                    if checkpoint.exists():
                        saved = read(checkpoint)
                        equal(saved["signature"], key, "checkpoint provenance")
                        equal((saved["order_sha256"], saved["last_sha256"]), (order_hash, last_hash),
                              "checkpoint input order/last")
                        continue
                    start = perf_counter()
                    result, emitted, metrics = engine.run(data.keys, data.count, coeff, order, last,
                                                          count, fraction, integer, capacity)
                    pe_seconds = perf_counter() - start
                    verified = check_output(result, emitted, sums[fraction], data.key_codes,
                                            fraction + integer, genes, meta["cells"])
                    del result, emitted
                    historical_width = 4 if fraction <= 18 else 0
                    record = {"patch": patch, "fraction": fraction, "order": name,
                              "integer": integer, "capacity": capacity, "status": "PASS",
                              "contributions": len(data.keys), "keys": count, "signature": key,
                              "order_sha256": order_hash, "last_sha256": last_hash,
                              "input_seconds": meta["input_seconds"], "order_seconds": order_seconds,
                              "last_seconds": last_seconds, "pe_seconds": pe_seconds,
                              "peak_working_set_bytes": psutil.Process().memory_info().peak_wset,
                              "historical_write_bytes": historical_width * metrics["spills"] if historical_width else None,
                              "historical_read_bytes": historical_width * metrics["reloads"] if historical_width else None,
                              "kernel_write_bytes": 8 * metrics["spills"],
                              "kernel_read_bytes": 8 * metrics["reloads"],
                              **metrics, **verified}
                    record["condition_seconds"] = pe_seconds + verified["validation_seconds"]
                    if replay_from:
                        equal(deterministic(record), deterministic(read(replay_from / basename)),
                              f"representative replay {basename}")
                    temporary = checkpoint.with_suffix(".pending")
                    write_json(temporary, record)
                    temporary.rename(checkpoint)
                    print(f"{basename}: PASS resident={metrics['peak_resident']} "
                          f"spill={metrics['spills']} PE={pe_seconds:.2f}s", flush=True)
    if negatives and not (out / "negative.json").exists():
        write_json(out / "negative.json", negatives)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--group", required=True, choices=("f18", "extensions", "replay"))
    parser.add_argument("--compiler", default="g++")
    parser.add_argument("--replay-from", type=Path)
    args = parser.parse_args()
    if (args.group == "replay") != bool(args.replay_from):
        parser.error("Specify --replay-from exactly for the replay group")
    if not args.output.resolve().is_relative_to((REPO / "results/tmp").resolve()):
        parser.error("Output must be in results/tmp")
    equal(platform.python_version(), "3.11.9", "Python")
    equal({name: os.environ.get(name) for name in THREADS}, dict.fromkeys(THREADS, "1"), "threads")
    equal(fingerprint({"ref": REF})["ref"], REF_HASH, "historical reference")
    start = perf_counter()
    config = read(PROTOCOL)
    sources = fingerprint({p.name: p for p in SOURCE.iterdir() if p.suffix in {".py", ".cpp", ".json", ".md"}})
    h5 = fingerprint({"h5": args.data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
    compiler = subprocess.check_output([args.compiler, "--version"], text=True).splitlines()[0]
    signature = sha256(json.dumps([sources, h5, compiler], sort_keys=True).encode()).hexdigest()
    args.output.mkdir(parents=True, exist_ok=True)
    dll = args.output / "replay.dll"
    build_path = args.output / "build.json"
    if build_path.exists():
        equal(read(build_path), {"signature": signature, "dll": fingerprint({"dll": dll})["dll"]}, "DLL checkpoint")
    else:
        compile_kernel(args.compiler, dll)
        write_json(build_path, {"signature": signature, "dll": fingerprint({"dll": dll})["dll"]})
    engine = Replay(dll)
    patches = [PATCH_INDEX] if args.group == "extensions" else config["patches"]
    for patch in patches:
        run_patch(args.data_root, patch, h5, config, args.group, engine, args.output, signature, args.replay_from)
    write_json(args.output / f"{args.group}-manifest.json",
               {"signature": signature, "sources": sources, "h5": h5, "reference": REF_HASH,
                "head": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
                "status": git("status", "--short", "--branch"), "compiler": compiler,
                "python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
                "geos": shapely.geos_version_string, "threads": dict.fromkeys(THREADS, "1"),
                "command": f"python -B -m experiments.exp019.phase2a --group {args.group} "
                           "--data-root <local> --output <run>",
                "wall_seconds": perf_counter() - start})


if __name__ == "__main__":
    main()
