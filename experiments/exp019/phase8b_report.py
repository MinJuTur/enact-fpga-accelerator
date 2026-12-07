"""Phase 8-B final tables and SVG figures from published EXP-019 results (no raw input data, no kernel runs).

Every value comes from an existing results/exp019 table or from the Phase 8-A raw checkpoints (probe histograms only).
Measured software time, logical ledgers, conditional model time and storage sensitivity are labelled separately.
"""
import argparse
from collections import defaultdict
import csv
from html import escape
import json
from pathlib import Path

from .phase5 import PRIOR, RAW, read

P2B, P6B, P7, P7A, P8A = (PRIOR / p for p in ("phase2b", "phase6b", "phase7", "phase7a", "phase8a"))
MAIN8A = RAW / "exp019-phase8a/main"
GROUPS = ("F18-B0-M0-4B", "F18-C3-M1-4B", "F23-B0-M0-8B", "F23-C3-M1-8B")
INK, MUTED = "#172239", "#5b6478"
COL = dict(A_new="#2a6f97", A_old="#9cc3dc", B="#bb6137", C="#6a8d3a", ref="#c0392b", model="#7b5ea7", meas="#2a7869")


def rows(path):
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write(path, items):
    items = list(items)
    fields = list(dict.fromkeys(k for r in items for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(items)


# ---------------------------------------------------------------- tables

def final_candidates():
    comp = {r["candidate"]: r for r in rows(P8A / "corrected-interface-comparison.csv")}
    old = {r["candidate"]: r for r in rows(P7 / "final-candidate-comparison.csv")}
    env = {(r["boundary"], r["candidate"]): r for r in rows(P8A / "uncertainty-analysis.csv")}
    sysrows = rows(P8A / "system-model-results.csv")
    nominal = {(r["candidate"], r["boundary"]): float(r["makespan_ns"]) for r in sysrows if r["scenario"] == "nominal"}
    kernel = {r["candidate"]: float(r["kernel_ns"]) for r in sysrows if r["scenario"] == "nominal" and r["boundary"] == "prepared"}
    ranks = {r["candidate"]: int(r["rank"]) for r in rows(P8A / "scenario-ranks.csv") if r["scenario"] == "nominal" and r["boundary"] == "prepared"}
    out = []
    for g in GROUPS:
        a_new, a_old = comp[f"A_new-{g}"], old[f"A-{g}"]
        a_dram, a_h2d, a_d2h = int(a_new["dram"]), int(a_new["h2d"]), int(a_new["d2h"])
        entries = [("A_new", f"A_new-{g}", f"A_new-A-{g}", "Phase 8-A (bounded index, post-hoc holdout run)"),
                   ("A_old", f"A-{g}", None, "Phase 6-B sealed (old A; index and sort unpriced)"),
                   ("B", f"B-{g}", f"B-{g}", "Phase 6-B sealed"), ("C", f"C-{g}", f"C-{g}", "Phase 6-B sealed")]
        for kind, name, model_name, source in entries:
            if kind == "A_old":
                o = old[name]
                sram, live, metric = int(o["peak_sram_max"]), int(o["peak_sram_max"]), "live peak (no index structure)"
                dram, h2d, d2h, access, spills, rsc = int(o["dram_kernel_expanded"]), int(o["h2d"]), int(o["d2h"]), "", 0, 0
                prep, raw = float(o["prepared_makespan_ns"]), float(o["raw_makespan_ns"])
                lo, hi, rank, kern = float(o["host_min_ns"]), float(o["host_max_ns"]), "", ""
            else:
                c = comp[name]
                sram, live = int(c["fixed_structure_peak"]), int(c["live_peak"])
                metric = "fixed-structure peak" if kind == "A_new" else "live peak (Phase 6-B)"
                dram, h2d, d2h, access = int(c["dram"]), int(c["h2d"]), int(c["d2h"]), int(c["sram_access_bytes"])
                spills, rsc = int(c["spills"]), int(c["row_spill_cells"])
                if kind == "A_new":
                    prep, raw = nominal[model_name, "prepared"], nominal[model_name, "raw"]
                else:
                    prep, raw = float(old[name]["makespan_nominal_ns"]), float(old[name]["raw_makespan_ns"])
                e = env["prepared", model_name]
                lo, hi, rank = float(e["min_ns"]), float(e["max_ns"]), ranks[model_name]
                kern = kernel.get(model_name, "")
            out.append(dict(group=g, candidate=kind, source=source, sram_metric=metric, sram_peak_bytes=sram, live_peak_bytes=live,
                            margin_to_65536=65536 - sram, expanded_logical_dram_bytes=dram, h2d_bytes=h2d, d2h_bytes=d2h,
                            sram_access_bytes=access, key_spills=spills, row_spill_cells=rsc,
                            nominal_prepared_s=round(prep / 1e9, 4), host_envelope_prepared_s=f"{lo / 1e9:.3f}-{hi / 1e9:.3f}",
                            nominal_raw_s=round(raw / 1e9, 2), nominal_kernel_ms=round(kern / 1e6, 1) if kern != "" else "",
                            rank_nominal_prepared_of_12=rank,
                            A_new_dram_reduction_vs_this_pct=round(100 * (1 - a_dram / dram), 2) if kind in ("B", "C") else "",
                            A_new_h2d_reduction_vs_this_pct=round(100 * (1 - a_h2d / h2d), 2) if kind in ("B", "C") else "",
                            A_new_d2h_reduction_vs_this_pct=round(100 * (1 - a_d2h / d2h), 2) if kind in ("B", "C") else "",
                            time_basis="conditional model: measured Host stages + nominal device model (200 MHz, II=1, 4 lanes, PCIe 8 GB/s, DRAM 16 GB/s)"))
    return out


def final_precision():
    hist = {r["metric"]: r["reported"] for r in rows(P2B / "historical-comparison.csv")}
    out = []
    for r in rows(P2B / "precision-summary.csv"):
        f = r["f"]
        out.append(dict(format=f"F{f}/I11", c1_pass=r["c1_pass"], c2_pass=r["c2_pass"], c3_pass=r["c3_pass"], joint_c1_c3=r["joint_c1_c3"],
                        c4_independent="BLOCKED", c4_historical_reported=hist.get(f"F{f}_C4", ""),
                        max_abs_error=r["max_abs"], max_patch_relative_l1=r["max_relative_l1"], max_cell_relative=r["max_cell_relative"],
                        positive_lost_to_zero=r["lost"], largest_lost_value=r["lost_max"], source="results/exp019/phase2b/precision-summary.csv (42 patches)"))
    fp = rows(P2B / "fp32-comparison.csv")
    out.append(dict(format="FP32 (SciPy CSR)", c1_pass="n/a", c2_pass=sum(r["c2"] == "True" for r in fp), c3_pass=sum(r["c3"] == "True" for r in fp),
                    joint_c1_c3="n/a", c4_independent="BLOCKED", c4_historical_reported="",
                    max_abs_error=max(float(r["max_abs"]) for r in fp), max_patch_relative_l1=max(float(r["relative_l1"]) for r in fp),
                    max_cell_relative=max(float(r["max_cell_relative"]) for r in fp), positive_lost_to_zero=sum(int(r["lost"]) for r in fp),
                    largest_lost_value=max(float(r["lost_max"]) for r in fp), source="results/exp019/phase2b/fp32-comparison.csv (42 patches)"))
    return out


def probe_histograms():
    """Apply-probe histograms per (patch, F); conditions of one patch and precision replay the same stream."""
    per = defaultdict(dict)
    for p in sorted(MAIN8A.rglob("*.json")):
        if p.name == "manifest.json":
            continue
        r = read(p)
        h = {int(k): v for k, v in r["apply_probe_histogram"].items()}
        key = (r["patch"], r["case"][2])
        if key in per and per[key] != h:
            raise ValueError(f"Histograms differ within {key}")
        per[key] = h
    pooled = defaultdict(lambda: defaultdict(int))
    for (patch, f), h in per.items():
        for k, v in h.items():
            pooled[f][k] += v
    return per, pooled


# ---------------------------------------------------------------- svg helpers

def t(x, y, s, size=12, anchor="start", weight="normal", fill=INK, style=""):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"'
            f'{" font-style=" + chr(34) + style + chr(34) if style else ""}>{escape(str(s))}</text>')


def r_(x, y, w, h, fill, stroke="none", dash="", rx=0, sw=1):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{h:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" rx="{rx}"{d}/>'


def ln(x1, y1, x2, y2, stroke=INK, sw=1, dash=""):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw}"{d}/>'


def save(path, w, h, body):
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
                    f'font-family="Arial, Helvetica, sans-serif">{r_(0, 0, w, h, "#ffffff")}{body}</svg>\n', encoding="utf-8")


