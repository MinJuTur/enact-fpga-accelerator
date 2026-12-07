"""Run Phase 1-B unit and bounded real-data verification with deterministic evidence."""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import os
import platform
from time import perf_counter
import unittest

import h5py
import numpy as np
import pandas as pd
import psutil
import scipy
import shapely

from experiments.exp010.assignment import decode
from experiments.exp010.validation import fingerprint
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.formats import Layout
from experiments.exp012.validation import identity_hash, independent_csr
from experiments.exp012.workload import Workload, schedule
from experiments.exp015.host import load_patch_inputs
from experiments.exp015.optimized_host import prepare_edges_vectorized
from experiments.exp015.output_wire import pack_output, unpack_output

from .input_audit import REPO, build_rule, csr_hash, git, write_json
from .pe import Precision, quantize
from .pe_control import SEED, mark_last, run, verify_last
from .reference import canonical_arrays, reference
from .serialization import pack_state
from .summarize_audit import write_csv
from .test_pe_control import FIXTURE, matrix_cases


PATCH = "patch_3_2"
REF = REPO / "references/exp019_yeji_pe_reference.md"
REF_HASH = "9de1cd9b73cca98ac340455a903abd3ba1cf44ff45bead65d189b92dca91af84"
THREADS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
ASSUMPTIONS = {
    "historical_input": "G1-D1 with q=0 words and zero-valued output keys",
    "integration_input_for_later_phases": "G0-D0",
    "rounding": "ties-to-even on FP64; historical half-tie unresolved",
    "bypass_payload": 0,
    "order": "cell/bin/gene ordinals; full reversed cell order; stable input-position ties",
    "seed": SEED, "rng": "Python 3.11 Random.shuffle",
    "allocation": "FIFO allocation age; reload appends; LIFO free slots; ascending new addresses",
    "delivery": "immediate sequential result acceptance after final contribution",
    "f23_external_candidates": "5/8 little-endian bytes with zero padding above bit 34",
    "limitations": ["Historical exact stream and RNG unavailable", "No cycle timing or RTL",
                    "No historical real-data 60-case run or 42-patch precision sweep"],
}


def digest(value):
    # Normalize dictionary keys to their JSON representation before sorting.
    normalized = json.loads(json.dumps(value))
    return hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def equal(observed, expected, context):
    if observed != expected:
        raise ValueError(f"Mismatch at {context}: observed {observed!r}, expected {expected!r}")


def compare_keys(observed, expected, context):
    for key in sorted(observed.keys() | expected.keys()):
        equal(observed.get(key), expected.get(key), f"{context} key {key}")


def compare_csr(observed, expected, context):
    for field in expected:
        a, b = observed[field], expected[field]
        equal(len(a), len(b), f"{context} {field} length")
        for i, (left, right) in enumerate(zip(a, b)):
            equal(left, right, f"{context} {field}[{i}]")


def run_tests(output):
    modules = [f"experiments.exp019.test_{name}"
               for name in ("pe", "pe_control", "reference", "serialization")]
    historical = sorted(file.relative_to(REPO).with_suffix("").as_posix().replace("/", ".")
                        for f in range(10, 16)
                        for file in (REPO / f"experiments/exp{f:03}").glob("test*.py"))
    results = {}
    for scope, names in (("existing", historical), ("phase1a", ["experiments.exp019.test_input_audit"]),
                         ("phase1b", modules)):
        buffer = io.StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        result = unittest.TextTestRunner(stream=buffer, verbosity=2).run(suite)
        (output / f"{scope}-unittest.txt").write_text(buffer.getvalue(), encoding="utf-8")
        results[scope] = {
            "tests_run": result.testsRun, "failures": [str(test) for test, _ in result.failures],
            "errors": [str(test) for test, _ in result.errors], "skipped": len(result.skipped),
            "status": "PASS" if result.wasSuccessful() else "FAIL",
        }
        if not result.wasSuccessful():
            write_json(output / "test-results.json", results)
            raise ValueError(f"{scope} unittest failed; see local log")
    return results


