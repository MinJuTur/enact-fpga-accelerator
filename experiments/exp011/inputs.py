"""Inventory and audit patch IDs without computing assignment workloads."""
from collections import defaultdict
import csv
import re

import numpy as np
import pandas as pd
import shapely

from experiments.exp010.validation import fingerprint

ROLE_DIRS = {
    "bins": "bins_gdf",
    "cells": "cells_gdf",
    "reference": "weighted_by_area/bin_to_cell_assign",
    "lookup": "weighted_by_area/cell_ix_lookup",
}
REQUIRED = {
    "bins": {"index", "geometry", "array_row", "array_col",
             "pxl_row_in_fullres", "pxl_col_in_fullres", "patch_id"},
    "cells": {"id", "geometry", "cell_x", "cell_y", "patch_id"},
    "lookup": {"id", "num_unique_bins", "num_shared_bins", "chunk_name"},
}
EXPECTED_PATCHES = {f"patch_{r}_{c}" for r in range(7) for c in range(6)}


def inventory(root, source):
    by_role = {}
    unexpected = {}
    for role, folder in ROLE_DIRS.items():
        files = sorted(p for p in (root / "paper_results/chunks" / folder).iterdir()
                       if p.is_file())
        by_role[role] = {
            p.stem: p for p in files
            if re.fullmatch(r"patch_(0|[1-9][0-9]*)_(0|[1-9][0-9]*)\.csv", p.name)
        }
        unexpected[role] = len(files) - len(by_role[role])

    patches = sorted(EXPECTED_PATCHES.union(*(set(files) for files in by_role.values())))
    rows, paths, reference_features = [], {}, {}
    for patch in patches:
        paths[patch] = {role: files[patch] for role, files in by_role.items() if patch in files}
        missing = sorted(set(ROLE_DIRS) - paths[patch].keys())
        issues = [f"missing:{role}" for role in missing]
        if patch not in EXPECTED_PATCHES:
            issues.append("unexpected_patch_id")
        row = {"patch": patch}
        for role in ROLE_DIRS:
            path = paths[patch].get(role)
            row[f"{role}_bytes"] = path.stat().st_size if path else None
            if path is None:
                continue
            with path.open(encoding="utf-8-sig", newline="") as stream:
                header = next(csv.reader(stream), [])
            if not header or len(set(header)) != len(header):
                issues.append(f"invalid_header:{role}")
                continue
            if role == "reference":
                features = pd.Index(header[1:])
                reference_features[patch] = features
                if (len(features) == 0 or (features == "").any()
                        or set(features) & set(source.names[source.names.duplicated(keep=False)])
                        or not features.isin(source.names).all()):
                    issues.append("invalid_reference_mapping")
            elif not REQUIRED[role].issubset(header):
                issues.append(f"missing_columns:{role}")
        features = reference_features.get(patch)
        row["reference_features"] = len(features) if features is not None else None
        row["issues"] = ";".join(issues)
        rows.append(row)

    anchor = reference_features.get("patch_3_2", pd.Index([]))
    for row in rows:
        features = reference_features.get(row["patch"])
        row["reference_set_matches_patch_3_2"] = (
            set(features) == set(anchor) if features is not None else None
        )
        row["reference_order_matches_patch_3_2"] = (
            features.equals(anchor) if features is not None else None
        )
    return rows, paths, reference_features, unexpected


def id_column(path, field):
    ids = pd.Index(pd.read_csv(path, usecols=[field], dtype={field: str})[field])
    if ids.hasnans or not ids.is_unique:
        raise ValueError(f"missing or duplicate {field}")
    return ids


def row_index(path):
    index = pd.Index(pd.read_csv(path, usecols=[0], dtype=str).iloc[:, 0])
    if index.hasnans or not index.is_unique:
        raise ValueError("Missing or duplicate reference row index")
    return index