def fmt(v, unit):
    if unit == "MB":
        return f"{v / 1e6:,.1f} MB"
    if unit == "B":
        return f"{v:,.0f} B"
    if unit == "s":
        return f"{v:.3f} s"
    if unit == "ms":
        return f"{v:,.1f} ms"
    if unit == "e":
        return f"{v:.2e}"
    return f"{v:,.0f}"


def hbars(path, title, subtitle, blocks, unit, note="", ref=None, width=980, label_w=250, scale_per_block=False, legend=()):
    """blocks: [(block label, [(bar label, value, color), ...])]. One common linear scale unless scale_per_block."""
    span = width - label_w - 170
    top = 74 + (22 if legend else 0)
    height = top + sum(26 + 20 * len(b) for _, b in blocks) + (40 if note else 16)
    vmax = max(v for _, b in blocks for _, v, _ in b)
    if ref:
        vmax = max(vmax, ref[0])
    body = [t(20, 30, title, 18, weight="bold"), t(20, 52, subtitle, 12, fill=MUTED)]
    for i, (lab, col) in enumerate(legend):
        x = 20 + i * 190
        body += [r_(x, 64, 12, 12, col), t(x + 18, 75, lab, 12)]
    y = top
    for blabel, bars in blocks:
        body.append(t(20, y + 14, blabel, 13, weight="bold"))
        y += 22
        bmax = max(v for _, v, _ in bars) if scale_per_block else vmax
        for lab, v, col in bars:
            w = span * v / bmax if bmax else 0
            body += [t(label_w - 8, y + 12, lab, 12, anchor="end"), r_(label_w, y, w, 15, col), t(label_w + w + 6, y + 12, fmt(v, unit), 11)]
            y += 20
        y += 4
    if ref:
        x = label_w + span * ref[0] / vmax
        body += [ln(x, top, x, y, COL["ref"], 1.5, "5,3"), t(x + 4, top + 10, ref[1], 11, fill=COL["ref"])]
    if note:
        body.append(t(20, height - 14, note, 11, fill=MUTED))
    save(path, width, height, "".join(body))


