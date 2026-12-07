"""Standalone SVG charts from published Phase 5 measurements and estimates."""
import argparse
import csv
from html import escape
from pathlib import Path


COLORS = ("#304f87", "#2a7869", "#bb6137")


def read_rows(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def svg_text(x, y, label, size=13, extra=""):
    return f'<text x="{x}" y="{y}" font-size="{size}" {extra}>{escape(str(label))}</text>'


def save_svg(path, width, height, content):
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif" fill="#172239">'
        f'<rect width="100%" height="100%" fill="#fbfcff"/>{content}</svg>\n',
        encoding="utf-8",
    )


def bars(path, title, unit, metrics, rows):
    if not rows:
        return
    left, span = 310, 500
    block = max(26, 14 * len(metrics))
    height = 93 + block * len(rows)
    top = max((value for _, values in rows for value in values), default=0) or 1
    out = [svg_text(23, 28, title, 19), svg_text(23, 50, unit)]
    for index, label in enumerate(metrics):
        x = 23 + index * (865 // len(metrics))
        out.extend((f'<rect x="{x}" y="59" width="12" height="12" fill="{COLORS[index]}"/>',
                    svg_text(x + 16, 70, label)))
    for index, (name, values) in enumerate(rows):
        start = 88 + index * block
        out.append(svg_text(23, start + 11, name))
        for metric, value in enumerate(values):
            y = start + metric * 13
            bar = value * span / top
            out.append(f'<rect x="{left}" y="{y}" width="{bar:.2f}" height="10" fill="{COLORS[metric]}"/>')
            out.append(svg_text(left + bar + 5, y + 10, f"{value:.3g}", 11))
    save_svg(path, 920, height, "".join(out))


def rank_chart(folder, rows):
    selected = [r for r in rows if r["boundary"] == "prepared" and r.get("baseline_rank")]
    if not selected:
        return
    labels = list(dict.fromkeys(r["scenario"] for r in selected))
    names = list(dict.fromkeys(r["candidate"] for r in selected))
    order = {(r["candidate"], r["scenario"]): int(r["baseline_rank"]) for r in selected}
    top, left, tile = 86, 300, 85
    out = [svg_text(22, 32, "Estimated prepared-input rank by service scenario", 19),
           svg_text(22, 52, "Rank 1 is the lowest modeled makespan for the four-patch sequence")]
    for i, label in enumerate(labels):
        out.append(svg_text(left + i * tile + 4, 77, label, 11))
    for j, name in enumerate(names):
        y = top + j * 24
        out.append(svg_text(22, y + 15, name))
        for i, label in enumerate(labels):
            x = left + i * tile
            rank = order[name, label]
            shade = 75 + rank * 2
            out.append(f'<rect x="{x}" y="{y}" width="{tile - 3}" height="20" fill="hsl(194,45%,{shade}%)"/>')
            out.append(svg_text(x + 30, y + 15, rank, 12))
    save_svg(folder / "bandwidth-rank.svg", left + tile * len(labels) + 12, top + len(names) * 24 + 8,
             "".join(out))


def charts(folder):
    totals = read_rows(folder, "pareto-comparison")
    baseline = [r for r in totals if r["group"] == "baseline"]
    bars(folder / "logical-sram.svg", "Logical SRAM by baseline candidate", "KiB across four development patches",
         ("Maximum conservative live", "Fixed reservation"),
         [(r["candidate"], (float(r["peak_sram"]) / 1024, 64)) for r in baseline])
    bars(folder / "logical-dram.svg", "Expanded logical device DRAM", "Decimal MB summed across four patches",
         ("Kernel including map", "Kernel and device DMA accesses"),
         [(r["candidate"], (float(r["kernel_dram"]) / 1e6, float(r["dram"]) / 1e6)) for r in baseline])
    bars(folder / "pcie-payloads.svg", "PCIe logical payloads", "Decimal MB summed across four patches",
         ("H2D payload", "D2H payload"),
         [(r["candidate"], (float(r["h2d"]) / 1e6, float(r["d2h"]) / 1e6)) for r in baseline])
    host = read_rows(folder, "host-benchmark")
    bars(folder / "host-measurements.svg", "Serial Host measurements", "Milliseconds, median of prepared repeats",
         ("Measured Host stage",),
         [(f"{r['patch']} {r['condition']} {r['stage']}", (float(r["median_ns"]) / 1e6,))
          for r in host if r["condition"] in {"18-B0", "AC-18-4", "B-18-4", "B-packed-sort-18-4"}])
    system = read_rows(folder, "bandwidth-sensitivity")
    bars(folder / "nominal-makespan.svg", "Conditional nominal makespan", "Seconds for four patches, prepared boundary",
         ("Shared 1-slot model estimate",),
         [(r["candidate"], (float(r["makespan_ns"]) / 1e9,)) for r in system
          if r["scenario"] == "nominal" and r["boundary"] == "prepared" and r["group"] == "baseline"])
    rank_chart(folder, system)
    bars(folder / "f23-storage.svg", "F23 external storage widths", "D2H payload, decimal MB across four patches",
         ("5B packed", "8B aligned"),
         [(r["candidate"].removesuffix("-5B"),
           (float(r["d2h"]) / 1e6, float(pair["d2h"]) / 1e6))
          for r in baseline if r["fraction"] == "23" and r["candidate"].endswith("-5B")
          for pair in baseline if pair["candidate"] == r["candidate"].removesuffix("-5B") + "-8B"])
    bars(folder / "lookup-optimization.svg", "B/C lookup and row-buffer variants",
         "Decimal MB across four patches, SRAM and DRAM accesses shown separately",
         ("Lookup SRAM", "Expanded logical kernel DRAM"),
         [(r["candidate"], (float(r["lookup_sram"]) / 1e6, float(r["kernel_dram"]) / 1e6))
          for r in totals if r["candidate"].endswith(("B-F18-B0-M0-4B", "C-F18-B0-M0-4B"))])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    charts(parser.parse_args().results)
