"""Build compact development-patch reports from saved scenario ledgers."""
import argparse
from collections import Counter
from html import escape
import json
from pathlib import Path

from .phase4_report import EVENTS, GROUPS, csv_write, kernel_split, read, write
from .phase5 import DEVELOPMENT, manifest, selection
from .validation import digest


def prior_case(root, entry):
    folder = root if entry["batch"] == root.name else root/"workers"/entry["batch"]
    return folder/f"case-{entry['id']}.json"


def archive_cases(phase4, cases):
    archived = [item for item in read(phase4/"scenario-status.json") if item["group"].startswith("4B-")]
    for row in cases:
        if row["patch"] != "patch_3_5":
            continue
        expected = tuple(row[field] for field in ("model", "order", "budget"))
        prior = next(item for item in archived if tuple(item[field] for field in ("model", "order", "budget")) == expected)
        path = prior_case(phase4, prior)
        record = read(path)
        if not record["validation"]["passed"]:
            raise ValueError("Phase 4 archive case did not validate")
        yield prior | {"id": "P4-"+prior["id"], "patch": "patch_3_2", "origin": "phase4_reused",
                       "original_case_sha256": digest(path)}, record


def traffic_row(case, sim, validation):
    events = sim["events"]
    groups = kernel_split(events)
    assert sum(groups.values()) == sim["kernel_dram_total_bytes"]
    assert sim["kernel_payload_bytes"] + sim["kernel_metadata_bytes"] == sim["kernel_dram_total_bytes"]
    assert sim["dma_dram"]["dma_preload"] == sum(sim["pcie"][key] for key in ("h2d_x", "h2d_schedule"))
    assert sim["dma_dram"]["dma_readback"] == sim["pcie"]["d2h"]
    return case | {
        "kernel_dram_total_bytes": sim["kernel_dram_total_bytes"],
        "kernel_payload_bytes": sim["kernel_payload_bytes"], "kernel_metadata_bytes": sim["kernel_metadata_bytes"],
        "h2d_bytes": sim["pcie"]["h2d_x"] + sim["pcie"]["h2d_schedule"], **sim["pcie"], **sim["dma_dram"],
        **groups, **sim.get("spill_reload", {}), "output_nnz": validation["output_nnz"],
        **{f"{event}_{key}": events.get(event, {}).get(key, 0)
           for event in EVENTS for key in ("count", "payload", "metadata", "entries")},
    }


def capacity_row(case, sim):
    cap = sim.get("capacity", {})
    peak = sim.get("peak", {})
    if peak and cap:
        for feature in ("total", "cache", "accumulator", "staging"):
            assert peak[feature] <= (cap[feature] or 0)
    ext = sim.get("dram_capacity", {})
    return case | {**{f"partition_{k}": v for k, v in cap.items()}, **{f"peak_{k}": v for k, v in peak.items()},
                   "slots": sim.get("slots", {}).get("actual"),
                   "dram_live_peak_bytes": ext.get("live_peak_bytes", {}).get("total"),
                   "dram_compact_footprint_bytes": ext.get("compact_region_footprint_bytes"),
                   "dram_append_high_water_bytes": json.dumps(ext.get("append_high_water_bytes")),
                   "capacity_checks": sim.get("capacity_checks")}


def graph(path, patch, items):
    start, span = 285, 525
    width, height = 925, 101 + 24*len(items)
    maximum = max(row["kernel_dram_total_bytes"] for row in items)
    colors = ("#355070", "#a46986", "#b65d40", "#dca34a", "#4c8077")
    panel = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<g fill="#172537" font-family="Arial,sans-serif" font-size="12">',
             f'<text x="15" y="24" font-size="17" font-weight="700">{patch} — logical kernel DRAM (decimal MB)</text>',
             '<text x="15" y="44">Full F18, packed, linked X, early finish</text>']
    for i, (label, color) in enumerate(zip(GROUPS, colors)):
        x = 14+i*165
        panel += [f'<rect x="{x}" y="56" width="12" height="12" fill="{color}"/>',
                  f'<text x="{x+17}" y="66">{label}</text>']
    for i, row in enumerate(items):
        y = 83 + i*24
        mode = "value" if row["arithmetic"] == "value" else "support"
        name = escape(f'{row["budget"]} KiB · {row["model"]}/{row["order"]} · {mode}')
        panel.append(f'<text x="15" y="{y+13}">{name}</text>')
        x = start
        for group, color in zip(GROUPS, colors):
            wid = span*row[group]/maximum
            panel.append(f'<rect x="{x:.2f}" y="{y}" width="{wid:.2f}" height="17" fill="{color}"/>')
            x += wid
        panel.append(f'<text x="{x+6:.2f}" y="{y+13}">{row["kernel_dram_total_bytes"]/1e6:.2f}</text>')
    path.write_text("\n".join(panel+["</g></svg>"]), encoding="utf-8")