def box(x, y, w, h, title, lines=(), fill="#eef4fa", stroke="#2a6f97", dash="", tag=""):
    out = [r_(x, y, w, h, fill, stroke, dash, 6, 1.4), t(x + w / 2, y + 18, title, 12.5, "middle", "bold")]
    for i, s in enumerate(lines):
        out.append(t(x + w / 2, y + 35 + i * 15, s, 10.5, "middle", fill=MUTED))
    if tag:
        out.append(t(x + w - 6, y + h - 6, tag, 10, "end", "bold", fill="#7b5ea7"))
    return "".join(out)


def arrow(x1, y1, x2, y2, label="", color=INK):
    import math
    a = math.atan2(y2 - y1, x2 - x1)
    hx, hy = x2 - 8 * math.cos(a), y2 - 8 * math.sin(a)
    p1 = (hx - 4 * math.sin(a), hy + 4 * math.cos(a))
    p2 = (hx + 4 * math.sin(a), hy - 4 * math.cos(a))
    out = [ln(x1, y1, hx, hy, color, 1.4), f'<polygon points="{x2:.1f},{y2:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>']
    if label:
        out.append(t((x1 + x2) / 2 + 4, (y1 + y2) / 2 - 4, label, 10, fill=MUTED))
    return "".join(out)


LEGEND_TAGS = "[V] executed in the Python functional model   [C] logical design contract   [M] conditional performance model   [H] needs HLS/RTL/FPGA validation"


# ---------------------------------------------------------------- figures

def fig_system(out):
    w, h = 1180, 560
    b = [t(20, 30, "EXP-019 final architecture (interface A, bounded hash accumulator)", 18, weight="bold"),
         t(20, 50, "Logical architecture validated in a Python functional model; not an FPGA implementation", 12, fill=MUTED)]
    b.append(r_(20, 66, 360, 420, "#f7f9fc", "#9aa5b8", "4,3", 8))
    b.append(t(30, 84, "Host (CPU software, measured)", 12, weight="bold", fill=MUTED))
    hb = [("ENACT input", ["H5 counts, geometry, 18,085 features"], "[V]"),
          ("Assignment C, G0-D0", ["bin-cell intersects, area weights"], "[V]"),
          ("Vectorized Host prep", ["q = rint(w*2^F), unity flags"], "[V]"),
          ("B3 cell-ordered schedule", ["cell-last flag on last edge"], "[V]"),
          ("Input packet B0 or C3", ["B0 6 B/entry, C3 4 B/entry"], "[V]"),
          ("Output restore", ["CSR checks, overflow flags"], "[V]")]
    for i, (ti, li, tag) in enumerate(hb):
        b.append(box(40, 94 + i * 64, 320, 52, ti, li, tag=tag))
        if i < 4:
            b.append(arrow(200, 146 + i * 64, 200, 158 + i * 64))
    b.append(r_(420, 66, 300, 170, "#fbf7f2", "#bb6137", "4,3", 8))
    b.append(t(430, 84, "Link (shared 1-slot async)", 12, weight="bold", fill=MUTED))
    b.append(box(440, 94, 260, 52, "H2D DMA, shared 1-slot", ["PCIe 8 GB/s nominal"], "#fff4ea", "#bb6137", tag="[M]"))
    b.append(box(440, 160, 260, 52, "D2H DMA, shared 1-slot", ["canonical CSR, 4/5/8 B state"], "#fff4ea", "#bb6137", tag="[M]"))
    b.append(arrow(360, 350, 440, 120))
    b.append(arrow(440, 186, 360, 444))
    b.append(r_(760, 66, 400, 470, "#f2f7f4", "#2a7869", "4,3", 8))
    b.append(t(770, 84, "Device (logical model, 64 KiB SRAM budget)", 12, weight="bold", fill=MUTED))
    db = [("Device DRAM, Route B", ["packet resident, 16 GB/s nominal"], "[M]"),
          ("On-demand decoder", ["B0 direct, C3 decode (HW: [H])"], "[V]"),
          ("Whole-row LRU cache", ["15,984 B (M0) / 15,960 B (M1)"], "[V]"),
          ("PE: unity bypass or x*q", ["saturating add, sticky overflow"], "[V]"),
          ("Bounded hash accumulator", ["4,096 slots, <= 3,072 entries"], "[V]"),
          ("Bitmap-scan CSR drain", ["283 words, cell-level output, release"], "[V]")]
    for i, (ti, li, tag) in enumerate(db):
        b.append(box(800, 94 + i * 72, 320, 56, ti, li, "#eaf5ef", "#2a7869", tag=tag))
        if i < 5:
            b.append(arrow(960, 150 + i * 72, 960, 166 + i * 72))
    b.append(arrow(700, 120, 800, 120))
    b.append(arrow(800, 490, 700, 190))
    b.append(t(20, 520, LEGEND_TAGS, 11, fill="#7b5ea7"))
    b.append(t(20, 540, "Timing, clock, II, ports, banking and power are not implemented; device time is a conditional model.", 11, fill=MUTED))
    save(out / "fig01-system-architecture.svg", w, h, "".join(b))


