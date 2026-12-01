"""Execute the approved EXP-012 development-patch matrix."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from .phase4 import Case, run
from .validation import array_hash, digest, independent_csr


BASELINE = Path(__file__).resolve().parents[2] / "results/exp011/all"
DEVELOPMENT = ("patch_3_2", "patch_3_5", "patch_5_5", "patch_1_2")


def selection():
    path = BASELINE/"selection.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    if set(record["development"]) != set(DEVELOPMENT) or set(DEVELOPMENT) & set(record["evaluation"]):
        raise ValueError("EXP-011 development set differs from Phase 5 approval")
    return digest(path)


def manifest():
    index = 0
    for patch in DEVELOPMENT:
        if patch == "patch_3_2":
            cases = [Case("5-value", "temp", arithmetic="value"),
                     Case("5-value", "fifo", arithmetic="value"),
                     Case("5-value", "direct", "cell_cached", arithmetic="value")]
        else:
            cases = [Case("5-core", model, order, budget) for budget in (64, 512)
                     for model, order in (("temp", "row"), ("fifo", "row"), ("temp", "tile32"),
                                          ("temp", "tile64"), ("temp", "cell_cached"), ("direct", "cell_cached"))]
            cases.append(Case("5-core", "direct", "cell", 64))
        for case in cases:
            index += 1
            yield dict(id=f"{index:03}", patch=patch, **asdict(case))


def audit_patch(patch, works):
    work = works["all"]
    degree = np.bincount(work.bins, minlength=work.counts.shape[0])
    bins = dict(linked_bins=int(np.count_nonzero(degree)),
                shared_bins=int(np.count_nonzero(degree > 1)))
    expected = pd.read_csv(BASELINE/"patch_metrics.csv").set_index(["patch", "gene_mode"]).loc[patch, "full"]
    if any(expected[key] != value for key, value in bins.items()):
        raise ValueError("Linked/shared bin counts differ from EXP-011")
    return dict(selection_sha256=selection(), bin_sharing=bins | {
                    "shared_fraction_linked": bins["shared_bins"]/bins["linked_bins"]},
                identities={scope: item.identities for scope, item in works.items()})


def compare_support(actual, expected, shape):
    # Compare canonical CSR patterns by row and column, regardless of value dtype.
    from scipy.sparse import csr_matrix

    def mask(csr):
        return csr_matrix((np.ones(len(csr["indices"]), dtype=bool), csr["indices"], csr["indptr"]), shape=shape)

    observed, baseline = mask(actual), mask(expected)
    shared = observed.multiply(baseline).nnz
    return dict(float64_nnz=baseline.nnz, quantized_nnz=observed.nnz,
                lost_float64_keys=baseline.nnz-shared, added_quantized_keys=observed.nnz-shared)


def support_audit(phase4):
    baseline = None

    def compare(case, work, order, actual):
        nonlocal baseline
        if case.arithmetic != "value":
            return {}
        if baseline is None:
            baseline, _ = independent_csr(work, order, "F18", "support")
        audit = compare_support(actual, baseline, (work.cell_count, work.counts.shape[1]))
        old_id = {"temp": "007", "fifo": "008", "direct": "015"}[case.model]
        status = json.loads((phase4/"scenario-status.json").read_text(encoding="utf-8"))
        selected = next(item for item in status if item["id"] == old_id)
        folder = phase4 if selected["batch"] == phase4.name else phase4/"workers"/selected["batch"]
        prior_path = folder/f"case-{old_id}.json"
        prior = json.loads(prior_path.read_text(encoding="utf-8"))
        hashes = {key: array_hash(baseline[key], dtype) for key, dtype in (("indptr", "<u8"), ("indices", "<u4"))}
        if not prior["validation"]["passed"] or hashes != prior["validation"]["sha256"]:
            raise ValueError("Float64 support does not reproduce archived Phase 4 CSR")
        return audit | dict(phase4_case=old_id, phase4_case_sha256=digest(prior_path),
                            float64_sha256=hashes, phase4_support_match=True)

    return compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--phase4", type=Path, required=True)
    parser.add_argument("--patch", choices=DEVELOPMENT, required=True)
    parser.add_argument("--budget", choices=(64, 512), type=int)
    args = parser.parse_args()
    selection()
    if args.patch == "patch_3_2" and args.budget == 512:
        parser.error("Full value supplement is only specified at 64 KiB")
    rows = [{k: v for k, v in row.items() if k != "patch"} for row in manifest()
            if row["patch"] == args.patch and (args.budget is None or row["budget"] == args.budget)]
    args.groups = sorted({row["group"] for row in rows})
    args.case_ids = args.smoke_evidence = None
    command = ["python", "-B", "-m", "experiments.exp012.phase5", "--data-root", "<human_colorectal>",
               "--output", "<fresh-directory>", "--phase4", "<phase4-directory>", "--patch", args.patch]
    if args.budget is not None:
        command += ["--budget", str(args.budget)]
    with threadpool_limits(limits=1):
        return run(args, manifest=rows, command=command, input_audit=lambda works: audit_patch(args.patch, works),
                   output_audit=support_audit(args.phase4))


if __name__ == "__main__":
    raise SystemExit(main())
