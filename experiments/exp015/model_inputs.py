"""Verify frozen Phase 2C and EXP-014 inputs before evaluating device assumptions."""

import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from zipfile import ZipFile

from .model import kernel_bytes, require, validate_ledger

ROOT = Path(__file__).resolve().parents[2]
EXP14 = ROOT / "results/exp014"
PATCHES = ("patch_3_2", "patch_3_5", "patch_5_5", "patch_1_2")
STRUCTURES = (("B0", "M0"), ("B0", "M1"), ("C3", "M1"))
TRAFFIC = ("logical", "map", "packed16", "section16", "packed64", "section64")
CSR_FIELDS = ("indptr", "indices", "values", "overflow")


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path, *, lf=False):
    data = path.read_bytes()
    return sha256(data.replace(b"\r\n", b"\n") if lf else data).hexdigest()


def typed(row):
    return {k: int(v) if v.lstrip("-").isdigit() else v for k, v in row.items()}


def indexed(rows, *keys):
    result = {tuple(row[k] for k in keys): row for row in rows}
    require(len(result) == len(rows), f"Duplicate source keys: {keys}")
    return result


def raw_timings(folder, archived):
    rows = read_csv(folder / "timings.csv")
    stages = read_csv(folder / "stages.csv")
    key_names = ("mode", "block", "path")
    by_key = indexed(rows, *key_names)
    stage_values = {}
    for r in stages:
        key = tuple(r[k] for k in key_names)
        require(key in by_key, "Unattached Host stage")
        values = stage_values.setdefault(key, {})
        require(r["stage"] not in values, "Duplicate Host stage")
        values[r["stage"]] = int(r["ns"])
    exported = indexed(archived, *key_names)
    require(set(exported) == set(by_key), "Raw Host observation set drift")
    for key, r in by_key.items():
        aggregate = sum(stage_values.get(key, {}).values())
        require(aggregate == int(r["stage_sum_ns"])
                and int(r["wall_ns"]) - aggregate == int(r["unattributed_ns"]) >= 0,
                "Host stage accounting mismatch")
        if r.get("prep_ns"):
            require(int(r["prep_ns"]) + int(r["post_ns"]) == int(r["wall_ns"]), "Host boundary mismatch")
        require(all(r[k] == exported[key][k] for k in (
            "wall_ns", "stage_sum_ns", "unattributed_ns", "position", "warmup")), "Host export drift")
    return {(mode, int(block), variant): {**typed(row), "stages_ns": stage_values.get((mode, block, variant), {})}
            for (mode, block, variant), row in by_key.items() if row["warmup"] == "False"}