def fig_pe(out):
    w, h = 1120, 470
    b = [t(20, 30, "PE and bounded hash accumulator (per contribution)", 18, weight="bold"),
         t(20, 50, "Python functional model of Phase 7-A (frozen in Phase 8-A); bit widths are logical", 12, fill=MUTED)]
    b.append(box(20, 80, 230, 84, "Contribution", ["gene g (u32 ordinal < 18,085)", "count x (u16), q (F bits)", "flags exact / rounded"], tag="[V]"))
    b.append(box(300, 70, 250, 104, "Product", ["unity: P = x << F", "otherwise: P = x * q", "P = 0: skipped", "F18 34 b, F23 39 b"], tag="[V]"))
    b.append(box(600, 70, 240, 104, "Hash home slot", ["h = ((g * 0x9E3779B1)", "mod 2^32) >> 20", "12-bit index, 4,096 slots"], tag="[V]"))
    b.append(box(880, 70, 220, 104, "Linear probe", ["until key == g or EMPTY", "EMPTY key = 0xFFFFFFFF", "wrap-around (mask 4095)"], tag="[V]"))
    b += [arrow(250, 122, 300, 122), arrow(550, 122, 600, 122), arrow(840, 122, 880, 122)]
    b.append(box(600, 220, 500, 104, "Entry (bit-packed)", ["gene 32 b | value F+11 b | sticky overflow 1 b",
                                                          "F18: 62 b, 8 B access; table 31,744 B packed (aligned 32,768 B: sensitivity)",
                                                          "F23: 67 b, 9 B access; table 34,304 B packed (aligned 36,864 B: sensitivity)"], "#eaf5ef", "#2a7869", tag="[V]"))
    b.append(arrow(990, 174, 990, 220))
    b.append(box(20, 220, 530, 104, "Update", ["hit: S = A + P; A' = min(S, 2^(11+F) - 1)", "ovf' = ovf OR (S > cap); cap reached alone is not overflow",
                                              "miss: insert key, set presence bit (8 B word RMW), n += 1"], tag="[V]"))
    b.append(arrow(600, 272, 550, 272))
    b.append(box(20, 350, 530, 84, "Capacity guard", ["n + row length > 3,072: count new genes (pre-check probes)",
                                                     "still > 3,072: flush index, external dense-row spill (existing path)"], "#fff4ea", "#bb6137",
                 tag="[V] fixture only"))
    b.append(box(600, 350, 500, 84, "Fixed index structure", ["table + bitmap 2,264 B (283 x 64-bit words) + control 32 B",
                                                             "F18 34,040 B, F23 36,600 B inside the 47,9xx B accumulator region"], "#eef4fa", tag="[C]"))
    b.append(t(20, 456, "Probe cost in the time model: 1 ns per probe or entry write, 1 ns per 8 B bitmap word, divided by the lookup-rate scale (proxy, not a cycle count).", 11, fill=MUTED))
    save(out / "fig02-pe-hash-accumulator.svg", w, h, "".join(b))


def fig_drain(out):
    w, h = 1120, 330
    b = [t(20, 30, "Cell completion: bitmap-scan canonical CSR drain (no comparison sort)", 18, weight="bold"),
         t(20, 50, "Executed for every non-empty cell; drained row compared with the reference row of the same cell", 12, fill=MUTED)]
    steps = [("1. Scan bitmap", ["283 words in gene order", "set bits = ascending genes"]),
             ("2. Probe table", ["read value and overflow", "slots are not cleared yet"]),
             ("3. Emit CSR row", ["gene ascending, no zeros", "overflow kept in state word"]),
             ("4. Clear", ["one entry write per gene", "zero the nonzero words"]),
             ("5. Release", ["assert table and bitmap empty", "next cell may start"])]
    for i, (ti, li) in enumerate(steps):
        x = 20 + i * 218
        b.append(box(x, 80, 190, 76, ti, li, "#eaf5ef", "#2a7869", tag="[V]"))
        if i < 4:
            b.append(arrow(x + 190, 118, x + 218, 118))
    b.append(t(20, 190, "Holdout measurement (Phase 8-A, 54 conditions): scan words = 283 x non-empty cells in every condition; nonzero words per cell 169.6 on average (58-228);", 11.5))
    b.append(t(20, 208, "drain probes per entry 1.106 on average (p99 3, max 31). Empty cells skip the scan (entry counter = 0).", 11.5))
    b.append(t(20, 238, "Spill path (fixtures only): the same scan, probe and clear costs are charged as flush counters before the existing external dense-row spill.", 11.5, fill="#bb6137"))
    b.append(t(20, 268, "Not decided: words read per cycle, probe ports, banking, pipelining of drain against the next cell's updates [H].", 11.5, fill=MUTED))
    b.append(t(20, 300, LEGEND_TAGS, 11, fill="#7b5ea7"))
    save(out / "fig03-bitmap-drain.svg", w, h, "".join(b))


