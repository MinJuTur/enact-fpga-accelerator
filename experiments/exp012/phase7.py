"""Re-run the approved representative EXP-012 cases and compare saved evidence."""
import argparse
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from threadpoolctl import threadpool_limits

from .phase4 import Case, run, settings, write_json
from .phase4_report import read
from .phase5 import audit_patch, support_audit
from .validation import digest


KERNEL = {
    "row-b": 231587444, "row-c": 201566240, "direct-32": 62333446,
    "direct-35": 17444148, "direct-55": 70590534, "direct-12": 47951670,
}


def resolve(source, case_id):
    entries = read(source/"scenario-status.json")
    chosen = next(row for row in entries if row["id"] == case_id)
    folder = source if chosen["batch"] == source.name else source/"workers"/chosen["batch"]
    origin = folder/f"case-{case_id}.json"
    return origin, read(origin), read(folder/"input-audit.json")


def batch_cases(previous, batch):
    p4, p5 = (previous/f"exp012-phase{phase}-38ef0939" for phase in (4, 5))
    batches = {
        "row": ("patch_3_2", p4, (("row-b", "007"), ("row-c", "008"))),
        "direct-32": ("patch_3_2", p4, (("direct-32", "015"),)),
        "direct-35": ("patch_3_5", p5, (("direct-35", "009"),)),
        "direct-55": ("patch_5_5", p5, (("direct-55", "022"),)),
        "direct-12": ("patch_1_2", p5, (("direct-12", "035"),)),
        "value": ("patch_3_2", p5, (("value-b", "001"), ("value-c", "002"), ("value-direct", "003"))),
    }
    return batches[batch]


def without_timing(result):
    normalized = result.copy()
    if "key_plan" in normalized:
        normalized["key_plan"] = {k: v for k, v in result["key_plan"].items()
                                  if k != "host_symbolic_plan_elapsed_ns"}
    return normalized


def differences(old, new, path=""):
    if isinstance(old, dict) and isinstance(new, dict):
        answer = []
        for key in sorted(old.keys() | new.keys()):
            where = f"{path}/{key}"
            if key not in old or key not in new:
                answer.append({"field": where, "reason": "missing key"})
            else:
                answer.extend(differences(old[key], new[key], where))
        return answer
    return [] if old == new else [{"field": path, "previous": old, "current": new}]


def compare_case(old, new):
    fields = ("status", "configuration", "input", "validation")
    observed = {key: new[key] for key in fields if key in new}
    expected = {key: old[key] for key in fields if key in old}
    # Phase 5 writes an empty audit for support runs. Both encodings carry no data.
    observed["output_audit"] = new.get("output_audit", {})
    expected["output_audit"] = old.get("output_audit", {})
    observed["result"] = without_timing(new.get("result", {}))
    expected["result"] = without_timing(old["result"])
    return differences(expected, observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--previous-root", type=Path, default=Path("results/tmp"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch", required=True, choices=("row", "direct-32", "direct-35", "direct-55", "direct-12", "value"))
    parser.add_argument("--verify-only", action="store_true", help="Compare saved records without loading data")
    args = parser.parse_args()
    if args.data_root is None and not args.verify_only:
        parser.error("--data-root is required when running a model")
    patch, source, selection = batch_cases(args.previous_root, args.batch)
    rows, originals = [], {}
    for identifier, case_id in selection:
        path, old, audit = resolve(source, case_id)
        if old["status"] != "ok" or not old["validation"]["passed"]:
            raise ValueError(f"Invalid reference {case_id}")
        if identifier in KERNEL and old["result"]["kernel_dram_total_bytes"] != KERNEL[identifier]:
            raise ValueError(f"Original result differs from approved expectation for {identifier}")
        row = old["case"] | {"id": identifier, "group": "7-replay"}
        attributes = {key: value for key, value in row.items() if key != "id"}
        if asdict(settings(Case(**attributes))) != old["configuration"]:
            raise ValueError(f"Configuration differs from {case_id}")
        originals[identifier] = path, old, audit
        rows.append(row)
    run_args = SimpleNamespace(patch=patch, data_root=args.data_root, output=args.output,
                               case_ids=None, groups=["7-replay"], smoke_evidence=None)
    command = ["python", "-B", "-m", "experiments.exp012.phase7", "--data-root", "<human_colorectal>",
               "--previous-root", "<prior-results-root>", "--output", "<fresh-directory>", "--batch", args.batch]
    phase4 = args.previous_root/"exp012-phase4-38ef0939"
    if not args.verify_only:
        with threadpool_limits(limits=1):
            run(run_args, manifest=rows, command=command, input_audit=lambda works: audit_patch(patch, works),
                output_audit=support_audit(phase4) if args.batch == "value" else None)
    current_audit = read(args.output/"input-audit.json")
    rows = []
    for identifier, (path, old, audit) in originals.items():
        new_path = args.output/f"case-{identifier}.json"
        new = read(new_path)
        diffs = compare_case(old, new)
        shared_audit = {field: current_audit[field] for field in audit if field in current_audit}
        diffs.extend(differences(audit, shared_audit, "/input-audit"))
        if "output_audit" in old and not old["output_audit"] and "output_audit" not in new:
            encoding_note = "Previous empty output_audit object, current field absent"
        else:
            encoding_note = None
        if args.batch == "value" and any(new.get("validation", {}).get(key) != expected for key, expected in
                (("output_nnz", 3836572), ("value_mismatches", 0), ("overflow_mismatches", 0), ("output_overflow_count", 0))):
            diffs.append({"field": "/validation", "reason": "Full value expectation failed"})
        rows.append(dict(id=identifier, patch=patch, original=path.as_posix(), original_sha256=digest(path),
                         current=new_path.as_posix(), current_sha256=digest(new_path), passed=not diffs,
                         differences=diffs, optional_field_encoding_note=encoding_note,
                         kernel_dram_bytes=new.get("result", {}).get("kernel_dram_total_bytes"),
                         csr_hashes=new.get("validation", {}).get("sha256")))
    report = dict(passed=all(row["passed"] for row in rows), rows=rows,
                  excluded_from_decisive_comparison=["host timing/RSS", "schedule/plan/oracle reuse flags"])
    write_json(args.output/("comparison-verified.json" if args.verify_only else "comparison.json"), report)
    print(args.batch, "PASS" if report["passed"] else "FAIL", len(rows), flush=True)
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