def synthetic_matrix():
    results = []
    for f, i, order, capacity, rows in matrix_cases():
        precision = Precision(f, i)
        words = mark_last(rows, precision)
        verify_last(words)
        result = run(words, precision, capacity)
        compare_keys(result.output, reference(rows, f, i), f"synthetic F{f}/I{i} {order} slots={capacity}")
        results.append({"f": f, "i": i, "order": order, "capacity": capacity,
                        "spills": result.spills, "reloads": result.reloads,
                        "peak_slots": result.peak_slots, "status": "PASS"})
    return results


def smoke_input(root):
    baseline_path = REPO / "results/exp019/phase1a/fingerprints.json"
    previous = json.loads(baseline_path.read_text(encoding="utf-8"))[PATCH]
    paths = {role: root / "paper_results/chunks" / folder / f"{PATCH}.csv"
             for role, folder in ROLE_DIRS.items()}
    paths["h5"] = root / "input_files/filtered_feature_bc_matrix.h5"
    hashes = fingerprint(paths)
    equal(hashes, previous["input"]["file_sha256"], "Phase 1-A input files")
    bins, cells, x, _, bin_ids, cell_ids, ids, names = load_patch_inputs(root, PATCH, {})
    for name, values in (("bins", bin_ids), ("cells", cell_ids),
                         ("feature_ordinal_id_name", zip(range(len(ids)), ids, names))):
        equal(identity_hash(values), previous["input"]["id_hashes"][name], name)
    equal(csr_hash(x, "<u2"), previous["input"]["x_csr"], "Phase 1-A X CSR")
    bg, cg = decode(bins.geometry, True), decode(cells.geometry, True)
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    order = np.lexsort((ci, bi))
    bi, ci = bi[order], ci[order]
    areas = shapely.area(shapely.intersection(bg[bi], cg[ci]))
    edges = build_rule(bi, ci, areas, shapely.area(bg), positive=True, per_bin=True)
    signature = previous["conditions"]["G1-D1"]
    equal(hashlib.sha256(np.column_stack((edges.bins, edges.cells)).astype("<u4")).hexdigest(),
          signature["edge_sha256"], "Phase 1-A G1-D1 edges")
    equal(hashlib.sha256(edges.weights.astype("<f8")).hexdigest(),
          signature["weight_sha256"], "Phase 1-A G1-D1 weights")
    lengths = np.diff(x.indptr)[edges.bins]
    per_cell = np.zeros(len(cells), dtype=np.int64)
    np.add.at(per_cell, edges.cells, lengths)
    live = lengths > 0
    shared = np.unique(edges.cells[live & (edges.degree[edges.bins] > 1)])
    unity = np.unique(edges.cells[live & (edges.weights == 1)])
    tiny = live & (np.rint(edges.weights * 2**23) == 0)
    selected = {
        "first_nonempty": int(np.flatnonzero(per_cell)[0]),
        "first_shared_and_exact_unity": int(np.intersect1d(shared, unity)[0]),
        "first_f23_zero": int(edges.cells[tiny].min()),
        "largest_contribution_count": int(np.argmax(per_cell)),
    }
    ordinals = sorted(set(selected.values()))
    keep = np.isin(edges.cells, ordinals)
    local_cells = np.searchsorted(ordinals, edges.cells[keep])
    work = Workload(x, edges.bins[keep], local_cells, edges.weights[keep], len(ordinals))
    rows = [(int(cell), int(bin_), int(x.indices[k]), int(x.data[k]), float(weight))
            for cell, bin_, weight in zip(edges.cells[keep], work.bins, work.weights)
            for k in range(x.indptr[bin_], x.indptr[bin_ + 1])]
    rows.sort(key=lambda row: row[:3])
    equal(len(rows), int(per_cell[ordinals].sum()), "complete cell contributions")
    return rows, work, ordinals, selected, hashes