def fig_precision(out, prec):
    w, h = 900, 470
    left, right, top, bottom = 80, 860, 80, 400
    fs = [int(r["format"][1:].split("/")[0]) for r in prec if r["format"].startswith("F") and "/" in r["format"]]
    series = [("C1 (I11 cap)", "c1_pass", "#2a6f97", 7, ""), ("C2 (cell rel. <= 1e-4)", "c2_pass", "#bb6137", 6, ""),
              ("C3 (lost <= 1e-3)", "c3_pass", "#6a8d3a", 2.5, ""), ("C1-C3 jointly", "joint_c1_c3", INK, 2, "6,4")]
    x = lambda f: left + (f - 8) * (right - left) / 16
    y = lambda v: bottom - v * (bottom - top) / 42
    b = [t(20, 30, "Fixed-point precision sweep F8-F24 (I11), 42 patches, 714 conditions", 18, weight="bold"),
         t(20, 50, "Patches passing each criterion against the FP64 reference (Phase 2-B). Independent C4: BLOCKED, not plotted.", 12, fill=MUTED)]
    for v in (0, 10, 20, 30, 42):
        b += [ln(left, y(v), right, y(v), "#e1e5ec"), t(left - 8, y(v) + 4, v, 11, "end")]
    for f in fs:
        b += [t(x(f), bottom + 18, f"F{f}", 10.5, "middle")]
    for f, lab in ((18, "F18: minimum F meeting C1-C3 (42/42)"), (23, "F23 candidate")):
        b += [ln(x(f), top, x(f), bottom, "#7b5ea7", 1.2, "4,3"), t(x(f) + 4, top - 6 if f == 18 else top + 10, lab, 11, fill="#7b5ea7")]
    for i, (lab, key, col, sw, dash) in enumerate(series):
        pts = " ".join(f"{x(int(r['format'][1:].split('/')[0])):.1f},{y(int(r[key])):.1f}" for r in prec if r["format"].startswith("F") and "/" in r["format"])
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        b.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{sw}"{dash_attr} stroke-opacity="0.9"/>')
        b += [r_(left + i * 195, 432, 12, 12, col), t(left + 18 + i * 195, 443, lab, 11.5)]
    b.append(t(left - 50, top - 10, "patches", 11, fill=MUTED))
    b.append(t(20, 465, "C1 is 42/42 at every F; C2 coincides with the joint curve. Historical C4 report (not reproduced): F18 38/42, F23 42/42.", 11, fill=MUTED))
    save(out / "fig04-precision-pass.svg", w, h, "".join(b))


def fig_tradeoff(out, prec):
    p = {r["format"]: r for r in prec}
    f18, f23 = p["F18/I11"], p["F23/I11"]
    st = {(r["format"], r["value_bytes"]): int(r["total_bytes"]) for r in rows(P2B / "storage-tradeoff.csv")}
    blocks = [("Max absolute error vs FP64 (42 patches)", [("F18", float(f18["max_abs_error"]), COL["A_new"]), ("F23", float(f23["max_abs_error"]), COL["A_old"])]),
              ("Positive values lost to zero (42 patches)", [("F18", float(f18["positive_lost_to_zero"]), COL["A_new"]), ("F23", float(f23["positive_lost_to_zero"]), COL["A_old"])]),
              ("Logical canonical X/W/Y bytes (42 patches, MB)", [("FP32 4 B", st["FP32", "4"], "#9aa5b8"), ("F18 4 B", st["F18", "4"], COL["A_new"]),
                                                                  ("F23 5 B", st["F23", "5"], COL["A_old"]), ("F23 8 B", st["F23", "8"], "#5b8db8")])]
    # per-block scale, labels formatted per block
    w, label_w, span = 980, 250, 560
    y, body = 80, [t(20, 30, "F18 versus F23: accuracy and logical storage", 18, weight="bold"),
                   t(20, 52, "Bars are scaled within each block. Accuracy: Phase 2-B FP64 comparison. Storage: logical byte ledger, not a physical layout.", 12, fill=MUTED)]
    units = ("e", "n", "MB")
    for (blabel, bars), unit in zip(blocks, units):
        body.append(t(20, y + 14, blabel, 13, weight="bold"))
        y += 22
        bmax = max(v for _, v, _ in bars)
        for lab, v, col in bars:
            wd = span * v / bmax
            body += [t(label_w - 8, y + 12, lab, 12, anchor="end"), r_(label_w, y, wd, 15, col), t(label_w + wd + 6, y + 12, fmt(v, unit), 11)]
            y += 20
        y += 8
    body.append(t(20, y + 16, "F23 lowers the error about 44x and keeps 40,165 more positive keys; F23 8 B adds 29.8% logical bytes over F18 4 B, F23 5 B adds 7.4%.", 11, fill=MUTED))
    save(out / "fig05-f18-f23-tradeoff.svg", w, y + 34, "".join(body))


def fig_sram(out, cand):
    blocks = []
    for g in GROUPS:
        sub = {r["candidate"]: r for r in cand if r["group"] == g}
        blocks.append((g, [("A bounded, fixed-structure peak", int(sub["A_new"]["sram_peak_bytes"]), COL["A_new"]),
                           ("A bounded, live peak", int(sub["A_new"]["live_peak_bytes"]), "#5b9bc2"),
                           ("A old, live (index unpriced)", int(sub["A_old"]["sram_peak_bytes"]), COL["A_old"]),
                           ("B (direct lookup)", int(sub["B"]["sram_peak_bytes"]), COL["B"]),
                           ("C (direct lookup + row buffer)", int(sub["C"]["sram_peak_bytes"]), COL["C"])]))
    hbars(out / "fig06-sram-comparison.svg", "Logical SRAM peak per configuration (holdout, 6 patches, max over patches)",
          "A bounded: Phase 8-A post-hoc run. A old, B, C: Phase 6-B sealed. Logical bytes, not BRAM/URAM mapping.", blocks, "B",
          note="B/C compact-index variants were not implemented; their lower bound (30.8-37.1 KB, Phase 7-A) is below A. SRAM dominance holds only for the evaluated B/C.",
          ref=(65536, "65,536 B budget"), label_w=270)