def load_host(host, old, ledger_path):
    handoff = read_json(host / "host-handoff.json")
    require(handoff["schema"] == 1 and handoff["phase"] == "2C" and handoff["units"] == "ns"
            and tuple(handoff["patch_order"]) == PATCHES and handoff["independent_host_observations"] == 4,
            "Unexpected Host handoff schema or scope")
    require(handoff["selection"]["selected_cpu"] == "cpu_legacy"
            and handoff["selection"]["selected_fpga"] == "fpga_vector", "Unexpected Host baseline")
    require(handoff["selection"] == read_json(host / "selection.json"), "Selection drift")
    require(digest(ledger_path) == handoff["exp014_system_inputs_sha256"], "EXP-014 model input hash drift")
    require(digest(old / "host-handoff.json") == handoff["historical_phase2b_handoff_sha256"],
            "Historical CPU A evidence drift")
    historical = {r["patch"]: typed(r) for r in read_csv(old / "host-summary.csv")}
    exported = read_csv(host / "host-repeats.csv")
    summary = {r["patch"]: typed(r) for r in read_csv(host / "host-summary.csv")}
    result, hashes = {}, {}
    for patch in PATCHES:
        entry = handoff["patches"][patch]
        for phase in ("compare", "full"):
            folder = host / phase / patch
            for artifact, sha in entry["artifacts"][phase].items():
                require(digest(folder / artifact) == sha, f"Host evidence hash mismatch: {phase}/{patch}/{artifact}")
                hashes[f"{phase}/{patch}/{artifact}"] = sha
            manifest = read_json(folder / "manifest.json")
            require(manifest["patch"] == patch, "Wrong Host manifest patch")
            for name in ("host.py", "optimized_host.py", "phase2c.py"):
                require(digest(ROOT / "experiments/exp015" / name) == manifest["source_hashes"][name],
                        f"Host source fingerprint drift: {name}")
            for rel, sha in manifest["evidence_hashes"].items():
                require(digest(ROOT / rel) == sha, f"Host evidence source drift: {rel}")
        validation = read_json(host / "compare" / patch / "validation.json")
        full_validation = read_json(host / "full" / patch / "validation.json")
        require(validation["direct_f18_oracle"] and validation["csr"]["passed"] and full_validation["validated"]
                and full_validation["all_path_results_verified"]
                and entry["exact_f18_csr_sha256"] == validation["csr"]["sha256"] == full_validation["csr_hashes"],
                "Host CSR validation drift")
        require(entry["packet_evidence"] == validation["packets"], "Host packet evidence drift")
        rows = [r for r in exported if r["patch"] == patch]
        compare = raw_timings(host / "compare" / patch, [r for r in rows if r["mode"] != "full_selected"])
        full = raw_timings(host / "full" / patch, [r for r in rows if r["mode"] == "full_selected"])
        require(len(full) == 6 and sum(k[0] == "exclusive" for k in compare) == 30
                and sum(k[0] == "encoder_only" for k in compare) == 12
                and sum(k[0] == "format_exclusive" for k in compare) == 12
                and sum(k[0] == "edge_only" for k in compare) == 20, "Wrong Host repeat counts")
        measured = {}
        for variant in ("cpu_legacy", "cpu_checked_sort"):
            samples = []
            evidence = entry["budgets"]["legacy_vector" if variant == "cpu_legacy" else "checked_vector"]
            for b in range(1, 7):
                cpu, prep, post = (compare["exclusive", b, k]["wall_ns"]
                                   for k in (variant, "fpga_vector", "post"))
                samples.append(dict(block=b, cpu_ns=cpu, prep_ns=prep, post_ns=post))
                saved = evidence["rows"][b-1]
                require((b, cpu, prep, post, cpu-prep-post) == tuple(saved[k] for k in (
                    "block", "lhs_ns", "rhs_ns", "post_ns", "difference_ns")), "Prepared pairing drift")
            measured[variant] = samples
            require(median(r["cpu_ns"]-r["prep_ns"]-r["post_ns"] for r in samples)
                    == evidence["stats"]["median_ns"], "Prepared budget median differs")
        measured["files"] = [dict(block=b, cpu_ns=full["full_selected", b, "cpu_legacy"]["wall_ns"],
                                  prep_ns=full["full_selected", b, "fpga_vector"]["prep_ns"],
                                  post_ns=full["full_selected", b, "fpga_vector"]["post_ns"])
                             for b in range(1, 4)]
        require([r["cpu_ns"]-r["prep_ns"]-r["post_ns"] for r in measured["files"]]
                == entry["full_budget_ns"], "Full-file pairing drift")
        deltas = {}
        for phase, name in (("format_exclusive", "host_prep_c3_minus_b0"), ("encoder_only", "encoder_c3_minus_b0")):
            delta = [compare[phase, b, "C3"]["wall_ns"]-compare[phase, b, "B0"]["wall_ns"] for b in range(1, 7)]
            require(delta == [r["difference_ns"] for r in entry[name]["rows"]], "Independent format pairing drift")
            deltas[phase] = delta
        require(summary[patch]["cpu_a_phase2b_ns"] == historical[patch]["cpu_a_ns"], "Historical A time drift")
        result[patch] = dict(
            measured=measured, compare=compare, full=full, deltas=deltas, summary=summary[patch],
            common_ns=median(r["common_wall_ns"] for (mode, b, v), r in full.items() if v == "cpu_legacy"),
            validation=validation)
    return result, hashes