def cross_check(work, precision, states):
    f = precision.fraction
    mode = f"F{f}"
    order = schedule(work)
    layout = Layout(mode)
    weights = prepare_edges_vectorized(work, order, f)["word"]
    for pos, (weight, encoded) in enumerate(zip(work.weights, weights)):
        ours, old = quantize(weight, precision), layout.encode(weight)
        equal((ours.q, ours.exact_unity, ours.rounded_unity), (old.q, old.exact, old.rounded),
              f"{mode} EXP-012 edge {pos}")
        flags = int(ours.exact_unity) | (int(ours.rounded_unity) << 1)
        equal(int(encoded) & 0x3ffffff, ours.q | (flags << 24), f"{mode} EXP-015 edge {pos}")
    shape = (work.cell_count, work.counts.shape[1])
    actual = canonical_arrays(states, shape)
    expected, _ = independent_csr(work, order, mode, "value")
    compare_csr(actual, expected, f"{mode} EXP-012 CSR")
    widths = 4 if f == 18 else 8
    for pos, state in enumerate(zip(actual["values"], actual["overflow"])):
        equal(pack_state(f, widths, state), layout.pack(state), f"{mode} EXP-012 state {pos}")
    if f == 18:
        wire = pack_output(actual, shape)
        packed = b"".join(pack_state(f, 4, state)
                          for state in zip(actual["values"], actual["overflow"]))
        equal(wire[-len(packed):], packed, "F18 EXP-015 value payload")
        decoded, flags = unpack_output(wire, shape, {})
        compare_csr(dict(indptr=decoded.indptr.tolist(), indices=decoded.indices.tolist(),
                         values=[int(value * 2**f) for value in decoded.data],
                         overflow=flags.tolist()), actual, "F18 EXP-015 decoded CSR")
    return "PASS"


