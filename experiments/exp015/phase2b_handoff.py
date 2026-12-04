"""Assemble development-only EXP-015 Host observations for the Phase 3 model."""
import argparse
from pathlib import Path
from statistics import median

from experiments.exp010.run import write_csv
from experiments.exp012.validation import digest
from experiments.exp014.phase4 import csv_read, json_read

from .benchmark import DEVELOPMENT, json_file
from .prepared_benchmark import budget_stats
from .validate import RESULTS, require


def checked_timings(folder, mode, count):
    rows = csv_read(folder / "timings.csv")
    stages = csv_read(folder / "stages.csv")
    observations = [r for r in rows if r["mode"] == mode]
    require(len(observations) == count * 3, f"Missing {mode} observations")
    seen = set()
    for row in rows:
        key = tuple(row[k] for k in ("mode", "block", "path"))
        require(key not in seen, f"Duplicate {mode} key")
        seen.add(key)
        selected = [s for s in stages if tuple(s[k] for k in ("mode", "block", "path")) == key]
        summed = sum(int(s["ns"]) for s in selected)
        require(len({s["stage"] for s in selected}) == len(selected)
                and summed == int(row["stage_sum_ns"])
                and int(row["wall_ns"]) - summed == int(row["unattributed_ns"]) >= 0,
                f"Invalid {mode} stage accounting")
    return observations, stages


def stage_stats(stages, mode, paths, common_names):
    stats = {}
    blocks = {}
    for row in stages:
        if row["mode"] == mode:
            path, stage = row["path"], row["stage"]
            stats.setdefault((path, stage), []).append(int(row["ns"]))
            if stage in common_names:
                key = (path, row["block"])
                blocks[key] = blocks.get(key, 0) + int(row["ns"])
    totals = {path: median(v for (source, _), v in blocks.items() if source == path)
              for path in paths if any(source == path for source, _ in blocks)}
    return stats, totals


