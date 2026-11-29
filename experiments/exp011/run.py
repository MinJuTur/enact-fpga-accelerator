"""Audit inputs or compute EXP-011 sparse workload summaries."""
import argparse
import csv
import hashlib
from dataclasses import replace
from importlib.metadata import version
import os
from pathlib import Path
import platform
import subprocess
import sys

import h5py
import numpy as np
import pandas as pd
import psutil
import shapely
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import assign
from experiments.exp010.run import PACKAGES, THREAD_ENV, write_json
from experiments.exp010.validation import ATOL, fingerprint
from src.enact_data import select_reference_features
from src.extract_counts import CountSource

from .inputs import EXPECTED_PATCHES, audit_boundaries, inventory
from .validation import validate_patch
from .workload import characterize

H5_PATH = Path("input_files/filtered_feature_bc_matrix.h5")
PATCH_ERRORS = (ValueError, OSError, shapely.errors.GEOSException)


def write_rows(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


def metadata(args, source):
    repo = Path(__file__).resolve().parents[2]

    def git(*parameters):
        return subprocess.check_output(
            ["git", "-c", f"safe.directory={repo.as_posix()}", *parameters],
            cwd=repo, text=True,
        ).strip()

    code = sorted((repo / "experiments/exp011").glob("*.py"))
    code.extend(repo / part for part in (
        "src/extract_counts.py", "src/enact_data.py",
        "experiments/exp010/assignment.py", "experiments/exp010/validation.py",
    ))
    command = ("python -B -m experiments.exp011.run --data-root <data-root>"
               f" --output-root <new-output-root> --patch {args.patch} --gene-mode {args.gene_mode}")
    return {
        "git_branch": git("branch", "--show-current"),
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "source_sha256": {
            path.relative_to(repo).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in code
        },
        "command": command + (" --audit-only" if args.audit_only else ""),
        "python": sys.version.split()[0],
        "packages": {name: version(name) for name in PACKAGES},
        "os": platform.platform(), "cpu": os.environ.get("PROCESSOR_IDENTIFIER", platform.processor()),
        "physical_cores": psutil.cpu_count(logical=False), "logical_cores": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "thread_environment": {name: os.environ.get(name) for name in THREAD_ENV},
        "threadpool_limit": 1, "seed": None, "atol": ATOL, "rtol": 0,
        "h5_sha256": fingerprint({"h5": args.data_root / H5_PATH})["h5"],
        "h5_shape_feature_by_barcode": [source.feature_count, len(source.barcodes)],
        "h5_stored_entries": int(source.ptr[-1]),
        "h5_count_dtype": str(source.matrix["data"].dtype),
        "h5_index_dtype": str(source.matrix["indices"].dtype),
        "duplicate_symbol_groups": int(source.names[source.names.duplicated(keep=False)].nunique()),
        "distance_unit": "native geometry coordinate unit (physical calibration unverified)",
        "payload_model": "gene index and count entries only; excludes row pointers, weights, "
                         "headers, outputs, partials, padding and DMA",
        "upstream_enact_commit": "5cf6f2a3612589cecdfabaafd682005c5166f8f1",
    }


def error_reason(exc):
    if isinstance(exc, OSError):
        return f"{type(exc).__name__} (errno {exc.errno})"
    return str(exc)


def evaluate_patch(patch, files, source, reference_features, modes):
    bins = pd.read_csv(files["bins"], usecols=["index", "geometry"], dtype={"index": str})
    cells = pd.read_csv(files["cells"], usecols=["id", "geometry"], dtype={"id": str})
    if cells.id.isna().any() or not cells.id.is_unique:
        raise ValueError("Missing or duplicate geometry cell ID")
    counts = source.read_patch(pd.Index(bins["index"]))
    counts.check_format(full_check=True)
    if not np.issubdtype(counts.dtype, np.integer) or np.any(counts.data < 0):
        raise ValueError("Expected nonnegative integer H5 counts")
    if not counts.has_canonical_format:
        counts = counts.astype(np.int64)
        counts.sum_duplicates()
    counts.eliminate_zeros()
    if modes == ("reference",):
        counts = select_reference_features(counts, source.names, reference_features)
    full_assignment = assign("C", bins, cells, counts, {})
    for mode in modes:
        features = reference_features if mode == "reference" else source.names
        try:
            matrix, result = counts, full_assignment
            if mode == "reference" and len(modes) == 2:
                # Column selection commutes with W @ X. The full path keeps
                # original feature positions, including duplicate symbols.
                matrix = select_reference_features(counts, source.names, features)
                output = select_reference_features(result.matrix, source.names, features)
                result = replace(result, matrix=output)
            metrics, distributions = characterize(cells, matrix, result)
            verification = validate_patch(patch, files, bins, cells, matrix, features, result, metrics, mode)
            yield mode, metrics, distributions, verification
        except PATCH_ERRORS as exc:
            yield mode, None, None, {"passed": False, "reason": error_reason(exc)}


def run(args, source, out):
    if not source.ids.is_unique or (source.ids == "").any():
        raise ValueError("Missing or duplicate feature ID")
    manifest, paths, features, unexpected = inventory(args.data_root, source)
    write_json(out / "metadata.json", metadata(args, source))
    by_patch = {row["patch"]: row for row in manifest}
    if args.audit_only or args.patch == "all":
        boundaries = audit_boundaries(source, manifest, paths)
        boundaries["unexpected_file_counts"] = unexpected
        write_json(out / "boundary_audit.json", boundaries)
    elif not by_patch[args.patch]["issues"]:
        by_patch[args.patch].update({
            f"{role}_sha256": digest
            for role, digest in fingerprint(paths[args.patch]).items()
        })
    write_rows(out / "patch_manifest.csv", manifest)
    if args.audit_only:
        return int(any(row["issues"] for row in manifest) or any(unexpected.values()))

    modes = ("reference", "full") if args.gene_mode == "both" else (args.gene_mode,)
    patches = sorted(EXPECTED_PATCHES) if args.patch == "all" else [args.patch]
    metrics_rows, distribution_rows, validation = [], [], {}
    for patch in patches:
        validation[patch] = {}
        try:
            if by_patch[patch]["issues"]:
                raise ValueError(by_patch[patch]["issues"])
            for mode, metrics, distributions, verification in evaluate_patch(
                    patch, paths[patch], source, features[patch], modes):
                validation[patch][mode] = verification
                if metrics is not None:
                    metrics_rows.append({"patch": patch, "gene_mode": mode, **metrics})
                    distribution_rows.extend(
                        {"patch": patch, "gene_mode": mode, "metric": name, **stats}
                        for name, stats in distributions.items()
                    )
        except PATCH_ERRORS as exc:
            for mode in modes:
                validation[patch].setdefault(mode, {"passed": False, "reason": error_reason(exc)})
        print(patch, {mode: row["passed"] for mode, row in validation[patch].items()}, flush=True)

    write_json(out / "validation.json", validation)
    if metrics_rows:
        write_rows(out / "patch_metrics.csv", metrics_rows)
        write_rows(out / "distributions.csv", distribution_rows)
    failed = any(not row["passed"] for patch in validation.values() for row in patch.values())
    if args.patch == "all":
        from .summary import summarize
        summarize(out, metrics_rows, distribution_rows, validation)
    return int(failed or (args.patch == "all" and
                          (any(unexpected.values()) or any(row["issues"] for row in manifest))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", choices=["all", *sorted(EXPECTED_PATCHES)], default="patch_3_2")
    parser.add_argument("--gene-mode", choices=["reference", "full", "both"], default="both")
    parser.add_argument("--output-root", type=Path, required=True, help="new local output directory")
    parser.add_argument("--audit-only", action="store_true", help="audit all input IDs without assignment")
    args = parser.parse_args()
    out = args.output_root.resolve()
    data = args.data_root.resolve()
    if out == data or data in out.parents:
        parser.error("--output-root must be outside --data-root")
    out.mkdir(parents=True, exist_ok=False)
    with h5py.File(data / H5_PATH, "r") as h5, threadpool_limits(limits=1):
        return run(args, CountSource(h5["matrix"]), out)


if __name__ == "__main__":
    raise SystemExit(main())

