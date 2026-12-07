"""Run the 42-patch precision audit with atomic per-condition checkpoints."""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import tempfile
from time import perf_counter

import h5py
import numpy as np
import psutil
import scipy
import shapely
from threadpoolctl import threadpool_info

from experiments.exp010.assignment import decode
from experiments.exp010.validation import fingerprint
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import identity_hash
from experiments.exp012.workload import canonical_counts, read_geometry
from src.extract_counts import CountSource

from .input_audit import REPO, build_rule, canonical, csr_hash, git, per_cell_counts, read_target
from .phase1b import REF, REF_HASH, THREADS, equal
from .phase2a import read
from .precision_eval import coefficients, fixed_matrix, multiply, statistics
from .stream import array_digest


PROTOCOL = Path(__file__).with_name("phase2b_protocol.json")
SOURCE_DIR = PROTOCOL.parent
PRIOR = REPO / "results/exp011/all"
ANCHORS = ("patch_3_2", "patch_1_4", "patch_1_1")


def install(root, out, signature, h5_hash, cfg):
    global ROOT, OUT, SIGNATURE, H5_HASH, CFG, HANDLE, COUNTS
    ROOT, OUT, SIGNATURE, H5_HASH, CFG = root, out, signature, h5_hash, cfg
    HANDLE = h5py.File(root / "input_files/filtered_feature_bc_matrix.h5", "r")
    COUNTS = CountSource(HANDLE["matrix"])


