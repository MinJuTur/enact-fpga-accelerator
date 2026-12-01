"""Independent arithmetic reference and compact reproducibility evidence."""
from collections import Counter
import csv
from hashlib import file_digest, sha256
import json
from pathlib import Path

import numpy as np

from experiments.exp011.inputs import ROLE_DIRS


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def array_hash(values, dtype):
    data = np.asarray(values, dtype=dtype)
    return sha256(data.tobytes(order="C")).hexdigest()


def identity_hash(values):
    return sha256(json.dumps(list(values), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def patch_inputs(root, patch, baseline=None):
    baseline = baseline or Path(__file__).resolve().parents[2] / "results/exp011/all"
    h5 = root / "input_files/filtered_feature_bc_matrix.h5"
    files = {role: root / "paper_results/chunks" / folder / f"{patch}.csv"
             for role, folder in ROLE_DIRS.items()}
    with (baseline / "patch_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
        reference = next((row for row in csv.DictReader(stream) if row["patch"] == patch), None)
    if reference is None or reference["issues"]:
        raise ValueError("No valid EXP-011 manifest entry for patch")
    hashes = {role: digest(path) for role, path in files.items()}
    hashes["h5"] = digest(h5)
    metadata = json.loads((baseline / "metadata.json").read_text(encoding="utf-8"))
    if hashes["h5"] != metadata["h5_sha256"] or any(
        hashes[role] != reference[f"{role}_sha256"] or
        files[role].stat().st_size != int(reference[f"{role}_bytes"]) for role in files
    ):
        raise ValueError("Input fingerprints differ from EXP-011")
    return dict(sha256=hashes, exp011_match=True, manifest_sha256=digest(baseline / "patch_manifest.csv"),
                metadata_sha256=digest(baseline / "metadata.json"))


def input_signatures(work, order):
    x = work.counts
    return dict(
        shape=list(x.shape), identities=work.identities,
        canonical_csr_sha256={key: array_hash(values, dtype) for key, values, dtype in (
            ("indptr", x.indptr, "<u8"), ("indices", x.indices, "<u4"), ("counts", x.data, "<u2"))},
        edge_sha256={key: array_hash(values, dtype) for key, values, dtype in (
            ("bin", work.bins, "<u4"), ("cell", work.cells, "<u4"), ("weight", work.weights, "<f8"))},
        schedule_sha256={"permutation": array_hash(order.order, "<u8"), "last": array_hash(order.last, "|u1")},
        raw_contributions=int(np.diff(x.indptr)[work.bins].sum()))


def compare_exp011(work, patch, scope, evidence, baseline=None):
    baseline = baseline or Path(__file__).resolve().parents[2] / "results/exp011/all"
    with (baseline / "patch_metrics.csv").open(encoding="utf-8-sig", newline="") as stream:
        expected = next((row for row in csv.DictReader(stream) if row["patch"] == patch and
                         row["gene_mode"] == ("full" if scope == "all" else "reference")), None)
    actual = dict(bins=work.counts.shape[0], cells=work.cell_count, features=work.counts.shape[1],
                  edges=len(work.bins), input_nnz=work.counts.nnz, contributions=evidence["raw_contributions"],
                  zero_weight_edges=int(np.count_nonzero(work.weights == 0)),
                  unity_edges=int(np.count_nonzero(work.weights == 1)))
    if expected is None or any(int(expected[k]) != v for k, v in actual.items()):
        raise ValueError("Input metrics differ from EXP-011")
    return dict(input_metrics=actual, expected_float64_output_nnz=int(expected["output_nnz"]),
                metrics_sha256=digest(baseline / "patch_metrics.csv"))


def independent_csr(work, order, mode, arithmetic):
    """CSR oracle without model arithmetic, cache, row packing or last flags."""
    rows = [{} for _ in range(work.cell_count)]
    stats = Counter(zero_weight=0, quantized_zero=0, exact_unity=0, rounded_unity=0,
                    active_contributions=0, overflowed_keys=0)
    fraction = {"F18": 18, "F23": 23}.get(mode)
    quantized = arithmetic == "value"
    for edge in order.order:
        b, c, w = int(work.bins[edge]), int(work.cells[edge]), float(work.weights[edge])
        stats["zero_weight"] += w == 0
        stats["exact_unity"] += w == 1
        factor = w
        if quantized:
            if not 0 <= w <= 1:
                raise ValueError("Reference weight outside [0, 1]")
            if fraction is None:
                factor = np.float32(w)
            else:
                num, den = w.as_integer_ratio()
                q, remainder = divmod(num << fraction, den)
                factor = q + (2*remainder > den or (2*remainder == den and q % 2 == 1))
                stats["rounded_unity"] += w != 1 and factor == 1 << fraction
            stats["quantized_zero"] += int(w != 0 and factor == 0)
        if not factor:
            continue
        first, end = map(int, work.counts.indptr[b:b+2])
        for i in range(first, end):
            g, count = int(work.counts.indices[i]), int(work.counts.data[i])
            v = count*factor if quantized else 1
            if quantized and fraction is None:
                v = float(np.float32(v))
                if v:
                    v = float(np.float32(rows[c].get(g, 0) + v))
            if v:
                stats["active_contributions"] += 1
                rows[c][g] = v if quantized and fraction is None else rows[c].get(g, 0) + v
    pointers, indices, values, overflow = [0], [], [], []
    for row in rows:
        for gene in sorted(row):
            indices.append(gene)
            if quantized:
                v = row[gene]
                limit = (1 << (fraction + 11)) - 1 if fraction is not None else v
                values.append(min(v, limit))
                overflow.append(v > limit)
        pointers.append(len(indices))
    stats["overflowed_keys"] = sum(overflow)
    return dict(indptr=pointers, indices=indices, values=values, overflow=overflow), dict(stats)


def validate_csr(work, order, config, actual, *, reference=None):
    expected, stats = (independent_csr(work, order, config.layout.mode, config.arithmetic)
                       if reference is None else reference)
    value = config.arithmetic == "value"
    pointers, indices = actual["indptr"], actual["indices"]
    canonical = (len(pointers) == work.cell_count + 1 and pointers[0] == 0 and
                 pointers[-1] == len(indices) and all(0 <= g < work.counts.shape[1] for g in indices) and
                 all(0 <= a <= b <= len(indices) and all(indices[i] < indices[i+1] for i in range(a, b-1))
                     for a, b in zip(pointers, pointers[1:])) and
                 len(actual["values"]) == len(actual["overflow"]) == (len(indices) if value else 0))
    support_errors = value_errors = flag_errors = 0
    max_error = 0
    if canonical and actual != expected:
        for cell in range(work.cell_count):
            a, b = pointers[cell:cell+2]
            x, y = expected["indptr"][cell:cell+2]
            observed = dict(zip(indices[a:b], range(a, b)))
            target = dict(zip(expected["indices"][x:y], range(x, y)))
            support_errors += len(observed.keys() ^ target.keys())
            if value:
                for key in observed.keys() | target.keys():
                    i, j = observed.get(key), target.get(key)
                    delta = abs((actual["values"][i] if i is not None else 0) -
                                (expected["values"][j] if j is not None else 0))
                    max_error = max(max_error, delta)
                    value_errors += delta != 0
                    flag_errors += ((actual["overflow"][i] if i is not None else False) !=
                                    (expected["overflow"][j] if j is not None else False))
    hashes = {key: array_hash(actual[key], dtype) for key, dtype in (
        ("indptr", "<u8"), ("indices", "<u4"), ("values", "<f4" if config.layout.mode == "FP32" else "<u8"),
        ("overflow", "|u1")) if canonical and (value or key in ("indptr", "indices"))}
    return dict(passed=canonical and support_errors == value_errors == flag_errors == 0,
                canonical=canonical, arithmetic_mode=config.arithmetic, output_nnz=len(indices), sha256=hashes,
                support_mismatches=support_errors if canonical else None,
                value_mismatches=value_errors if canonical and value else None,
                overflow_mismatches=flag_errors if canonical and value else None,
                max_abs_error=max_error if canonical and value else None,
                output_overflow_count=sum(actual["overflow"]) if value else None,
                reference_statistics=stats)
