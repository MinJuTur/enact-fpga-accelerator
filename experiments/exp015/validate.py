"""Validate the EXP-015 Host paths on the single frozen development patch."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import assign
from experiments.exp010.validation import ATOL, differences, independent_output
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.run import provenance
from experiments.exp012.validation import (
    compare_exp011, digest, identity_hash, independent_csr, input_signatures,
    patch_inputs, validate_csr,
)
from experiments.exp012.workload import read_geometry
from experiments.exp013.model import baseline_config
from experiments.exp014 import compressed, wire
from experiments.exp014.phase3 import equal_packet
from experiments.exp014.phase4 import csv_read, json_read
from experiments.exp014.phase4_models import partition
from .host import aggregate_cpu, encode_fpga, prepare_patch

ROOT = Path(__file__).resolve().parents[2]
PATCH = "patch_3_2"
RESULTS = ROOT / "results/exp014"
CSR_FIELDS = ("indptr", "indices", "values", "overflow")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare_cpu(actual, expected):
    expected.sort_indices()
    actual.check_format(full_check=True)
    same_structure = (actual.shape == expected.shape and
                      np.array_equal(actual.indptr, expected.indptr) and
                      np.array_equal(actual.indices, expected.indices))
    require(actual.has_canonical_format and actual.dtype == np.float64 and
            not np.any(actual.data == 0) and np.isfinite(actual.data).all(),
            "Invalid CPU canonical CSR")
    delta = (actual - expected).tocsr() if actual.shape == expected.shape else None
    return dict(
        shape=list(actual.shape), nnz=actual.nnz, structure_equal=same_structure,
        bitwise_equal=same_structure and
        np.array_equal(actual.data.view(np.uint64), expected.data.view(np.uint64)),
        max_abs_error=float(np.max(np.abs(delta.data), initial=0)) if delta is not None else None,
        unequal_values=int(delta.count_nonzero()) if delta is not None else None,
    )


def validate(data_root, report, patch=PATCH):
    handoff = json_read(RESULTS / "final/handoff.json")
    require(handoff["schema_version"] == 1, "Unsupported handoff schema")
    for name, expected in handoff["sources"].items():
        observed = sha256((ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        require(observed == expected, f"Archived source hash mismatch: {name}")
    old = json_read(RESULTS / "phase4/validation.json")[patch]["inputs"]
    fingerprints = patch_inputs(data_root, patch)
    require(fingerprints["sha256"] == old["fingerprints"]["sha256"], "Input fingerprint drift")
    prepared = prepare_patch(data_root, patch)
    encoded = encode_fpga(prepared)
    work = replace(prepared.work, identities=dict(
        bin_ids=identity_hash(prepared.bin_ids), cell_ids=identity_hash(prepared.cell_ids),
        feature_position_id_name=identity_hash(zip(range(len(prepared.feature_ids)),
                                                  prepared.feature_ids, prepared.feature_names)),
    ))
    signatures = input_signatures(work, encoded.order)
    require(signatures == old["signatures"], "Canonical input, edges or B3 schedule drift")
    metrics = compare_exp011(work, patch, "all", signatures)
    report["input"] = dict(fingerprints=fingerprints, signatures=signatures, metrics=metrics)

    paths = {role: data_root / "paper_results/chunks" / ROLE_DIRS[role] / f"{patch}.csv"
             for role in ("bins", "cells")}
    bins, cells = read_geometry(paths)
    legacy = assign("C", bins, cells, work.counts, {}, inspect_areas=False)
    actual_cpu = aggregate_cpu(prepared)
    report["cpu"] = compare_cpu(actual_cpu, legacy.matrix)
    require(report["cpu"]["bitwise_equal"], "CPU output differs from Assignment C")
    require(report["cpu"]["nnz"] == metrics["expected_float64_output_nnz"],
            "CPU output nnz differs from EXP-011")
    del legacy
    independent = differences(actual_cpu, independent_output(bins, cells, work.counts))
    report["cpu"]["independent_output"] = dict(atol=ATOL, **independent)
    require(independent["errors_above_atol"] == 0, "CPU output differs from EXP-010 oracle")
    del bins, cells

    rows = [row for row in csv_read(RESULTS / "final/system-inputs.csv")
            if row["patch"] == patch and row["primary"] == "True"]
    require({(r["budget_kib"], r["memory"], r["format"], r["route"], r["arithmetic"])
             for r in rows} == {("64", "M1", "C3", "B", "F18_value_candidate"),
                                ("512", "M1", "C3", "B", "F18_value_candidate")}
            and len(rows) == 2, "Unexpected baseline conditions")
    packet_ref, = (r for r in csv_read(RESULTS / "phase4/packets.csv")
                   if (r["patch"], r["precision"], r["format"]) == (patch, "F18", "C3"))
    expected_hashes = {k: rows[0][f"csr_{k}_sha256"] for k in CSR_FIELDS}
    actual_size = len(encoded.data)
    actual_hash = sha256(encoded.data).hexdigest()
    fallback = encoded.selected != compressed.FORMATS["C3"]
    report["packet"] = dict(expected_bytes=int(packet_ref["packet_bytes"]), bytes=actual_size,
                            expected_sha256=packet_ref["sha256"], sha256=actual_hash, fallback=fallback,
                            budget_kib=[64, 512], independent_packets=1,
                            archived_csr_evidence=rows[0]["csr_evidence"])
    require(not fallback and all(
        actual_size == int(r["packet_bytes"]) == int(packet_ref["packet_bytes"]) and
        actual_hash == r["packet_sha256"] == packet_ref["sha256"] and
        all(r[f"csr_{k}_sha256"] == expected_hashes[k] for k in CSR_FIELDS) for r in rows),
        "C3 packet or archived baseline fields differ")
    decoded = compressed.decode(encoded.data, 64)
    require(equal_packet(decoded, wire.prepare(work, encoded.order, 18)), "Round trip mismatch")
    active = wire.audit(work, encoded.order, decoded)
    require(all(active == int(r["active_contributions"]) for r in rows), "Contribution count mismatch")
    report["packet"].update(round_trip_pass=True, independent_wire_audit_pass=True,
                            active_contributions=active, missing_or_duplicate_contributions=0)

    oracle = independent_csr(work, encoded.order, "F18", "value")
    result = wire.decoded_csr(decoded)
    check = validate_csr(work, encoded.order, baseline_config(partition(64, "M1"), "value"),
                         result, reference=oracle)
    report["csr"] = dict(expected_sha256=expected_hashes, observed=check,
                         evidence="direct_decoded_oracle")
    require(check["passed"] and check["sha256"] == expected_hashes and
            active == check["reference_statistics"]["active_contributions"],
            "Direct F18 CSR differs from oracle or archived hashes")
    return actual_cpu, result, prepared.feature_names, prepared.cell_ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the JSON report")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output / "patch_3_2.json"
    report = dict(patch=PATCH, passed=False, command=[
        "python", "-B", "-m", "experiments.exp015.validate",
        "--data-root", "<human_colorectal>", "--output", "<new-directory>",
    ])
    try:
        with threadpool_limits(limits=1):
            report["provenance"] = provenance()
            report["sources"] = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
            report["handoff_sha256"] = digest(RESULTS / "final/handoff.json")
            report["system_inputs_sha256"] = digest(RESULTS / "final/system-inputs.csv")
            validate(args.data_root, report)
            report["passed"] = True
    except (ValueError, OSError) as error:
        # OS errors can include private data paths.
        report["error"] = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise SystemExit(f"FAIL {PATCH}: {report['error']} ({output})") from None
    finally:
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    print(f"PASS {PATCH}: archived inputs, bitwise CPU, C3 packet and direct F18 CSR ({output})")


if __name__ == "__main__":
    main()