def fig_dram(out, cand):
    blocks = [(g, [(k, int(r["expanded_logical_dram_bytes"]), COL[k]) for k in ("A_new", "B", "C") for r in cand if r["group"] == g and r["candidate"] == k])
              for g in GROUPS]
    blocks = [(g, [(("A (old = bounded)" if k == "A_new" else k), v, c) for k, v, c in bs]) for g, bs in blocks]
    hbars(out / "fig07-expanded-dram.svg", "Expanded logical device DRAM traffic (holdout, sum of 6 patches)",
          "Logical byte ledger. Bounded A equals old A in all 54 conditions. B/C: Phase 6-B sealed records.", blocks, "MB",
          note="F18/B0/M0/4B: A 319.9 MB, B 393.9 MB (A -18.8%), C 1,477.2 MB (A -78.3%). Physical bursts and addresses are not modeled.")


def fig_pcie(out, cand):
    blocks = []
    for g in GROUPS:
        sub = {r["candidate"]: r for r in cand if r["group"] == g}
        blocks.append((g, [(f"{k if k != 'A_new' else 'A'} H2D", int(sub[k]["h2d_bytes"]), COL[k]) for k in ("A_new", "B", "C")] +
                       [(f"{k if k != 'A_new' else 'A'} D2H", int(sub[k]["d2h_bytes"]), COL[k]) for k in ("A_new", "B", "C")]))
    hbars(out / "fig08-h2d-d2h.svg", "Host-device transfer bytes (holdout, sum of 6 patches)",
          "Measured payload lengths of the executed wire formats. B/C add a key-last sideband to H2D; B sends key records on D2H.", blocks, "MB",
          note="C3 lowers H2D by about 31.7% (same partition). F23 8 B raises D2H by 50% over F18 4 B.")


def fig_old_new(out, cand):
    blocks = []
    for g in GROUPS:
        sub = {r["candidate"]: r for r in cand if r["group"] == g}
        blocks.append((g, [("SRAM old live peak (KB)", int(sub["A_old"]["sram_peak_bytes"]) / 1e3, COL["A_old"]),
                           ("SRAM bounded fixed peak (KB)", int(sub["A_new"]["sram_peak_bytes"]) / 1e3, COL["A_new"]),
                           ("prepared makespan old (s)", float(sub["A_old"]["nominal_prepared_s"]), "#c7b9df"),
                           ("prepared makespan bounded (s)", float(sub["A_new"]["nominal_prepared_s"]), COL["model"])]))
    w, label_w, span = 980, 270, 520
    y, body = 80, [t(20, 30, "Old A versus bounded A: what the index and drain cost", 18, weight="bold"),
                   t(20, 52, "SRAM: logical bytes. Makespan: conditional nominal model, 6-patch sequence. DRAM, H2D, D2H are identical (54/54).", 12, fill=MUTED)]
    for blabel, bars in blocks:
        body.append(t(20, y + 14, blabel, 13, weight="bold"))
        y += 22
        for i, (lab, v, col) in enumerate(bars):
            bmax = 65.536 if i < 2 else 1.6
            wd = span * v / bmax
            body += [t(label_w - 8, y + 12, lab, 12, anchor="end"), r_(label_w, y, wd, 15, col),
                     t(label_w + wd + 6, y + 12, f"{v:,.3f} KB" if i < 2 else f"{v:.3f} s", 11)]
            y += 20
        y += 8
    body.append(t(20, y + 14, "SRAM bars scaled to 65.536 KB; time bars scaled to 1.6 s. Kernel model time F18/B0: 76.9 ms -> 213.3 ms; makespan +92.0 ms (+8.3%), Host-bound.", 11, fill=MUTED))
    save(out / "fig09-old-vs-bounded-a.svg", w, y + 32, "".join(body))


def fig_probe(out, pooled):
    w, h = 980, 460
    left, right, top, bottom = 90, 940, 80, 380
    hist = pooled[18]
    total = sum(hist.values())
    ks = list(range(1, max(hist) + 1))
    import math
    lo, hi = -0.5, math.ceil(math.log10(max(hist.values())))
    y = lambda v: bottom - (math.log10(v) - lo) * (bottom - top) / (hi - lo)
    bw = (right - left) / len(ks)
    b = [t(20, 30, "Lookup probe length per contribution, bounded A on the holdout (F18)", 18, weight="bold"),
         t(20, 52, f"Executed counts, 6 patches, {total:,} contributions (each F18 stream counted once). Log scale.", 12, fill=MUTED)]
    for e in range(0, hi + 1):
        b += [ln(left, y(10 ** e), right, y(10 ** e), "#e1e5ec"), t(left - 8, y(10 ** e) + 4, f"1e{e}", 11, "end")]
    for i, k in enumerate(ks):
        v = hist.get(k, 0)
        x = left + i * bw
        if v:
            b.append(r_(x + 1, y(v), bw - 2, bottom - y(v), COL["A_new"]))
        if k in (1, 2, 3, 5, 8, 16, 23, 31):
            b.append(t(x + bw / 2, bottom + 16, k, 10.5, "middle"))
    b.append(t((left + right) / 2, bottom + 34, "probes per lookup", 11.5, "middle", fill=MUTED))
    mean = sum(k * v for k, v in hist.items()) / total
    b.append(t(20, 440, f"mean {mean:.4f}, p50 1, p90 1, p99 3, p99.9 5, max {max(hist)} (patch_5_1). F23 streams give the same summary. "
                        "Observed maximum is not a hardware bound.", 11, fill=MUTED))
    save(out / "fig10-probe-distribution.svg", w, h, "".join(b))


