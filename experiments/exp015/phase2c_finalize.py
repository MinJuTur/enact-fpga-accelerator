"""Select Phase 2C implementations and measure/assemble the final Host baseline."""
import argparse
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import psutil
from threadpoolctl import threadpool_limits

from experiments.exp010.run import write_csv
from experiments.exp012.validation import digest, patch_inputs
from experiments.exp012.workload import schedule
from experiments.exp014 import compressed, wire
from experiments.exp014.phase4 import csv_read, json_read

from .benchmark import DEVELOPMENT, accounting, cpu_hash, json_file
from .host import prepare_patch
from .phase2c import (
    COMBINATIONS, CPU, FPGA, cpu_path, fpga_path, manifest, measured_groups, packet_evidence,
    references, timed, verify_output,
)
from .output_wire import pack_output, unpack_output
from .prepared_benchmark import budget_stats, prepared_signature
from .validate import RESULTS, require


def select(root):
    results = {}
    for patch in DEVELOPMENT:
        folder = root / "compare" / patch
        proof = json_read(folder / "validation.json")
        m = json_read(folder / "manifest.json")
        stats = json_read(folder / "comparison.json")
        require(m["patch"] == patch == stats["patch"] and proof["direct_f18_oracle"]
                and proof["csr"]["passed"] and len(proof["packets"]) == 4
                and all(m["source_hashes"][name] == digest(Path(__file__).parent / name)
                        for name in ("phase2c.py", "host.py", "optimized_host.py")),
                f"Invalid or stale comparison for {patch}")
        results[patch] = stats

    def improves(key):
        return all(c[key]["stats"]["median_ns"] > 0 and
                   c[key]["stats"]["positive"] * 2 > c[key]["stats"]["n"]
                   for c in results.values())

    cpu = CPU[1] if improves("cpu") else CPU[0]
    fpga = FPGA[1] if improves("edge") and improves("fpga") else FPGA[0]
    json_file(root / "selection.json", dict(
        rule="Positive paired median plus majority in every patch; edge and exclusive for FPGA",
        selected_cpu=cpu, selected_fpga=fpga,
        cpu_all_patches_improved=improves("cpu"),
        fpga_edge_all_patches_improved=improves("edge"), fpga_full_exclusive_all_patches_improved=improves("fpga"),
        comparison_sha256={patch: digest(root / "compare" / patch / "comparison.json") for patch in DEVELOPMENT},
        allocation_peaks={patch: results[patch]["allocation"] for patch in DEVELOPMENT},
    ))
    print(f"SELECT {cpu} / {fpga}", flush=True)


def full(args):
    selected = json_read(args.root / "selection.json")
    compare_dir = args.root / "compare" / args.patch
    proof = json_read(compare_dir / "validation.json")
    require(digest(compare_dir / "comparison.json") == selected["comparison_sha256"][args.patch],
            "Comparison changed after selection")
    c_manifest = json_read(compare_dir / "manifest.json")
    for name in ("phase2c.py", "optimized_host.py", "host.py"):
        require(c_manifest["source_hashes"][name] == digest(Path(__file__).parent / name),
                "Host implementation changed after paired measurement")
    cpu_name, fpga_name = selected["selected_cpu"], selected["selected_fpga"]
    old, diagnostic, archived = references(args.patch, args.history)
    fingerprints = patch_inputs(args.data_root, args.patch)
    require(fingerprints["sha256"] == proof["fingerprints"]["sha256"], "Input fingerprint drift")
    shape = tuple(old["output_codec"]["shape"])
    reference = prepare_patch(args.data_root, args.patch)
    first = fpga_path(reference, fpga_name)
    packet_evidence(first.data, "C3", first.selected, archived["F18", "C3"])
    fixture = pack_output(wire.decoded_csr(compressed.decode(first.data)), shape)
    require(len(fixture) == proof["output_fixture_bytes"] and
            sha256(fixture).hexdigest() == proof["output_fixture_sha256"], "Validated fixture has changed")
    verify_output(unpack_output(fixture, shape, {}), proof["csr"]["sha256"])
    del reference, first

    process = psutil.Process()
    rows, stages = [], []

    def input_signature(prepared):
        order = schedule(prepared.work, xy=prepared.xy, mode="cell_cached")
        return prepared_signature(prepared, order)

    def ingest(name, timings):
        begun = perf_counter_ns()
        prepared = prepare_patch(args.data_root, args.patch, timings)
        common_wall = perf_counter_ns() - begun
        result = cpu_path(prepared, name, timings) if name == cpu_name else fpga_path(prepared, name, timings)
        return prepared, result, common_wall

    for block in range(4):
        order = (cpu_name, fpga_name) if block % 2 else (fpga_name, cpu_name)
        for position, name in enumerate(order, 1):
            (prepared, result, common_wall), row, detail = timed(
                lambda t: ingest(name, t), process, "full_selected", block, position, name)
            start = perf_counter_ns()
            require(input_signature(prepared) == proof["input_signature"], "Fresh file-input signature drift")
            del prepared
            if name == cpu_name:
                require(cpu_hash(result) == diagnostic["cpu_hash"], "Fresh CPU result differs")
            else:
                packet_evidence(result.data, "C3", result.selected, archived["F18", "C3"])
            row["validation_ns"] = perf_counter_ns() - start
            row.update(common_wall_ns=common_wall, prep_ns=None, post_ns=None)
            if name == fpga_name:
                output, post, post_detail = timed(
                    lambda t: unpack_output(fixture, shape, t),
                    process, "full_selected", block, position, name)
                start = perf_counter_ns()
                verify_output(output, proof["csr"]["sha256"])
                row["validation_ns"] += perf_counter_ns() - start
                row.update(prep_ns=row["wall_ns"], post_ns=post["wall_ns"],
                           rss_after_bytes=post["rss_after_bytes"],
                           process_peak_wset_bytes=post["process_peak_wset_bytes"])
                detail.extend(post_detail)
                row.update(accounting(row["prep_ns"] + row["post_ns"], {r["stage"]: r["ns"] for r in detail}))
                del output
            rows.append(row)
            stages.extend(detail)
            del result
            print(f"Phase 2C full {args.patch} {block} {name}: {row['wall_ns']/1e9:.4f} s", flush=True)
    write_csv(args.output / "timings.csv", rows)
    write_csv(args.output / "stages.csv", stages)
    write_csv(args.output / "summary.csv", measured_groups(rows, stages))
    json_file(args.output / "validation.json", dict(
        patch=args.patch, selection_sha256=digest(args.root / "selection.json"), validated=True,
        compare_validation_sha256=digest(compare_dir / "validation.json"),
        all_path_results_verified=True, old_adapter_scope="Phase 2B reference, not a paired observation",
        common_wall_scope="Nested independent sub-boundary, excluded from stage sum",
        fingerprints=fingerprints, cpu_hash=diagnostic["cpu_hash"], csr_hashes=proof["csr"]["sha256"],
    ))