def duplicate_details(paths, role, repeated):
    """Read coordinates and geometry only for IDs observed in multiple files."""
    field, coordinates = (
        ("index", ["array_row", "array_col", "pxl_row_in_fullres", "pxl_col_in_fullres"])
        if role == "bins" else ("id", ["cell_x", "cell_y"])
    )
    by_patch = defaultdict(set)
    for key, patches in repeated.items():
        for patch in patches:
            by_patch[patch].add(key)

    first = {}
    coordinate_conflicts, geometry_conflicts = set(), set()
    for patch, keys in sorted(by_patch.items()):
        for frame in pd.read_csv(paths[patch][role], usecols=[field, *coordinates, "geometry"],
                                 dtype={field: str}, chunksize=50_000):
            rows = frame.loc[frame[field].isin(keys), [field, *coordinates, "geometry"]]
            for key, *values, wkt in rows.itertuples(index=False, name=None):
                if not np.isfinite(values).all() or pd.isna(wkt):
                    raise ValueError(f"missing boundary coordinates or geometry in {patch}")
                previous_values, previous_wkt = first.setdefault(key, (values, wkt))
                if values != previous_values:
                    coordinate_conflicts.add(key)
                if wkt != previous_wkt and not shapely.equals(
                        shapely.from_wkt(wkt), shapely.from_wkt(previous_wkt)):
                    geometry_conflicts.add(key)
    return {
        "repeated_ids": len(repeated),
        "extra_occurrences": sum(len(patches) - 1 for patches in repeated.values()),
        "coordinate_conflict_ids": len(coordinate_conflicts),
        "geometry_conflict_ids": len(geometry_conflicts),
        "patches_with_repeated_ids": sorted(by_patch),
    }


def audit_boundaries(source, manifest, paths):
    patch_names = [row["patch"] for row in manifest]
    first_bin_patch = np.full(len(source.barcodes), -1, dtype=np.int32)
    first_cell_patch = {}
    repeated_bins, repeated_cells = {}, {}
    for number, row in enumerate(manifest):
        patch = row["patch"]
        if row["issues"]:
            continue
        files = paths[patch]
        try:
            bins = id_column(files["bins"], "index")
            cells = id_column(files["cells"], "id")
            lookup = id_column(files["lookup"], "id")
            lookup_index = row_index(files["lookup"])
            reference_index = row_index(files["reference"])
            row.update(bin_rows=len(bins), cell_rows=len(cells), lookup_rows=len(lookup),
                       reference_rows=len(reference_index))
            if not lookup.isin(cells).all():
                raise ValueError("lookup IDs absent from patch geometry")
            if not lookup_index.difference(reference_index).empty or not reference_index.difference(lookup_index).empty:
                raise ValueError("Reference and lookup row index sets differ")
            row["geometry_cells_absent_from_lookup"] = len(cells) - len(lookup)
            positions = source.positions(bins)
            previous = first_bin_patch[positions]
            for key, prior in zip(bins[previous >= 0], previous[previous >= 0]):
                repeated_bins.setdefault(key, {patch_names[prior]}).add(patch)
            first_bin_patch[positions[previous < 0]] = number
            for key in cells:
                prior = first_cell_patch.setdefault(key, patch)
                if prior != patch:
                    repeated_cells.setdefault(key, {prior}).add(patch)
            row.update({f"{role}_sha256": digest for role, digest in fingerprint(files).items()})
        except ValueError as exc:
            row["issues"] = str(exc)

    return {
        "patches_audited": sum(not row["issues"] for row in manifest),
        "patch_bin_rows": sum(row.get("bin_rows", 0) for row in manifest),
        "patch_cell_rows": sum(row.get("cell_rows", 0) for row in manifest),
        "patch_lookup_rows": sum(row.get("lookup_rows", 0) for row in manifest),
        "patch_reference_rows": sum(row.get("reference_rows", 0) for row in manifest),
        "geometry_cell_rows_absent_from_lookup": sum(
            row.get("geometry_cells_absent_from_lookup", 0) for row in manifest
        ),
        "distinct_h5_barcode_positions_in_patches": int(np.count_nonzero(first_bin_patch >= 0)),
        "h5_barcode_count": len(source.barcodes),
        "distinct_cell_id_strings": len(first_cell_patch),
        "bins": duplicate_details(paths, "bins", repeated_bins),
        "cells": duplicate_details(paths, "cells", repeated_cells),
    }