def checkpoint(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.stem, suffix=".pending",
                                     delete=False, mode="w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
    Path(handle.name).rename(path)


def cache(path):
    if path.exists():
        value = read(path)
        equal(value["signature"], SIGNATURE, str(path.name))
        return value
    return None


def fingerprint_csr(matrix, dtype):
    return json.dumps(csr_hash(matrix, dtype), separators=(",", ":"))


def geometry(bins, cells):
    bg, cg = decode(bins.geometry, True), decode(cells.geometry, True)
    ci, bi = shapely.STRtree(bg).query(cg, predicate="intersects")
    order = np.lexsort((ci, bi))
    ci, bi = ci[order], bi[order]
    if np.any((np.diff(bi) == 0) & (np.diff(ci) == 0)):
        raise ValueError("Duplicate geometry edge")
    area = shapely.area(shapely.intersection(bg[bi], cg[ci]))
    bin_area = shapely.area(bg)
    if (not np.all(np.isfinite(area) & (area >= 0)) or
            not np.all(np.isfinite(bin_area) & (bin_area > 0))):
        raise ValueError("Invalid geometry area")
    return (build_rule(bi, ci, area, bin_area, positive=True, per_bin=True),
            build_rule(bi, ci, area, bin_area, positive=False, per_bin=False), area)


def shape_bits(size):
    return max(0, size - 1).bit_length()


def verify_legacy(patch, fraction, matrix):
    if patch in ANCHORS and fraction in (16, 18, 23):
        prior = read(REPO / "results/exp019/phase1a/fingerprints.json")[patch]
        expected = prior["conditions"]["G1-D1"][f"f{fraction}_sum_csr"]
        equal(csr_hash(matrix, "<u8"), expected, f"{patch} phase1a integer CSR F{fraction}")
        return True
    return False


def run(task):
    patch, fractions, prior = task
    start = perf_counter()
    dest = OUT / patch
    dest.mkdir(exist_ok=True)
    paths = {r: ROOT / "paper_results/chunks" / folder / f"{patch}.csv"
             for r, folder in ROLE_DIRS.items()}
    hashes = fingerprint(paths)
    equal(hashes, {r: prior[f"{r}_sha256"] for r in paths}, f"{patch} EXP-011 file hashes")
    bins, cells = read_geometry(paths)
    bin_ids, cell_ids = bins["index"], cells.id
    names, feature_ids = COUNTS.names, COUNTS.ids
    if len(names) != 18085 or not feature_ids.is_unique or names.hasnans:
        raise ValueError("Unexpected H5 features")
    import pandas as pd
    positions = COUNTS.positions(pd.Index(bin_ids))
    x = canonical_counts(COUNTS.read_patch(pd.Index(bin_ids)))
    x64 = x.astype(np.int64)
    maximum = int(x.data.max(initial=0))
    if maximum > 65535:
        raise ValueError("Count exceeds u16")
    edge, other, area = geometry(bins, cells)
    count = len(cells)
    lengths = np.diff(x.indptr)[edge.bins]
    contributions = int(lengths.sum(dtype=np.int64))
    if contributions * maximum >= 2**63:
        raise ValueError("Unit bound proof failed")
    unit = multiply(edge, np.ones(len(edge.bins), np.int64), x64, count)
    bound, keys = int(unit.data.max(initial=0)), unit.nnz
    del unit
    target, lookup, selected, present = read_target(paths, names, pd.Index(cell_ids))
    totals = per_cell_counts(edge, count)
    mismatches = {k: int(np.count_nonzero(v != lookup[k])) for k, v in totals.items()}
    equal((len(bins), count, int(present.sum())),
          tuple(int(prior[k]) for k in ("bin_rows", "cell_rows", "lookup_rows")), f"{patch} dimensions")
    ref = multiply(edge, edge.weights, x, count)
    ref_other = multiply(other, other.weights, x, count)
    projection = canonical(ref[:, selected])
    validation = statistics(target, projection, CFG)
    validation["pass"] = not any(mismatches.values()) and validation["above_enact_atol"] == 0
    validation["lookup_single_mismatches"] = mismatches["num_unique_bins"]
    validation["lookup_shared_mismatches"] = mismatches["num_shared_bins"]
    validation["ref_shape"] = str(target.shape)
    validation["full_shape"] = str(ref.shape)
    del projection, target, lookup
    common = edge.keep
    delta = abs(other.weights[common] - edge.weights)
    changed = np.flatnonzero(delta)
    differ = {"removed_edges": int((~common).sum()), "zero_area_edges": int((area == 0).sum()),
              "changed_bin_degree": int(np.count_nonzero(edge.degree != other.degree)),
              "changed_bin_class": int(np.count_nonzero(np.minimum(edge.degree,2) != np.minimum(other.degree,2))),
              "changed_weights": len(changed), "max_weight_delta": float(delta.max(initial=0)),
              "first_weight_bin": int(edge.bins[changed[0]]) if len(changed) else None,
              "first_weight_cell": int(edge.cells[changed[0]]) if len(changed) else None,
              "fp64": statistics(ref, ref_other, CFG)}
    info = {"patch": patch, "signature": SIGNATURE, "files": hashes | {"h5": H5_HASH},
            "x": csr_hash(x, "<u2"), "fp64": csr_hash(ref, "<f8"),
            "h5_positions": array_digest(positions, "<u8"),
            "bins_id": identity_hash(bin_ids), "cells_id": identity_hash(cell_ids),
            "features": identity_hash(zip(range(len(names)), feature_ids, names)),
            "edges": array_digest(np.column_stack((edge.bins,edge.cells)), "<u4"),
            "weights": array_digest(edge.weights, "<f8"),
            "g0_edges": array_digest(np.column_stack((other.bins,other.cells)), "<u4"),
            "g0_weights": array_digest(other.weights, "<f8"),
            "reference_ordinals": array_digest(selected, "<u4")}
    if patch in ANCHORS:
        old = read(REPO / "results/exp019/phase1a/fingerprints.json")[patch]
        for key, expected in {"x":old["input"]["x_csr"],
                              "edges":old["conditions"]["G1-D1"]["edge_sha256"],
                              "weights":old["conditions"]["G1-D1"]["weight_sha256"]}.items():
            equal(info[key], expected, f"{patch} phase1a {key}")
    info["audit"] = {
        "patch": patch, "bins":len(bins), "features":x.shape[1], "x_nnz":x.nnz, "dtype":str(x.dtype),
        "duplicate_symbol_positions":int(names.duplicated(keep=False).sum()),
        "geometry_cells":count, "reference_cells":int(present.sum()),
        "unconnected_cells":int(np.count_nonzero(edge.degree[edge.bins] == 0)) if not count else
        int(np.count_nonzero(np.bincount(edge.cells,minlength=count)==0)),
        "empty_full_rows":int(np.count_nonzero(np.diff(ref.indptr)==0)),
        "linked_bins":int(np.count_nonzero(edge.degree)), "single_bins":int(np.count_nonzero(edge.degree==1)),
        "shared_bins":int(np.count_nonzero(edge.degree>1)), "edges":len(edge.bins),
        "weight_min":float(edge.weights.min()) if len(edge.weights) else None,
        "weight_max":float(edge.weights.max(initial=0)), "contributions":contributions, "keys":keys,
        "count_max":maximum, "count_over_255":int(np.count_nonzero(x.data>255)), "unit_bound":bound,
        "bin_bits":shape_bits(len(bins)), "cell_bits":shape_bits(count), "gene_bits":shape_bits(x.shape[1]),
        "h5_bins":len(COUNTS.barcodes)}
    info["geometry"] = differ
    info["enact"] = validation
    info["prepare_seconds"] = perf_counter() - start
    if not cache(dest/"input.json"):
        checkpoint(dest/"input.json", info)
    fp32_path = dest/"fp32.json"
    if not cache(fp32_path) and len(fractions)==17:
        fp32 = multiply(edge, edge.weights.astype(np.float32), x.astype(np.float32), count)
        equal(str(fp32.dtype), "float32", "FP32 SpMM dtype")
        checkpoint(fp32_path, {"signature":SIGNATURE,"patch":patch,**statistics(ref, fp32, CFG)})
        del fp32
    selected_outputs = {}
    for f in fractions:
        begun = perf_counter()
        path = dest/f"f{f}.json"
        saved = cache(path)
        if saved is not None and f not in (18,23):
            continue
        q = coefficients(edge.weights, f)
        equal(array_digest(q), array_digest(np.rint(edge.weights * 2**f).astype(np.int64)),
              f"{patch} exact vs vector quantizer F{f}")
        matrix, overflow = fixed_matrix(edge, q, x64, count, f, bound)
        verify = verify_legacy(patch, f, matrix)
        actual = matrix.astype(np.float64)
        actual.data *= 2.0**-f
        result = statistics(ref, actual, CFG, True)
        for cell in result["cell_cases"]:
            cell["shared_only"] = bool(totals["num_unique_bins"][cell["cell"]]==0 and
                                       totals["num_shared_bins"][cell["cell"]]>0)
        q0 = np.rint(other.weights * 2**f).astype(np.int64)
        deltaq = np.flatnonzero(q0[common] != q)
        equivalent = len(deltaq)==0 and int((~common).sum())==0
        if f in (18,23):
            other_result, other_overflow = actual, overflow
            if not equivalent:
                other_lengths = int(np.diff(x.indptr)[other.bins].sum(dtype=np.int64))
                other_raw, other_overflow = fixed_matrix(other,q0,x64,count,f,other_lengths*maximum)
                other_result = other_raw.astype(np.float64)
                other_result.data *= 2.0**-f
            selected_outputs[f] = actual
            impact = statistics(ref_other, other_result, CFG)
            impact["c1"] = other_overflow==0
            impact["integer_equal"] = equivalent or (
                np.array_equal(actual.indptr,other_result.indptr) and
                np.array_equal(actual.indices,other_result.indices) and
                np.array_equal(actual.data,other_result.data))
            if not cache(dest/f"g0-f{f}.json"):
                checkpoint(dest/f"g0-f{f}.json", {"signature":SIGNATURE, "patch":patch,"f":f,**impact})
        exact = edge.weights==1
        rounded = (q==2**f) & ~exact
        row = {"patch":patch,"f":f,"signature":SIGNATURE,"c1":overflow==0,"overflow":overflow,
               "c4":"BLOCKED","keys":keys,"contributions":contributions,"zero_keys":keys-matrix.nnz,
               "zero_edges":int(np.count_nonzero(q==0)),"zero_contributions":int(lengths[q==0].sum()),
               "exact_unity_edges":int(exact.sum()),"rounded_unity_edges":int(rounded.sum()),
               "exact_unity_contributions":int(lengths[exact].sum()),
               "rounded_unity_contributions":int(lengths[rounded].sum()),
               "changed_q":len(deltaq),"changed_bypass":int(np.count_nonzero((q==2**f)!=(q0[common]==2**f))),
               "first_q_bin":int(edge.bins[deltaq[0]]) if len(deltaq) else None,
               "first_q_cell":int(edge.cells[deltaq[0]]) if len(deltaq) else None,
               "stream_signature":hashlib.sha256((info["x"]["data"]+info["x"]["indices"]+
                   info["x"]["indptr"]+info["edges"]+array_digest(q,"<u4")).encode()).hexdigest(),
               "csr":fingerprint_csr(matrix,"<u8"),"legacy_checked":verify,**result,
               "seconds":perf_counter()-begun}
        if saved is None:
            checkpoint(path,row)
    if len(selected_outputs)==2 and not cache(dest/"tradeoff.json"):
        checkpoint(dest/"tradeoff.json", {"signature":SIGNATURE,"patch":patch,
                    **statistics(selected_outputs[18],selected_outputs[23],CFG)})
    report = {"signature":SIGNATURE,"patch":patch,"conditions":len(fractions),
              "wall_seconds":perf_counter()-start,"peak_working_set_bytes":psutil.Process().memory_info().peak_wset}
    if not cache(dest/"complete.json"):
        checkpoint(dest/"complete.json",report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--workers",type=int,default=3)
    parser.add_argument("--patch",action="append")
    parser.add_argument("--fraction",type=int,action="append")
    args=parser.parse_args()
    args.output=args.output.resolve()
    if not args.output.is_relative_to((REPO/"results/tmp").resolve()):
        parser.error("Output must be under results/tmp")
    start=perf_counter()
    cfg=read(PROTOCOL)
    equal(platform.python_version(),"3.11.9","Python")
    equal({k:os.environ.get(k) for k in THREADS},dict.fromkeys(THREADS,"1"),"threads")
    equal(fingerprint({"reference":REF})["reference"],REF_HASH,"historical reference")
    files={name:SOURCE_DIR/name for name in ("phase2b.py","phase2b_protocol.json","precision_eval.py",
                                             "reference.py","input_audit.py","test_precision_eval.py")}
    sources=fingerprint(files)
    with (PRIOR/"patch_manifest.csv").open(encoding="utf-8",newline="") as handle:
        patches={row["patch"]:row for row in csv.DictReader(handle)}
    equal(len(patches),42,"EXP-011 patch count")
    for folder in ROLE_DIRS.values():
        equal({p.stem for p in (args.data_root/"paper_results/chunks"/folder).glob("patch_*.csv")},
              set(patches), f"Input inventory {folder}")
    h5_hash=fingerprint({"h5":args.data_root/"input_files/filtered_feature_bc_matrix.h5"})["h5"]
    equal(h5_hash,read(PRIOR/"metadata.json")["h5_sha256"],"EXP-011 H5")
    signature=hashlib.sha256(json.dumps([sources,h5_hash],sort_keys=True).encode()).hexdigest()
    args.output.mkdir(parents=True,exist_ok=True)
    tasks=[(p,args.fraction or cfg["fractions"],patches[p]) for p in (args.patch or list(patches))]
    with ProcessPoolExecutor(max_workers=args.workers,initializer=install,
                             initargs=(args.data_root,args.output,signature,h5_hash,cfg)) as pool:
        from concurrent.futures import as_completed
        futures={pool.submit(run,t):t[0] for t in tasks}
        failures={}
        for future in as_completed(futures):
            patch=futures[future]
            try:
                result=future.result()
                print(f"{patch} PASS ({result['wall_seconds']:.1f}s)",flush=True)
            except Exception as error:
                failures[patch]=str(error)
                print(f"{patch} FAIL {error}",flush=True)
    manifest={"signature":signature,"sources":sources,"h5":h5_hash,"reference":REF_HASH,
              "head":git("rev-parse","HEAD"),"status":git("status","--short","--branch"),
              "python":platform.python_version(),"numpy":np.__version__,"scipy":scipy.__version__,
              "geos":shapely.geos_version_string,"threads":threadpool_info(),"workers":args.workers,
              "patches":[t[0] for t in tasks],"fractions":tasks[0][1],"failures":failures,
              "wall_seconds":perf_counter()-start}
    checkpoint(args.output/f"manifest-{os.getpid()}.json",manifest)
    if failures:
        raise SystemExit(1)


if __name__=="__main__":
    main()