def smoke(root):
    rows, work, ordinals, selected, hashes = smoke_input(root)
    counts = Counter(row[0] for row in rows)
    local = {ordinal: pos for pos, ordinal in enumerate(ordinals)}
    records, cross, cells = [], {}, {}
    for f in (16, 18, 23):
        p = Precision(f)
        words = mark_last(rows, p)
        verify_last(words)
        expected = reference(rows, f, 11)
        categories = {
            "zero": Counter(), "exact_unity": Counter(), "rounded_unity": Counter(),
            "keys": Counter(), "zero_keys": Counter(),
        }
        for row, word in zip(rows, words):
            cell, _, _, _, weight = row
            if word.q == 0 and not word.bypass:
                categories["zero"][cell] += 1
            if word.bypass:
                name = "exact_unity" if weight == 1 else "rounded_unity"
                categories[name][cell] += 1
        for (cell, _), (value, _) in expected.items():
            categories["keys"][cell] += 1
            if value == 0:
                categories["zero_keys"][cell] += 1
        cells[f] = {cell: {name: counter[cell] for name, counter in categories.items()}
                    for cell in ordinals}
        output_hash = digest(sorted(expected.items()))
        input_hash = digest([(word.key, row[1], word.count, word.q, word.bypass, word.last)
                             for word, row in zip(words, rows)])
        for capacity in (None, 8):
            result = run(words, p, capacity)
            compare_keys(result.output, expected, f"smoke F{f} slots={capacity}")
            if capacity is None and f != 16:
                states = {(local[cell], gene): state for (cell, gene), state in result.output.items()}
                cross[f] = cross_check(work, p, states)
            equal(result.spills, result.reloads, f"smoke F{f} spill balance")
            if capacity is not None and not result.spills:
                raise ValueError("Limited smoke case did not exercise spill")
            records.append({"fraction": f, "integer": 11, "capacity": capacity or "unlimited",
                            "cells": len(ordinals), "contributions": len(rows), "keys": len(expected),
                            "zero_keys": sum(v == 0 for v, _ in expected.values()),
                            "overflow_keys": sum(flag for _, flag in expected.values()),
                            "spills": result.spills, "reloads": result.reloads,
                            "peak_slots": result.peak_slots, "input_sha256": input_hash,
                            "output_sha256": output_hash, "status": "PASS"})
    return {"patch": PATCH, "selection": selected, "contributions_by_cell": dict(counts),
            "cells_by_fraction": cells, "input_sha256": hashes, "records": records,
            "legacy_cross_check": cross}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--replay-of", type=Path)
    parser.add_argument("--publish", type=Path)
    args = parser.parse_args()
    if args.publish and not args.replay_of:
        parser.error("--publish requires --replay-of")
    if not args.output.resolve().is_relative_to((REPO / "results/tmp").resolve()):
        parser.error("--output must be under results/tmp")
    args.output.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    try:
        equal(fingerprint({"reference": REF})["reference"], REF_HASH, "reference file hash")
        equal({name: os.environ.get(name) for name in THREADS}, dict.fromkeys(THREADS, "1"),
              "thread limits")
        equal(platform.python_version(), "3.11.9", "Python version")
        sources = fingerprint({path.name: path for path in Path(__file__).parent.iterdir()
                               if path.suffix in {".py", ".md"}})
        phase1a = fingerprint({path.name: path for path in (REPO / "results/exp019/phase1a").iterdir()
                              if path.is_file()})
        evidence = {"tests": run_tests(args.output), "matrix": synthetic_matrix(),
                    "smoke": smoke(args.data_root), "source_sha256": sources,
                    "phase1a_results_sha256": phase1a}
        write_json(args.output / "evidence.json", evidence)
        manifest = {
            "commit": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "working_tree": git("status", "--porcelain", "--untracked-files=all").splitlines(),
            "python": platform.python_version(), "platform": platform.platform(),
            "versions": {"numpy": np.__version__, "scipy": scipy.__version__,
                         "pandas": pd.__version__, "h5py": h5py.__version__,
                         "psutil": psutil.__version__, "shapely": shapely.__version__,
                         "geos": shapely.geos_version_string},
            "threads": dict.fromkeys(THREADS, "1"), "reference_sha256": REF_HASH,
            "source_sha256": sources, "phase1a_results_sha256": phase1a,
            "tests": evidence["tests"], "seed": SEED, "fixture": FIXTURE,
            "data_scope": {"patch": PATCH, "selection": evidence["smoke"]["selection"]},
            "command": "python -B -m experiments.exp019.phase1b --data-root <local> --output <new-local>"
                       + (" --replay-of <first-run> --publish <new-summary>" if args.publish else ""),
            "wall_seconds": perf_counter() - start,
            "peak_working_set_bytes": getattr(psutil.Process().memory_info(), "peak_wset", None),
        }
        write_json(args.output / "manifest.json", manifest)
        if args.replay_of:
            with (args.replay_of / "evidence.json").open(encoding="utf-8") as handle:
                equal(digest(evidence), digest(json.load(handle)), "separate-process evidence")
        if args.publish:
            publish(args.publish, evidence, manifest, args.replay_of)
    except Exception as error:
        write_json(args.output / "failure.json", {"error": type(error).__name__, "detail": str(error)})
        raise
    print(f"Phase 1-B verification completed in {perf_counter() - start:.2f} s")


def publish(path, evidence, manifest, first):
    path.mkdir(parents=True, exist_ok=False)
    write_json(path / "test-results.json", evidence["tests"])
    write_json(path / "assumptions.json", ASSUMPTIONS)
    write_json(path / "smoke-details.json", {k: v for k, v in evidence["smoke"].items() if k != "records"})
    write_csv(path / "smoke-test.csv", evidence["smoke"]["records"])
    write_csv(path / "synthetic-matrix.csv", evidence["matrix"])
    previous = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    write_json(path / "manifest.json", {"run": previous, "replay": manifest,
                                        "deterministic_evidence_sha256": digest(evidence),
                                        "replay_matched": True})


if __name__ == "__main__":
    main()