def load_inputs(host, old):
    handoff = read_json(EXP14 / "final/handoff.json")
    require(handoff["schema_version"] == 1 and handoff["units"]["byte_columns"] == "bytes"
            and handoff["units"]["bandwidths"] == "decimal GB/s"
            and all(v is None for v in handoff["unmeasured"].values()), "Unexpected EXP-014 schema or units")
    for source, expected in handoff["sources"].items():
        require(digest(ROOT / source, lf=True) == expected, f"EXP-014 normalized hash mismatch: {source}")
    with ZipFile(EXP14 / "phase6/evidence.zip") as archive:
        for path, expected in handoff["raw_sources"].items():
            require(sha256(archive.read(path)).hexdigest() == expected, f"EXP-014 raw hash mismatch: {path}")
    ledger_path = EXP14 / "final/system-inputs.csv"
    original = [typed(r) for r in read_csv(ledger_path)]
    require(len(original) == handoff["rows"] == 324
            and sum(r["primary"] == "True" for r in original) == handoff["primary_rows"] == 18, "Input coverage drift")
    indexed(original, "patch", "budget_kib", "format", "memory", "route")
    for row in original:
        validate_ledger(row)
    hosts, host_hashes = load_host(host, old, ledger_path)
    selected = [r for r in original if r["split"] == "development" and r["route"] == "B"
                and (r["format"], r["memory"]) in STRUCTURES]
    require({(r["patch"], r["budget_kib"], r["format"], r["memory"]) for r in selected}
            == {(p, b, f, m) for p in PATCHES for b in (64, 512) for f, m in STRUCTURES}, "Development matrix differs")
    require(sum(r["primary"] == "True" for r in selected) == 8, "Development primary matrix differs")
    packets = indexed([typed(r) for r in read_csv(EXP14 / "phase4/packets.csv")], "patch", "precision", "format")
    alignment = indexed([typed(r) for r in read_csv(EXP14 / "phase4/alignment.csv")],
                        "patch", "budget_kib", "format", "memory")
    capacity_path = EXP14 / "phase6/supplement/capacity.csv"
    capacity = indexed([typed(r) for r in read_csv(capacity_path)], "patch", "budget_kib", "memory")
    per = indexed([typed(r) for r in read_csv(EXP14 / "phase6/supplement/per-condition.csv")],
                  "patch", "budget_kib", "format", "scope")
    validation = read_json(EXP14 / "phase4/validation.json")
    host_join = indexed([typed(r) for r in read_csv(host / "device-join.csv")], "patch", "budget_kib")
    sensitivity_checks = 0
    for r in selected:
        patch, budget, fmt, mem = (r[k] for k in ("patch", "budget_kib", "format", "memory"))
        p = packets[patch, "F18", fmt]
        proof = hosts[patch]["validation"]
        h = hosts[patch]["summary"]
        source = validation[patch]["csr"].get(fmt, validation[patch]["csr"]["B0"])
        require(r["arithmetic"] == "F18_value_candidate" and r["round_trip_status"] == r["csr_status"] == "pass"
                and r["fallback"] == "False" and r["padding"] == r["run_headers"] == 0
                and r["primary"] == str((fmt, mem) == ("C3", "M1"))
                and r["readback_bytes"] == r["d2h_bytes"] == r["output"] == r["output_csr_bytes"]
                == proof["output_fixture_bytes"] and r["output_nnz"] == h["output_nnz"]
                and r["output"] == 64+8*(h["cells"]+1)+8*r["output_nnz"]
                and r["h2d_bytes"] == r["preload_bytes"] == r["packet_bytes"] == p["packet_bytes"]
                and r["staging_write_bytes"] == r["staging_read_bytes"] == 0, "F18 route-B boundary drift")
        require(r["packet_sha256"] == p["sha256"] == proof["packets"][f"F18/{fmt}"]["sha256"]
                and all(r[f"csr_{k}_sha256"] == source["sha256"][k] == proof["csr"]["sha256"][k] for k in CSR_FIELDS)
                and r["active_contributions"] == p["active_contributions"] == h["active_contributions"]
                and r["active_unity_contributions"] == h["unity_contributions"]
                and r["active_nonunity_contributions"] == h["nonunity_contributions"], "Packet or CSR evidence drift")
        require(all(r[k] in handoff["sources"] for k in
                    ("packet_source", "traffic_source", "validation_source", "address_source", "run_source")),
                "Unverifiable published source path")
        a = alignment[patch, budget, fmt, mem]
        require(all(r[k] == a[k] for k in ("x_payload", "x_pointer", "miss_lookups", "map_probes",
                    "x_amplified_packed16", "x_amplified_packed64", "x_amplified_section16", "x_amplified_section64"))
                and r["map_lookup_bytes"] == a["map_bytes"] == 4*r["map_probes"], "Alignment ledger drift")
        c = capacity[patch, budget, mem]
        for ledger, supplemental in (
            ("total_sram_bytes", "total"), ("reserve_bytes", "reserve"), ("cache_bytes", "cache"),
            ("accumulator_bytes", "accumulator"), ("peak_accumulator", "model_peak_accumulator"),
            ("peak_total_baseline_bytes", "model_peak_total"), ("peak_io_bytes", "model_peak_io"),
            ("cache_hits", "cache_hit"), ("cache_misses", "cache_miss"), ("cache_evictions", "cache_evict"),
            ("spill_events", "spill_write"), ("reload_events", "spill_read"),
        ):
            require(r[ledger] == c[supplemental], f"Capacity/event mismatch: {ledger}")
        expected = handoff["capacity"][str(budget)]
        decoder = expected["decoder"] if mem == "M1" else 0
        require(r["reserve_bytes"] == expected["reserve"] - expected["decoder"] + decoder
                and r["peak_total_baseline_bytes"] == r["peak_total_baseline"]
                and r["reserve_bytes"]+r["cache_bytes"]+r["accumulator_bytes"] == budget*1024
                and c["conservative_peak"] == r["peak_total_baseline_bytes"] + 84 <= budget*1024
                and r["peak_io_bytes"]+84 <= 128 and r["peak_accumulator"] <= r["accumulator_bytes"]
                and (mem != "M1" or (r["cache_bytes"], r["accumulator_bytes"]) ==
                     (expected["cache"], expected["accumulator"])), "SRAM partition or single-beat check drift")
        ends = [int(v) for v in p["section_offsets"].split(":")]
        x_width, ptr_width = ((4, 4) if fmt == "C3" else (6, 8))
        require(p["edges"] == 12*h["edges"] == ends[-1]-ends[-2]
                and r["schedule_control"] == p["header"] + p["edges"]
                and r["x_payload"] % x_width == r["x_pointer"] % ptr_width == 0
                and r["x_pointer"] == 2*ptr_width*r["cache_misses"], "Decoder demand or wire span drift")
        flags = source["reference_statistics"]
        r.update(edges=h["edges"], cells=h["cells"], features=h["features"], bins=h["bins"],
                 host_observation_id=h["host_observation_id"], schedule_start=ends[-2], schedule_end=ends[-1],
                 decoder_state_bytes=decoder, conservative_peak_bytes=c["conservative_peak"],
                 qzero_nonunity_edges=flags["quantized_zero"], zero_weight_edges=flags["zero_weight"],
                 # One row retirement per output row is a conservative proxy. Includes empty rows.
                 row_retire=h["cells"])
        require(h["features"] == 18085, "Feature scope differs")
        if r["primary"] == "True":
            j = host_join[patch, budget]
            require(j["host_observation_id"] == r["host_observation_id"]
                    and j["kernel_logical_bytes"] == r["kernel_bytes"]
                    and j["h2d_bytes"] == r["h2d_bytes"], "Host device join drift")
        if (fmt, mem) != ("B0", "M1"):
            for mode in TRAFFIC:
                scope = ({"logical": "kernel", "map": "kernel_map"}[mode]
                         if mode in ("logical", "map") else
                         f"kernel_align_{mode[:-2]}{mode[-2:]}")
                require(kernel_bytes(r, mode) == per[patch, budget, fmt, scope]["bytes"],
                        f"Published sensitivity failed: {patch}/{budget}/{fmt}/{mode}")
                sensitivity_checks += 1
    return selected, hosts, dict(normalized_source_checks=len(handoff["sources"]),
                                 raw_evidence_checks=len(handoff["raw_sources"]), host_artifacts=host_hashes,
                                 sensitivity_checks=sensitivity_checks,
                                 capacity_file_sha256=digest(capacity_path),
                                 system_inputs_sha256=digest(ledger_path), exp014_handoff_sha256=digest(EXP14/"final/handoff.json"),
                                 phase2c_handoff_sha256=digest(host/"host-handoff.json"))
