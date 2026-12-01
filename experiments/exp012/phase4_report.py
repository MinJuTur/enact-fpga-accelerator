"""Summarize completed Phase 4 cases without rerunning the simulation."""
import argparse
from collections import Counter
import csv
from html import escape
import json
from pathlib import Path


EVENTS = (
    "kernel_header", "input_read", "x_pointer_read", "schedule_read", "contribution_schedule_read",
    "cache_hit", "cache_fill", "cache_evict", "adjacent_hit", "streamed_edge",
    "index_init", "index_read", "index_update", "partial_read", "partial_write",
    "temp_read", "temp_write", "final_write", "final_key", "final_header",
)
GROUPS = {
    "X / edges": ("kernel_header", "input_read", "x_pointer_read", "schedule_read"),
    "Contribution": ("contribution_schedule_read",),
    "Directory": ("index_init", "index_read", "index_update"),
    "Partial": ("partial_read", "partial_write"),
    "Output": ("temp_read", "temp_write", "final_write", "final_key", "final_header"),
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def csv_write(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")


def kernel_split(events):
    return {name: sum(events.get(event, {}).get(field, 0) for event in members for field in ("payload", "metadata"))
            for name, members in GROUPS.items()}


def plot(path, items):
    colors = ("#355070", "#a46986", "#b65d40", "#dca34a", "#4c8077")
    width, start, bar_width = 920, 225, 560
    height = 106 + 24*len(items)
    maximum = max((row["kernel_dram_total_bytes"] for row in items), default=1)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="Arial,sans-serif" fill="#172537" font-size="12">',
           '<text x="15" y="24" font-size="17" font-weight="700">patch_3_2 full support — logical kernel DRAM</text>',
           '<text x="15" y="44">F18 packed, linked X, early finish. Totals in decimal MB.</text>']
    for i, (label, color) in enumerate(zip(GROUPS, colors)):
        x = 15 + i*168
        svg.append(f'<rect x="{x}" y="56" width="12" height="12" fill="{color}"/>')
        svg.append(f'<text x="{x+17}" y="66">{label}</text>')
    for i, row in enumerate(items):
        y = 84 + 24*i
        label = escape(f'{row["budget"]} KiB · {row["order"]} · {row["model"]}')
        svg.append(f'<text x="15" y="{y+12}">{label}</text>')
        position = start
        for label, color in zip(GROUPS, colors):
            size = bar_width*row[label]/maximum
            svg.append(f'<rect x="{position:.2f}" y="{y}" width="{size:.2f}" height="16" fill="{color}"/>')
            position += size
        svg.append(f'<text x="{position+6:.2f}" y="{y+12}">{row["kernel_dram_total_bytes"]/1e6:.2f}</text>')
    if not items:
        svg.append('<text x="15" y="90">No validated full case yet.</text>')
    path.write_text("\n".join(svg + ["</g></svg>"]), encoding="utf-8")


def summarize(root):
    manifest = read(root/"scenario-manifest.json")
    worker_root = root/"workers"
    runs = [root, *(sorted(p for p in worker_root.iterdir() if p.is_dir()) if worker_root.exists() else [])]
    results = {}
    incomplete = {}
    for run in runs:
        for file in sorted(run.glob("case-*.json")):
            try:
                record = read(file)
            except json.JSONDecodeError:
                incomplete[file.stem.removeprefix("case-")] = run.name
                continue
            case_id = record["case"]["id"]
            if case_id in results:
                prior = results[case_id]
                assert prior["status"] == record["status"] and prior.get("validation") == record.get("validation"), case_id
            else:
                record["batch"] = run.name
                results[case_id] = record
    statuses, traffic, capacity, validation = [], [], [], {}
    for case in manifest:
        case_id = case["id"]
        if case_id not in results:
            if case_id in incomplete:
                statuses.append(case | {"status": "failed", "batch": incomplete[case_id],
                                        "reason": "Incomplete JSON after interrupted save"})
            else:
                statuses.append(case | {"status": "not_run"})
            continue
        record = results[case_id]
        sim = record.get("result", {})
        status = record["status"]
        statuses.append(case | {"status": status, "batch": record["batch"],
                                "reason": record.get("reason", sim.get("reason", case["reason"])),
                                "prior_incomplete_batch": incomplete.get(case_id)})
        validation[case_id] = {key: record[key] for key in ("input", "validation") if key in record}
        conf = record["configuration"]
        if status != "ok":
            capacity.append(case | {"status": status, "reason": record.get("reason", sim.get("reason")),
                                    **{f"partition_{key}": value for key, value in conf["capacity"].items()}})
            continue
        events = sim["events"]
        split = kernel_split(events)
        if "kernel_dram_total_bytes" in sim:
            assert sum(split.values()) == sim["kernel_dram_total_bytes"], case_id
        traffic.append(case | {
            "kernel_dram_total_bytes": sim.get("kernel_dram_total_bytes"),
            "kernel_payload_bytes": sim["kernel_payload_bytes"], "kernel_metadata_bytes": sim["kernel_metadata_bytes"],
            "synthetic_accounted_bytes": (sim["accounted_kernel_bytes"] if "kernel_dram_total_bytes" not in sim else None),
            "h2d_bytes": sim["pcie"]["h2d_x"] + sim["pcie"]["h2d_schedule"],
            **sim["pcie"], **sim["dma_dram"], **split,
            **{f"{event}_{field}": events.get(event, {}).get(field, 0)
               for event in EVENTS for field in ("count", "payload", "metadata", "entries")},
            **sim.get("spill_reload", {}), "output_nnz": record["validation"]["output_nnz"],
        })
        external = sim.get("dram_capacity", {})
        capacity.append(case | {"status": status,
                                **{f"partition_{key}": value for key, value in sim["capacity"].items()},
                                **{f"peak_{key}": value for key, value in sim["peak"].items()},
                                "slots": sim.get("slots", {}).get("actual"),
                                "dram_live_peak_bytes": external.get("live_peak_bytes", {}).get("total"),
                                "dram_append_high_water_bytes": json.dumps(external.get("append_high_water_bytes")),
                                "dram_compact_footprint_bytes": external.get("compact_region_footprint_bytes"),
                                "dram_address_span_bytes": external.get("reserved_address_span_bytes"),
                                "capacity_checks": sim["capacity_checks"]})
    write(root/"scenario-status.json", statuses)
    write(root/"validation.json", validation)
    csv_write(root/"traffic-breakdown.csv", traffic)
    csv_write(root/"capacity.csv", capacity)
    profiles = []
    for run in runs:
        profile = run/"execution-profile.json"
        streaming = run/"execution-profile.jsonl"
        samples = read(profile) if profile.exists() else (
            [json.loads(line) for line in streaming.read_text(encoding="utf-8").splitlines()]
            if streaming.exists() else [])
        profiles.extend({"batch": run.name, **row} for row in samples)
    csv_write(root/"execution-profile.csv", profiles)
    core = [row for row in traffic if row["group"] == "4B-core"]
    if not core:
        core = [row for row in traffic if row["scope"] == "all" and row["group"] == "4A"
                and row.get("kernel_dram_total_bytes") is not None]
    plot(root/"kernel-traffic.svg", core)
    print(dict(Counter(row["status"] for row in statuses)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    summarize(parser.parse_args().output)


if __name__ == "__main__":
    main()