def assemble(root):
    ledger_path = RESULTS / "final/system-inputs.csv"
    keys = {(r["patch"], int(r["budget_kib"]), r["format"], r["memory"]): r
            for r in csv_read(ledger_path) if r["split"] == "development" and r["route"] == "B"}
    require({patch for patch, _, _, _ in keys} == set(DEVELOPMENT), "Development split drift")
    results, rows, stage_rows, repeat_rows, device_rows = {}, [], [], [], []
    full_source_baseline = None
    dependency_baseline = None
    for patch in DEVELOPMENT:
        full, prepared, encoder = (root / path / patch for path in ("full", "prepared", "encoder"))
        manifest = json_read(full / "manifest.json")
        pmanifest = json_read(prepared / "manifest.json")
        proof = json_read(full / "validation.json")
        diag = json_read(prepared / "diagnostics.json")
        enc = json_read(encoder / "encoder-summary.json")
        require(manifest["patch"] == pmanifest["patch"] == enc["patch"] == patch
                and manifest["system_inputs_sha256"] == digest(ledger_path)
                and pmanifest["full_manifest_sha256"] == digest(full / "manifest.json")
                and pmanifest["full_validation_sha256"] == digest(full / "validation.json")
                and manifest["csv_repeats"] == 0 and proof["csr"]["observed"]["passed"]
                and diag["prepared_input_unchanged"] and diag["adapter"]["same_structure"]
                and enc["input"]["sha256"] == proof["input"]["fingerprints"]["sha256"],
                f"Invalid source or validation for {patch}")
        timing_sources = {k: v for k, v in manifest["sources"].items()
                          if k in ("benchmark.py", "host.py", "output_wire.py", "validate.py")}
        dependencies = {k: v["working_tree_sha256"]
                        for k, v in manifest["env"]["source_hashes"].items()}
        if full_source_baseline is None:
            full_source_baseline = timing_sources
            dependency_baseline = dependencies
        require(timing_sources == full_source_baseline and dependencies == dependency_baseline,
                "Mixed full-path timing code")
        require(all(manifest["env"][k] == pmanifest["env"][k] == enc["env"][k]
                    for k in ("python", "packages", "threads", "thread_environment")),
                "Inconsistent measurement environment")
        require(all(t["num_threads"] == 1 for t in manifest["env"]["threads"]),
                "Thread limit drift")
        full_n = manifest["repeats"]
        paired_n = pmanifest["repeats"]
        require(full_n >= 3 and paired_n >= 5 and len(proof["repeated_checks"]) == 3 * (full_n+1)
                and all(r["passed"] for r in proof["repeated_checks"]), "Incomplete repeat validation")
        full_runs, full_stages = checked_timings(full, "core", full_n)
        prep_runs, prep_stages = checked_timings(prepared, "prepared", paired_n)
        for scenario, folder, runs in (("full_files", full, full_runs),
                                       ("shared_prepared", prepared, prep_runs)):
            repeat_rows.extend(dict(patch=patch, scenario=scenario, block=int(r["block"]),
                                    path=r["path"], position=int(r["position"]),
                                    wall_ns=int(r["wall_ns"]), stages_ns=int(r["stage_sum_ns"]),
                                    unattributed_ns=int(r["unattributed_ns"]),
                                    host_prep_ns=r.get("prep_ns", ""), host_post_ns=r.get("post_ns", ""))
                               for r in runs)
            stage_rows.extend(dict(patch=patch, scenario=scenario, **r)
                              for r in csv_read(folder / "summary.csv"))
        by_block = {(int(r["block"]), r["path"]): r for r in full_runs}
        budget = []
        for i in range(1, full_n + 1):
            a, b, f = (by_block[i, k] for k in ("A", "B", "FPGA_host"))
            budget.append(int(b["wall_ns"]) - int(f["prep_ns"]) - int(f["post_ns"]))
        full_limits = json_read(full / "break-even.json")
        require(budget == full_limits["blocked_difference_ns"], "Full-path budget drift")
        pairs = csv_read(prepared / "paired.csv")
        require([int(r["block"]) for r in pairs] == list(range(1, paired_n+1)), "Prepared pair drift")
        pby = {(int(r["block"]), r["path"]): int(r["wall_ns"]) for r in prep_runs}
        pairs_budgets = []
        for r in pairs:
            block = int(r["block"])
            cpu, pre, post = (pby[block, k] for k in ("cpu", "fpga_prep", "fpga_post"))
            require([cpu, pre, post] == [int(r[k]) for k in (
                "cpu_ns", "fpga_prep_ns", "fpga_post_ns")] and cpu-pre-post == int(r["budget_ns"]),
                "Prepared budget drift")
            pairs_budgets.append(cpu-pre-post)
        prepared_limits = json_read(prepared / "break-even.json")
        require(budget_stats(pairs_budgets) == prepared_limits["observed"], "Prepared summary drift")

        common_names = set(diag["common"]["stages_ns"])
        statistics, common = stage_stats(full_stages, "core", ("A", "B", "FPGA_host"), common_names)
        prepared_stats, _ = stage_stats(prep_stages, "prepared", (), set())
        unit = keys[patch, 64, "C3", "M1"]
        bins, features = proof["input"]["signatures"]["shape"]
        cells = proof["output_codec"]["shape"][0]
        med_full = {name: median(int(r[field]) for r in full_runs if r["path"] == path)
                    for name, path, field in (
                        ("cpu_a_ns", "A", "wall_ns"), ("cpu_b_ns", "B", "wall_ns"),
                        ("fpga_prep_ns", "FPGA_host", "prep_ns"),
                        ("fpga_post_ns", "FPGA_host", "post_ns"),
                        ("fpga_host_sum_ns", "FPGA_host", "wall_ns"))}
        encoder_rows = [r for r in csv_read(encoder / "encoder-timings.csv") if r["warmup"] == "False"]
        grouped = {(int(r["repeat"]), r["format"]): r for r in encoder_rows}
        enc_n = enc["stats"]["C3"]["n"]
        require(len(grouped) == len(encoder_rows) == enc_n * 2, "Incomplete encoder repeats")
        deltas = [int(grouped[i, "C3"]["ns"]) - int(grouped[i, "B0"]["ns"]) for i in range(1, enc_n+1)]
        b0 = keys[patch, 64, "B0", "M0"]
        for row in encoder_rows:
            ref = b0 if row["format"] == "B0" else unit
            require(row["sha256"] == ref["packet_sha256"] and row["bytes"] == ref["packet_bytes"],
                    "Encoder packet evidence differs from system inputs")
        byte_gain = int(b0["h2d_bytes"]) - int(unit["h2d_bytes"])
        encode_delta = median(deltas)
        encode_components = enc["stats"]["C3"]["median_ns"] - enc["stats"]["B0"]["median_ns"]
        def bandwidth(delta):
            return byte_gain / delta if delta > 0 else None
        rows.append(dict(
            patch=patch, split="development", host_observation_id=f"phase2b/{patch}",
            bins=bins, cells=cells, features=features, edges=proof["input"]["metrics"]["input_metrics"]["edges"],
            raw_contributions=int(unit["raw_contributions"]),
            active_contributions=int(unit["active_contributions"]),
            unity_contributions=int(unit["active_unity_contributions"]),
            nonunity_contributions=int(unit["active_nonunity_contributions"]),
            output_nnz=int(unit["output_nnz"]), output_csr_bytes=int(unit["output_csr_bytes"]),
            full_n=full_n, prepared_n=paired_n, **med_full,
            common_a_stages_ns=common["A"], common_b_stages_ns=common["B"],
            common_fpga_stages_ns=common["FPGA_host"], prepared_common_once_ns=diag["common"]["wall_ns"],
            **{f"cpu_{stage}_ns": median(statistics["B", stage])
               for stage in ("w_build", "spmm", "canonical_output")},
            **{f"fpga_{stage}_ns": median(statistics["FPGA_host", stage])
               for stage in ("schedule", "linked_x", "quantization", "packet_encode")},
            **{f"prepared_{k}": v for k, v in prepared_limits["medians_ns"].items()},
            prepared_fpga_quantization_ns=median(prepared_stats["fpga_prep", "quantization"]),
            full_budget_block_median_ns=full_limits["median_blocked_difference_ns"],
            full_budget_component_median_ns=full_limits["difference_of_component_medians_ns"],
            prepared_budget_pair_median_ns=prepared_limits["observed"]["median_ns"],
            prepared_budget_component_median_ns=prepared_limits["difference_of_component_medians_ns"],
            b0_encode_ns=enc["stats"]["B0"]["median_ns"], c3_encode_ns=enc["stats"]["C3"]["median_ns"],
            c3_encode_pair_delta_ns=encode_delta, c3_encode_component_delta_ns=encode_components,
            h2d_gain_bytes=byte_gain, h2d_max_gbs_paired=bandwidth(encode_delta),
            h2d_max_gbs_components=bandwidth(encode_components), validation_pass=True,
            archived_csr_evidence=unit["csr_evidence"], measured_csr_evidence=proof["csr"]["evidence"],
        ))
        for budget_kib in (64, 512):
            r = keys[patch, budget_kib, "C3", "M1"]
            total_base = keys[patch, budget_kib, "B0", "M0"]
            same_base = keys[patch, budget_kib, "B0", "M1"]
            device_rows.append(dict(
                patch=patch, split="development", budget_kib=budget_kib, format="C3", route="B",
                memory="M1", arithmetic=r["arithmetic"], host_observation_id=f"phase2b/{patch}",
                output_csr_bytes=int(r["output_csr_bytes"]), h2d_bytes=int(r["h2d_bytes"]),
                kernel_logical_bytes=int(r["kernel_bytes"]), b0_m0_kernel_logical_bytes=int(total_base["kernel_bytes"]),
                b0_m1_kernel_logical_bytes=int(same_base["kernel_bytes"]),
                logical_gain_total_bytes=int(total_base["kernel_bytes"])-int(r["kernel_bytes"]),
                logical_gain_same_partition_bytes=int(same_base["kernel_bytes"])-int(r["kernel_bytes"]),
            ))
        artifacts = {subdir: {f.name: digest(f) for f in sorted(folder.glob("*"))
                              if f.is_file() and f.suffix in (".csv", ".json")}
                     for subdir, folder in (("full", full), ("prepared", prepared), ("encoder", encoder))}
        results[patch] = dict(
            full_budget=dict(observed=budget_stats(budget), blocked_difference_ns=budget,
                             difference_of_component_medians_ns=full_limits["difference_of_component_medians_ns"]),
            prepared_budget=prepared_limits, paired_encode_delta_ns=deltas,
            encode_delta_statistics=budget_stats(deltas), fingerprints=proof["input"]["fingerprints"],
            actual_csr_hashes=proof["csr"]["observed"]["sha256"], artifacts=artifacts,
        )
    write_csv(root / "host-summary.csv", rows)
    write_csv(root / "host-repeats.csv", repeat_rows)
    write_csv(root / "host-stage-summary.csv", stage_rows)
    write_csv(root / "device-join.csv", device_rows)
    json_file(root / "host-handoff.json", dict(
        schema=1, time_unit="ns", bandwidth_unit="decimal GB/s", patch_order=list(DEVELOPMENT),
        system_inputs_sha256=digest(ledger_path), full_timing_sources=full_source_baseline,
        full_timing_dependency_sha256=dependency_baseline,
        logical_dram_only=True, host_independent_patch_count=4,
        scenarios=dict(
            full_files="Measured H5 and CSV to canonical CSR, FPGA only host prep and post",
            shared_prepared="Single shared preparation outside each pair; measured production exclusives",
            prepared_aggregation="Separate W build, SpMM, canonical CSR and C3 preparation stages",
            preencoded="Conditional only; reuse and amortization required; no measured full-path speedup"),
        device_time_ns=None, patches=results,
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    assemble(args.root)


if __name__ == "__main__":
    main()