def fig_makespan(out, cand):
    items = [r for r in cand if r["candidate"] in ("A_new", "B", "C")]
    items.sort(key=lambda r: float(r["nominal_prepared_s"]))
    old = {r["group"]: float(r["nominal_prepared_s"]) for r in cand if r["candidate"] == "A_old"}
    w = 980
    left, right, top = 260, 940, 90
    h = top + 24 * len(items) + 90
    vmax = 5.0
    x = lambda v: left + v * (right - left) / vmax
    b = [t(20, 30, "Conditional system makespan, prepared input, nominal scenario (6-patch sequence)", 18, weight="bold"),
         t(20, 52, "Dot: nominal model. Bar: envelope from measured Host stage min/max (not a confidence interval). Open diamond: old A.", 12, fill=MUTED),
         t(20, 70, "Model: shared 1-slot async engine, PCIe 8 GB/s, DRAM 16 GB/s, 200 MHz, II=1, 4 lanes. Not a board measurement.", 12, fill=MUTED)]
    for v in range(0, 6):
        b += [ln(x(v), top - 6, x(v), top + 24 * len(items), "#e1e5ec"), t(x(v), top + 24 * len(items) + 16, f"{v} s", 11, "middle")]
    for i, r in enumerate(items):
        yy = top + i * 24 + 10
        lo, hi = (float(s) for s in r["host_envelope_prepared_s"].split("-"))
        col = COL[r["candidate"]]
        name = ("A bounded " if r["candidate"] == "A_new" else r["candidate"] + " ") + r["group"]
        b += [t(left - 8, yy + 4, name, 12, "end"), r_(x(lo), yy - 4, x(hi) - x(lo), 8, col + "66"),
              f'<circle cx="{x(float(r["nominal_prepared_s"])):.1f}" cy="{yy}" r="4.5" fill="{col}"/>',
              t(x(hi) + 6, yy + 4, f'{float(r["nominal_prepared_s"]):.3f} s', 10.5)]
        if r["candidate"] == "A_new":
            ox = x(old[r["group"]])
            b.append(f'<polygon points="{ox:.1f},{yy - 5} {ox + 5:.1f},{yy} {ox:.1f},{yy + 5} {ox - 5:.1f},{yy}" fill="none" stroke="{INK}"/>')
    b.append(t(20, h - 30, "A bounded is first in all 8 sealed scenarios. Prepared envelopes of A, C and B do not overlap; with raw input (about 130 s) all 12 overlap.", 11, fill=MUTED))
    b.append(t(20, h - 12, "CPU FP64 SciPy W@X prepared (measured, sum of 6 patch medians): 1.230 s (1.118-1.369 s); see fig13 for boundaries.", 11, fill=MUTED))
    save(out / "fig11-system-makespan.svg", w, h, "".join(b))


def fig_sensitivity(out):
    led = rows(P8A / "corrected-traffic-ledger.csv")
    tot = defaultdict(lambda: defaultdict(int))
    for r in led:
        lab = r["case_id"].split("-A-")[1]
        for k in ("h2d", "d2h", "kernel_expanded"):
            tot[lab][k] += int(r[k])
    blocks = [("Input format, same partition M1, F18/4B", [("B0 H2D", tot["F18-B0-M1-4B"]["h2d"], COL["A_old"]), ("C3 H2D", tot["F18-C3-M1-4B"]["h2d"], COL["A_new"]),
                                                          ("B0 DRAM", tot["F18-B0-M1-4B"]["kernel_expanded"], COL["A_old"]), ("C3 DRAM", tot["F18-C3-M1-4B"]["kernel_expanded"], COL["A_new"])]),
              ("F23 state width, B0/M0", [("8 B D2H", tot["F23-B0-M0-8B"]["d2h"], COL["A_old"]), ("5 B D2H", tot["F23-B0-M0-5B"]["d2h"], COL["A_new"]),
                                         ("8 B DRAM", tot["F23-B0-M0-8B"]["kernel_expanded"], COL["A_old"]), ("5 B DRAM", tot["F23-B0-M0-5B"]["kernel_expanded"], COL["A_new"])])]
    hbars(out / "fig12-format-width-sensitivity.svg", "Bounded A: input format and F23 storage width (holdout, sum of 6 patches)",
          "Logical bytes from the executed Phase 8-A ledgers. Time differences between these options lie inside the Host envelope.", blocks, "MB",
          note="Decoder and 5 B packer throughput are not measured; 8 B is shorter in the nominal model, 5 B only at low assumed bandwidth (Phase 6-B).")
    return {k: dict(v) for k, v in tot.items()}