def summarize(root, phase4):
    cases = list(manifest())
    status, traffic, capacity, profiles = [], [], [], []
    audit, validity, recorded, workers = {}, {}, {}, {}
    for folder in sorted((root/"workers").iterdir()):
        if not folder.is_dir():
            continue
        meta = read(folder/"metadata.json")
        patch = meta["patch"]
        workers[folder.name] = {"patch": patch, "metadata_sha256": digest(folder/"metadata.json")}
        path = folder/"input-audit.json"
        if path.exists():
            evidence = read(path)
            assert evidence["selection_sha256"] == selection()
            if patch in audit:
                assert audit[patch] == evidence, patch
            audit[patch] = evidence
        path = folder/"execution-profile.json"
        if path.exists():
            profiles.extend(dict(batch=folder.name, patch=patch, **row) for row in read(path))
        for file in sorted(folder.glob("case-*.json")):
            record = read(file)
            case_id = record["case"]["id"]
            if case_id in recorded:
                raise ValueError(f"Duplicate execution for {case_id}")
            recorded[case_id] = folder.name, record

    hashes = {evidence["identities"]["all"]["feature_position_id_name"] for evidence in audit.values()}
    if len(hashes) > 1:
        raise ValueError("Full feature ID/position sequence differs across patches")
    scope = Counter()
    for case in cases:
        case_id = case["id"]
        if case_id not in recorded:
            status.append(case | {"status": "not_run"})
            continue
        batch, record = recorded[case_id]
        detail = case | {"batch": batch, "status": record["status"], "origin": "phase5_new"}
        sim = record.get("result", {})
        if record["status"] != "ok":
            detail["reason"] = record.get("reason", sim.get("reason"))
        status.append(detail)
        capacity.append(capacity_row(detail, sim))
        validity[case_id] = {key: record[key] for key in ("input", "validation", "output_audit") if key in record}
        if record["status"] == "ok":
            validation = record["validation"]
            assert validation["passed"] and validation["statistics_match"]
            assert not any(sim.get(key) for key in ("csr", "trace", "victim_trace", "occupancy_trace"))
            traffic.append(traffic_row(detail, sim, validation))
            scope[(case["patch"], case["arithmetic"])] += 1

    reused = list(archive_cases(phase4, cases))
    for case, record in reused:
        traffic.append(traffic_row(case, record["result"], record["validation"]))
        capacity.append(capacity_row(case, record["result"]))
    write(root/"scenario-status.json", status)
    write(root/"phase4-reuse-manifest.json", [case for case, _ in reused])
    write(root/"input-audit.json", audit)
    write(root/"output-validation.json", validity)
    write(root/"metadata-index.json", workers)
    csv_write(root/"traffic-breakdown.csv", traffic)
    csv_write(root/"capacity.csv", capacity)
    csv_write(root/"execution-profile.csv", profiles)
    best = []
    for patch in DEVELOPMENT:
        rows = [item for item in traffic if item["patch"] == patch]
        if rows:
            graph(root/f"{patch}-traffic.svg", patch, rows)
        for budget in (64, 512):
            subset = [item for item in rows if item["budget"] == budget and item["arithmetic"] == "support"]
            if subset:
                minimum = min(item["kernel_dram_total_bytes"] for item in subset)
                best.append(dict(patch=patch, budget=budget, minimum=minimum,
                                 cases=[item["id"] for item in subset if item["kernel_dram_total_bytes"] == minimum]))
    write(root/"development-comparison.json", best)
    print("New statuses:", dict(Counter(row["status"] for row in status)),
          "archive cases:", len(reused), "scope:", dict(scope))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--phase4", type=Path, required=True)
    args = parser.parse_args()
    summarize(args.output, args.phase4)


if __name__ == "__main__":
    main()
