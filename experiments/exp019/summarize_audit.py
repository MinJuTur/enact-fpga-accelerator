"""Build compact Phase 1-A tables and verify the representative replay."""
import argparse
import csv
import json
from pathlib import Path

from .input_audit import PATCHES, write_json


REPORTED = {
    "patch_3_2": {"reference_cells": 11840, "count_max": 236, "unit_upper_bound": 1218,
                  "x_nnz": 6791791, "edges": 169733, "contributions_all": 4402740,
                  "keys_all": 3837945, "f16_zero_edges": 126, "f16_zero_keys": 3232},
    "patch_1_4": {"contributions_all": 3182467, "keys_all": 2772511,
                  "count_max": 439, "unit_upper_bound": 2024},
    "patch_1_1": {"contributions_all": 10138418, "keys_all": 8560904},
}
SCOPES = {
    "reference_cells": "ENACT lookup rows",
    "x_nnz": "Full X, all patch bins and 18085 feature ordinals",
    "keys_all": "All touched keys, including zero-only quantized keys",
    "contributions_all": "All retained edges; includes q=0 records",
    "f16_zero_keys": "Keys whose F16 integer sum is zero",
    "f16_zero_edges": "All q=0 edges; audit assumes ties to even",
    "unit_upper_bound": "Integer W@X with all retained edge weights set to one",
}


def flatten(mapping, prefix=""):
    result = {}
    for key, value in mapping.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            result.update(flatten(value, name + "."))
        else:
            result[name] = value
    return result


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def deterministic(audit):
    return {key: value for key, value in audit.items()
            if key not in {"wall_seconds", "process_peak_working_set_bytes"}}


def historical_rows(patch, data, condition):
    measured = condition | {
        "reference_cells": data["cell_count_reference"], "count_max": data["count_max"],
        "x_nnz": data["x_nnz"], "f16_zero_edges": condition["quantization"]["16"]["zero_edges"],
        "f16_zero_keys": condition["quantization"]["16"]["zero_keys"],
    }
    for metric, reported in REPORTED[patch].items():
        actual = measured[metric]
        yield {"patch": patch, "condition": "G1-D1", "metric": metric, "reported": reported,
               "measured": actual, "delta": actual - reported,
               "status": "일치" if actual == reported else "불일치",
               "scope": SCOPES.get(metric, "G1-D1 input")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--representative-replay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audits = {patch: read_json(args.runs / patch / "audit.json") for patch in PATCHES}
    replay = read_json(args.representative_replay)
    if deterministic(audits["patch_3_2"]) != deterministic(replay):
        raise ValueError("Representative replay differs in deterministic audit fields")
    args.output.mkdir(parents=True, exist_ok=False)
    rows, pairs, historical, manifests, fingerprints = [], [], [], {}, {}
    for patch, audit in audits.items():
        data = audit["input"]
        historical.extend(historical_rows(patch, data, audit["conditions"]["G1-D1"]))
        signatures = {}
        for rule, condition in audit["conditions"].items():
            rows.append({"patch": patch, "rule": rule} | flatten({
                key: value for key, value in condition.items() if not key.startswith("stream_")}))
            signatures[rule] = {
                key: value for key, value in condition.items()
                if key.startswith("stream_") or key.endswith(("sha256", "_csr"))
            } | {f"f{f}_sum_csr": q["sum_csr"] for f, q in condition["quantization"].items()}
        for pair, comparison in audit["pairs"].items():
            pairs.append({"patch": patch, "pair": pair} | flatten(comparison))
        manifests[patch] = read_json(args.runs / patch / "manifest.json") | {
            "patch_audit_wall_seconds": audit["wall_seconds"],
            "process_peak_working_set_bytes": audit["process_peak_working_set_bytes"],
        }
        fingerprints[patch] = {"input": data, "geometry": audit["geometry"], "conditions": signatures}
    write_csv(args.output / "conditions.csv", rows)
    write_csv(args.output / "pairwise.csv", pairs)
    write_csv(args.output / "historical-comparison.csv", historical)
    write_json(args.output / "fingerprints.json", fingerprints)
    write_json(args.output / "manifest.json", {"runs": manifests, "representative_replay": True})


if __name__ == "__main__":
    main()