def fig_cpu(out):
    sysrows = [r for r in rows(P8A / "system-model-results.csv") if r["candidate"] == "A_new-A-F18-B0-M0-4B" and r["scenario"] == "nominal" and r["boundary"] == "prepared"][0]
    cpu = {r["row"]: r for r in rows(P7 / "cpu-vs-model.csv")}
    c = cpu["CPU FP64 SciPy W@X (serial, sum of 6 patches)"]
    util = json.loads(sysrows["utilization"])
    blocks = [("Measured software time (Windows PC, serial, sum of 6 patch medians)",
               [("CPU FP64 SciPy W@X, prepared", float(c["median_ns"]) / 1e9, COL["meas"]),
                ("Host packet preparation (A F18/B0)", float(sysrows["prep_ns"]) / 1e9, COL["meas"]),
                ("Host output restore (A F18/B0)", float(sysrows["post_ns"]) / 1e9, COL["meas"])]),
              ("Conditional model (not measured on a device)",
               [("Device kernel, old A", float(sysrows["old_A_kernel_ns"]) / 1e9, "#c7b9df"),
                ("Device kernel, bounded A", float(sysrows["kernel_ns"]) / 1e9, COL["model"]),
                ("System makespan, bounded A", float(sysrows["makespan_ns"]) / 1e9, COL["model"])])]
    hbars(out / "fig13-cpu-host-bottleneck.svg", "CPU and Host time versus the conditional device model (prepared input)",
          f"Bottleneck: host_worker in all 8 sealed scenarios; bounded A nominal utilization Host {util['host_worker']:.3f}, kernel {util['kernel']:.3f}, DRAM {util['dram']:.3f}.",
          blocks, "s", note="Different boundaries: CPU is FP64 W@X only; the model sums Host prep, transfers, kernel and restore. Raw input: CPU 130.2 s, shared raw preparation 129.0 s. No FPGA speed-up is claimed.",
          label_w=290)


def fig_scope(out):
    items = [("Phase 1-A", "input/geometry audit", "3 patches, 4 conditions each", "real"),
             ("Phase 1-B", "sequential PE model", "60 synthetic + 6 real-row checks", "synthetic+real"),
             ("Phase 2-A", "PE control on real data", "F18 60, F16 20, F23 2 (3 patches)", "real"),
             ("Phase 2-B", "precision sweep", "42 patches x F8-F24 = 714, FP32 42, ENACT FP64 42", "real"),
             ("Phase 3", "integrated A", "patch_3_2: 7 four-row + 7 full", "real"),
             ("Phase 4", "A/B/C functional", "18 four-row + 18 full (patch_3_2)", "real"),
             ("Phase 5", "development cohort", "4 patches: 72 base, 36 partition, 12 optimisation", "real, dev"),
             ("Phase 6-A", "cost audit, seal", "16 variants + 9 fixtures; protocol sealed", "dev + synthetic"),
             ("Phase 6-B", "sealed holdout", "6 patches: 72 main, 36 F23 5B, 54 partition = 162", "real, holdout"),
             ("Phase 7", "evidence audit, selection", "no new kernel runs; found unpriced A index/sort", "audit"),
             ("Phase 7-A", "bounded A, development", "4 patches x 9 = 36 (post-hoc cost completion)", "real, dev"),
             ("Phase 8-A", "bounded A, holdout", "6 patches x 9 = 54 (post-hoc, not independent)", "real, holdout"),
             ("Phase 8-B", "final audit and documents", "no new experiments; regression 173", "audit")]
    w, h = 1080, 80 + 34 * len(items) + 60
    colors = {"real": "#eaf5ef", "synthetic+real": "#f3eefa", "real, dev": "#eef4fa", "dev + synthetic": "#f3eefa",
              "real, holdout": "#fff4ea", "audit": "#f2f2f2"}
    b = [t(20, 30, "EXP-019 experiment scope and verification history", 18, weight="bold"),
         t(20, 52, "Condition counts are per phase; they are not independent biological samples and must not be summed.", 12, fill=MUTED)]
    for i, (p, what, scope, kind) in enumerate(items):
        y = 70 + i * 34
        b += [r_(20, y, 1040, 28, colors[kind], "#c9d1de", rx=4), t(32, y + 19, p, 12.5, weight="bold"), t(140, y + 19, what, 12),
              t(390, y + 19, scope, 12), t(1048, y + 19, kind, 11, "end", fill=MUTED)]
    b.append(t(20, h - 34, "Unique patches: 42 in the precision sweep; 10 in architecture runs (4 development + 6 holdout, same tissue).", 11.5, fill=MUTED))
    b.append(t(20, h - 16, "Bounded A covers 90 condition runs (36 development + 54 holdout) on 10 patches.", 11.5, fill=MUTED))
    save(out / "fig14-experiment-scope.svg", w, h, "".join(b))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PRIOR / "phase8b")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((PRIOR / "phase8b").resolve()):
        parser.error("Write under results/exp019/phase8b")
    out, figs = args.output, args.output / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    cand = final_candidates()
    write(out / "final-candidate-comparison.csv", cand)
    prec = final_precision()
    write(out / "final-precision-comparison.csv", prec)
    per, pooled = probe_histograms()
    summary = {f"F{f}": dict(contributions=sum(h.values()), mean=sum(k * v for k, v in h.items()) / sum(h.values()), max=max(h),
                             histogram={str(k): h[k] for k in sorted(h)}) for f, h in pooled.items()}
    (out / "probe-histogram-unique-streams.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    fig_system(figs)
    fig_pe(figs)
    fig_drain(figs)
    fig_precision(figs, prec)
    fig_tradeoff(figs, prec)
    fig_sram(figs, cand)
    fig_dram(figs, cand)
    fig_pcie(figs, cand)
    fig_old_new(figs, cand)
    fig_probe(figs, pooled)
    fig_makespan(figs, cand)
    sens = fig_sensitivity(figs)
    fig_cpu(figs)
    fig_scope(figs)
    print(len(cand), "candidate rows;", len(prec), "precision rows;", {k: (v["contributions"], round(v["mean"], 4), v["max"]) for k, v in summary.items()})
    print({k: v for k, v in sens.items() if k in ("F18-B0-M1-4B", "F18-C3-M1-4B", "F23-B0-M0-8B", "F23-B0-M0-5B")})


if __name__ == "__main__":
    main()