def audit_rows(folder):
    rows = csv_read(folder / "timings.csv")
    detail = csv_read(folder / "stages.csv")
    for r in rows:
        keys = ("mode", "block", "position", "path")
        stages = [d for d in detail if all(d[k] == r[k] for k in keys)]
        total = sum(int(d["ns"]) for d in stages)
        require(len({d["stage"] for d in stages}) == len(stages)
                and total == int(r["stage_sum_ns"])
                and int(r["wall_ns"]) - total == int(r["unattributed_ns"]) >= 0,
                "Invalid wall and stage accounting")
    return rows


def handoff(root, history):
    selection_path = root / "selection.json"
    selection = json_read(selection_path)
    cpu, fpga = selection["selected_cpu"], selection["selected_fpga"]
    selected_combo = COMBINATIONS[CPU.index(cpu)*2 + FPGA.index(fpga)]
    old_hosts = {r["patch"]: r for r in csv_read(history / "host-summary.csv")}
    device = csv_read(history / "device-join.csv")
    require(len(device) == 8 and digest(RESULTS / "final/system-inputs.csv")
            == json_read(history / "host-handoff.json")["system_inputs_sha256"], "EXP-014 device evidence drift")
    out, repeats, by_patch, stage_summary = [], [], {}, []
    for patch in DEVELOPMENT:
        compare_dir, path = (root / kind / patch for kind in ("compare", "full"))
        proof = json_read(path / "validation.json")
        require(proof["validated"] and proof["selection_sha256"] == digest(selection_path)
                and proof["compare_validation_sha256"] == digest(compare_dir / "validation.json"),
                "Missing final validation")
        cmp = json_read(compare_dir / "comparison.json")
        validated = json_read(compare_dir / "validation.json")
        require(digest(compare_dir / "comparison.json") == selection["comparison_sha256"][patch],
                "Changed comparison")
        comparison_rows = audit_rows(compare_dir)
        full_rows = audit_rows(path)
        measured = [r for r in full_rows if r["warmup"] == "False"]
        require(len(measured) == 6, "Expected three repetitions of each final full path")
        def component(name, field):
            return median(int(r[field]) for r in measured if r["path"] == name)
        index = {(int(r["block"]), r["path"]): int(r["wall_ns"]) for r in measured}
        budgets = [index[i, cpu] - index[i, fpga] for i in range(1, 4)]
        ref = old_hosts[patch]
        out.append(dict(
            patch=patch, split="development", host_observation_id=f"phase2c/{patch}",
            bins=ref["bins"], cells=ref["cells"], features=ref["features"], edges=ref["edges"],
            active_contributions=ref["active_contributions"], unity_contributions=ref["unity_contributions"],
            nonunity_contributions=ref["nonunity_contributions"], output_nnz=ref["output_nnz"],
            output_csr_bytes=ref["output_csr_bytes"], cpu_variant=cpu, fpga_variant=fpga,
            cpu_a_phase2b_ns=ref["cpu_a_ns"], cpu_full_ns=component(cpu, "wall_ns"),
            cpu_common_ns=component(cpu, "common_wall_ns"),
            fpga_common_ns=component(fpga, "common_wall_ns"), fpga_full_prep_ns=component(fpga, "prep_ns"),
            fpga_full_post_ns=component(fpga, "post_ns"), fpga_full_host_ns=component(fpga, "wall_ns"),
            full_paired_budget_ns=median(budgets), exclusive_paired_budget_ns=cmp["budgets"][selected_combo]["stats"]["median_ns"],
            **{f"exclusive_{k}": v for k, v in cmp["budgets"][selected_combo]["medians_ns"].items()},
            b0_encoder_ns=cmp["encoder_c3_minus_b0"]["medians_ns"]["rhs_ns"],
            c3_encoder_ns=cmp["encoder_c3_minus_b0"]["medians_ns"]["lhs_ns"],
            b0_packet_bytes=validated["packets"]["F18/B0"]["bytes"],
            c3_packet_bytes=validated["packets"]["F18/C3"]["bytes"],
            h2d_saved_bytes=cmp["h2d_saved_bytes"], h2d_only_paired_max_gbs=cmp["h2d_only_paired_max_gbs"],
        ))
        for directory, rows in ((compare_dir, comparison_rows), (path, full_rows)):
            repeats.extend(dict(patch=patch, mode=r["mode"], block=r["block"], position=r["position"],
                                path=r["path"], warmup=r["warmup"], wall_ns=r["wall_ns"],
                                stage_sum_ns=r["stage_sum_ns"], unattributed_ns=r["unattributed_ns"],
                                rss_start_bytes=r["rss_start_bytes"], rss_after_bytes=r["rss_after_bytes"],
                                process_peak_wset_bytes=r["process_peak_wset_bytes"],
                                prep_ns=r.get("prep_ns", ""), post_ns=r.get("post_ns", ""))
                           for r in rows)
            stage_summary.extend(dict(patch=patch, **row) for row in csv_read(directory / "summary.csv"))
        artifact_hashes = {mode: {f.name: digest(f) for f in sorted(d.iterdir()) if f.is_file()}
                           for mode, d in (("compare", compare_dir), ("full", path))}
        by_patch[patch] = dict(
            full_budget_ns=budgets, full_stats=budget_stats(budgets),
            full_difference_of_component_medians_ns=component(cpu, "wall_ns")
            -component(fpga, "prep_ns")-component(fpga, "post_ns"),
            selected_exclusive_key=selected_combo, **cmp,
            historical_validation_sha256=digest(history / "full" / patch / "validation.json"),
            packet_evidence=validated["packets"], exact_f18_csr_sha256=validated["csr"]["sha256"],
            direct_f18_oracle=True,
            full_validated=True, artifacts=artifact_hashes,
        )
    for d in device:
        d["host_observation_id"] = f"phase2c/{d['patch']}"
    write_csv(root / "host-summary.csv", out)
    write_csv(root / "host-repeats.csv", repeats)
    write_csv(root / "host-stage-summary.csv", stage_summary)
    write_csv(root / "device-join.csv", device)
    json_file(root / "host-handoff.json", dict(
        schema=1, phase="2C", units="ns", bandwidth_unit="decimal GB/s", selection=selection,
        patch_order=list(DEVELOPMENT), independent_host_observations=4,
        historical_phase2b_handoff_sha256=digest(history / "host-handoff.json"),
        exp014_system_inputs_sha256=digest(RESULTS / "final/system-inputs.csv"),
        a_baseline="Phase 2B separate original adapter reference",
        phases=dict(full_selected="Measured new reads and final CPU/FPGA paths",
                    exclusive="Four combinations from shared prepared input timing blocks",
                    edge_only="Same schedule, allocate edge output each time",
                    encoder_only="Same vector-prepared packet; fresh serialized output",
                    preencoded="Conditional only; account for reuse and amortization"),
        unmeasured=dict(pinned_memory=None, dma=None, device_kernel=None),
        patches=by_patch))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("select", "full", "handoff"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--patch", choices=DEVELOPMENT)
    args = parser.parse_args()
    if args.action == "select":
        select(args.root)
    elif args.action == "handoff":
        handoff(args.root, args.history)
    else:
        if args.patch is None or args.data_root is None:
            parser.error("full requires --data-root and --patch")
        args.output = args.root / "full" / args.patch
        args.output.mkdir(parents=True, exist_ok=False)
        with threadpool_limits(limits=1):
            manifest(args, "full_selected")
            full(args)


if __name__ == "__main__":
    main()
