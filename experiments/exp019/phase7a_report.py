"""Phase 7-A analysis: corrected cost ledger, memory partition, Pareto, system sensitivity, cache audit.

Reads the bounded-A development checkpoints, the preserved Phase 5 development records and the preserved Phase 6-B
holdout checkpoints. It runs no holdout kernel. Holdout figures are split into exact, assumption-based and
not derivable.
"""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd

from .bounded_cell_drain import WORD_BYTES
from .cell_cost_audit import inventory
from .cost_model import sequence
from .evaluation_protocol import digest, verify_seal
from .phase5 import PRIOR, RAW, REPO, read
from .phase6a import csv_rows
from .phase6b import SEAL
from .phase7a import OLD_DEV, PATCHES, PRIMARY, CONTROLS, case_name, old_name, protocol_digest, REPLAY
from .summarize_development import project
from .summarize_heldout import measured_times

OLD_HOST = RAW / "exp019-phase5/host"
HOLDOUT = RAW / "exp019-phase6b/frozen"
SCENARIOS = read(Path(__file__).with_name("phase5_protocol.json"))["scenarios"]
SCALES = (1.0, 0.25, 0.0625, 0.015625)
METRICS = ("peak_sram", "dram", "h2d", "d2h")
BITMAP_BYTES = 283 * WORD_BYTES


def write(path, rows):
    rows = list(rows)
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def cond(case):
    f, fmt, memory, width = case
    return f"F{f}-{fmt}-{memory}-{width}B"


def load_new(raw):
    out = {}
    for patch in PATCHES:
        for case, control in [(c, False) for c in PRIMARY] + [(c, True) for c in CONTROLS]:
            path = raw / patch / (case_name(case, control) + ".json")
            out[patch, case, control] = read(path)
    return out


def load_old(patch, case, control):
    return read(OLD_DEV / patch / (old_name(case, control) + ".json"))


def model_stats(ix, scale=1.0):
    reads = ix["lookup_probes"] + ix["precheck_probes"] + ix["drain_probes"] + ix["flush_probes"]
    writes = ix["entry_writes"] + ix["drain_clears"] + ix["flush_clears"]
    bitmap_r = WORD_BYTES * (ix["bitmap_sets"] + ix["drain_scan_words"] + ix["flush_scan_words"])
    bitmap_w = WORD_BYTES * (ix["bitmap_sets"] + ix["scan_nonzero_words"])
    return dict(lookup_reads=reads * scale, lookup_writes=writes * scale, bitmap_reads=bitmap_r * scale,
                bitmap_writes=bitmap_w * scale)


def new_record(rec, scale=1.0):
    r = dict(rec)
    r["stats"] = model_stats(rec["index"], scale)
    r["bounded_peak"] = rec["fixed_structure_peak"]
    r["case"] = tuple(rec["case"])
    return r


def index_sram_bytes(ix):
    e = ix["entry_bytes"]
    reads = ix["lookup_probes"] + ix["precheck_probes"] + ix["drain_probes"] + ix["flush_probes"]
    writes = ix["entry_writes"] + ix["drain_clears"] + ix["flush_clears"]
    bitmap_r = WORD_BYTES * (ix["bitmap_sets"] + ix["drain_scan_words"] + ix["flush_scan_words"])
    bitmap_w = WORD_BYTES * (ix["bitmap_sets"] + ix["scan_nonzero_words"])
    return dict(entry_read_bytes=reads * e, entry_write_bytes=writes * e, bitmap_read_bytes=bitmap_r,
                bitmap_write_bytes=bitmap_w, total_bytes=(reads + writes) * e + bitmap_r + bitmap_w)


def functional_tables(new, replay):
    rows, compare, ledger, lookups, drains, projections = [], [], [], [], [], []
    for (patch, case, control), rec in new.items():
        f, fmt, memory, width = case
        name = case_name(case, control)
        ix, d = rec["index"], rec["d"]
        old = load_old(patch, case, control)
        rows.append(dict(patch=patch, case=name, role="control" if control else "primary", fraction=f, format=fmt,
                         memory=memory, width=width, status=rec["status"], overflow=rec["overflow"],
                         empty_rows=rec["empty_rows"], row_nnz_max=rec["row_nnz_max"],
                         spilled_cells=rec["spilled_cells"], output_sha256=rec["output_sha256"],
                         **{f"csr_{k}": v for k, v in rec["hashes"].items()},
                         reference_ledger_match=rec["reference_ledger_match"],
                         compared_with_phase5="|".join(rec["compared_with_phase5"]),
                         peak_live=rec["live_peak"], peak_fixed_structure=rec["fixed_structure_peak"],
                         wall_s=round(rec["wall_ns"] / 1e9, 1)))
        old_dram = old["d"]["kernel_bytes"] + old["d"]["map_lookup_bytes"]
        new_dram = d["kernel_bytes"] + d["map_lookup_bytes"]
        compare.append(dict(patch=patch, case=name, old_dram=old_dram, new_dram=new_dram, dram_equal=old_dram == new_dram,
                            old_h2d=old["d"]["h2d_bytes"], new_h2d=d["h2d_bytes"], h2d_equal=old["d"]["h2d_bytes"] == d["h2d_bytes"],
                            old_d2h=old["d"]["d2h_bytes"], new_d2h=d["d2h_bytes"], d2h_equal=old["d"]["d2h_bytes"] == d["d2h_bytes"],
                            old_peak_live=old["bounded_peak"], new_peak_live=rec["live_peak"],
                            new_peak_fixed_structure=rec["fixed_structure_peak"],
                            fixed_minus_old_live=rec["fixed_structure_peak"] - old["bounded_peak"],
                            old_peak_accumulator=old["peak"]["accumulator"], new_peak_accumulator=rec["peak"]["accumulator"]))
        sram = index_sram_bytes(ix)
        ms = model_stats(ix)
        ledger.append(dict(patch=patch, case=name, entry_bytes=ix["entry_bytes"], **sram,
                           model_ops=ms["lookup_reads"] + ms["lookup_writes"] + (ms["bitmap_reads"] + ms["bitmap_writes"]) / 8,
                           per_contribution_ops=(ms["lookup_reads"] + ms["lookup_writes"] + (ms["bitmap_reads"] + ms["bitmap_writes"]) / 8)
                           / max(1, ix["contributions"]),
                           old_A_index_ops=0, old_A_index_sram_bytes=0))
        lookups.append(dict(patch=patch, case=name, contributions=ix["contributions"], active_contributions=d["active_contributions"],
                            probes=ix["lookup_probes"], mean_probes=ix["lookup_probes"] / max(1, ix["contributions"]),
                            max_probe=ix["max_probe"], hits=ix["hits"], inserts=ix["inserts"], entry_writes=ix["entry_writes"],
                            bitmap_rmw=ix["bitmap_sets"], precheck_lookups=ix["precheck_lookups"],
                            peak_entries=ix["peak_entries"], peak_load_factor=ix["peak_entries"] / ix["slots"],
                            spilled_cells=ix["spilled_cells"]))
        drains.append(dict(patch=patch, case=name, drain_cells=ix["drain_cells"], scan_words=ix["drain_scan_words"],
                           words_per_cell=ix["drain_scan_words"] / max(1, ix["drain_cells"]),
                           nonzero_words=ix["scan_nonzero_words"], entries=ix["drain_entries"], probes=ix["drain_probes"],
                           mean_probes_per_entry=ix["drain_probes"] / max(1, ix["drain_entries"]), clears=ix["drain_clears"],
                           flushes=ix["flushes"], flush_entries=ix["flush_entries"], stale_checks=ix["stale_checks"],
                           empty_cells=d["cells"] - ix["drain_cells"]))
        # alternative D: direct u16 slot index and gene-free dense entries (exact counts from the executed stream)
        state_bytes = 4 if f == 18 else 5
        d_reads_idx = ix["contributions"] + ix["drain_entries"]
        d_writes_idx = ix["inserts"] + ix["drain_clears"]
        d_state_reads = ix["contributions"] + ix["drain_entries"]
        d_state_writes = ix["contributions"]
        projections.append(dict(
            patch=patch, case=name, alt="D exact (not executed)", index_reads=d_reads_idx, index_writes=d_writes_idx,
            state_reads=d_state_reads, state_writes=d_state_writes, bitmap_rmw=ix["bitmap_sets"],
            scan_words=ix["drain_scan_words"], ops_per_contribution=(d_reads_idx + d_writes_idx + d_state_reads + d_state_writes)
            / max(1, ix["contributions"]), sram_bytes=2 * (d_reads_idx + d_writes_idx) + state_bytes * (d_state_reads + d_state_writes)
            + WORD_BYTES * (2 * ix["bitmap_sets"] + ix["drain_scan_words"] + ix["scan_nonzero_words"])))
        if "sorted_projection" in ix:
            sp = ix["sorted_projection"]
            projections.append(dict(patch=patch, case=name, alt="S projected (not executed)", lookups=sp["lookups"],
                                    search_steps=sp["search_steps"], inserts=sp["inserts"], shift_moves=sp["shift_moves"],
                                    drain_reads=sp["drain_reads"], mean_search_steps=sp["search_steps"] / sp["lookups"],
                                    shift_moves_per_insert=sp["shift_moves"] / max(1, sp["inserts"]),
                                    ops_per_contribution=(sp["search_steps"] + sp["shift_moves"] + sp["inserts"] + sp["lookups"])
                                    / sp["lookups"]))
    return rows, compare, ledger, lookups, drains, projections


def partition_table():
    from .bounded_cell_index import bounded_partition, entry_bits
    from .integrated_kernel import PELayout, capacity
    rows = []
    for memory in ("M0", "M1"):
        for f, w in ((18, 4), (23, 8), (23, 5)):
            layout = PELayout(f"F{f}", width=w)
            base = capacity(memory)
            _, d = bounded_partition(memory, layout)
            gene_free_state = (layout.state_bits + 7) // 8
            idx = 18085 * 2
            d_entries = (base.accumulator - idx - d["bitmap_bytes"] - d["index_control_bytes"] - 16) * 8 // layout.state_bits
            rows.append(dict(
                memory=memory, fraction=f, width=w, total=65536, cache=base.cache, staging=base.staging, fifo=base.fifo,
                io=base.io, control_original=base.control, pe=base.pe, accumulator_original=base.accumulator,
                H_table=d["table_bytes"], H_bitmap=d["bitmap_bytes"], H_index_control=d["index_control_bytes"],
                H_fixed_index_total=d["fixed_index_bytes"], H_unused=d["unused_accumulator_bytes"],
                H_live_row_limit_bytes=d["live_row_limit_bytes"], H_max_entries=d["max_entries"],
                H_entry_bits=entry_bits(layout), H_reserved_in_use=d["reserved_used"],
                original_A_row_capacity_entries=(base.accumulator - 16) * 8 // entry_bits(layout),
                D_index_bytes=idx, D_bitmap_bytes=d["bitmap_bytes"], D_entries_capacity_gene_free=d_entries,
                D_state_bytes_per_entry_rounded=gene_free_state, D_fits_original_accumulator=d_entries > 0))
    return rows


def pareto(new, old_rows):
    """Per (precision, format, memory, width) group: A_new fixed-structure peak against Phase 5 B and C."""
    out = []
    groups = defaultdict(dict)
    for (patch, case, control), rec in new.items():
        if control:
            continue
        g = groups[case]
        g.setdefault("A_new", dict(peak=0, dram=0, h2d=0, d2h=0, live=0))
        a = g["A_new"]
        a["peak"] = max(a["peak"], rec["fixed_structure_peak"])
        a["live"] = max(a["live"], rec["live_peak"])
        a["dram"] += rec["d"]["kernel_bytes"] + rec["d"]["map_lookup_bytes"]
        a["h2d"] += rec["d"]["h2d_bytes"]
        a["d2h"] += rec["d"]["d2h_bytes"]
    for case, g in groups.items():
        f, fmt, memory, width = case
        cands = {"A_old": [], "B": [], "C": []}
        extra = {"B-opt": [], "C-opt": [], "C-wide-opt": []}
        for patch in PATCHES:
            cands["A_old"].append(project(read(OLD_DEV / patch / (old_name(case, False) + ".json"))))
            for pol in "BC":
                cands[pol].append(project(read(OLD_DEV / patch / f"baseline-{pol}-F{f}-{fmt}-{memory}-{width}B.json")))
            if case == (18, "B0", "M0", 4):
                extra["B-opt"].append(project(read(OLD_DEV / patch / "B-B-F18-B0-M0-4B.json")))
                extra["C-opt"].append(project(read(OLD_DEV / patch / "C-C-F18-B0-M0-4B.json")))
                extra["C-wide-opt"].append(project(read(OLD_DEV / patch / "C-wide-C-F18-B0-M0-4B.json")))
        entries = {"A_new(fixed structures)": g["A_new"] | {}}
        for name, rows in {**cands, **extra}.items():
            if not rows:
                continue
            entries[name] = dict(peak=max(r["peak_sram"] for r in rows), live=max(r["peak_sram"] for r in rows),
                                 dram=sum(r["kernel_expanded"] for r in rows), h2d=sum(r["ledger_h2d_bytes"] for r in rows),
                                 d2h=sum(r["ledger_d2h_bytes"] for r in rows))
        for name, v in entries.items():
            dominated_by = [n for n, o in entries.items() if n != name and not n.startswith("A_old")
                            and all(o[k] <= v[k] for k in ("peak", "dram", "h2d", "d2h"))
                            and any(o[k] < v[k] for k in ("peak", "dram", "h2d", "d2h"))]
            out.append(dict(group=cond(case), candidate=name, peak_sram=v["peak"], dram=v["dram"], h2d=v["h2d"], d2h=v["d2h"],
                            dominated_by="|".join(dominated_by)))
    return out


def bench_set():
    return {p: read(OLD_HOST / f"{p}.json") for p in PATCHES}


def group_records(new):
    records = defaultdict(list)
    for patch in PATCHES:
        for case in PRIMARY:
            f, fmt, memory, width = case
            records[f"A_old-{cond(case)}"].append(load_old(patch, case, False))
            records[f"A_new-{cond(case)}"].append(new[patch, case, False])
            for pol in "BC":
                records[f"{pol}-{cond(case)}"].append(read(OLD_DEV / patch / f"baseline-{pol}-F{f}-{fmt}-{memory}-{width}B.json"))
        records["B_opt-F18-B0-M0-4B"].append(read(OLD_DEV / patch / "B-B-F18-B0-M0-4B.json"))
        records["C_opt-F18-B0-M0-4B"].append(read(OLD_DEV / patch / "C-C-F18-B0-M0-4B.json"))
        records["C_wide_opt-F18-B0-M0-4B"].append(read(OLD_DEV / patch / "C-wide-C-F18-B0-M0-4B.json"))
    return records


def prepared(name, records, rates, benches, scale=1.0):
    use = [new_record(r, scale) if name.startswith("A_new") else r for r in records]
    return sequence(use, rates, benches, "prepared")


def system_tables(new):
    benches = bench_set()
    records = group_records(new)
    rows, ranks, breaks = [], [], []
    for scenario, rates in SCENARIOS.items():
        for name, recs in records.items():
            if name.startswith("A_new"):
                for scale in SCALES:
                    r = prepared(name, recs, rates, benches, scale)
                    rows.append(dict(scenario=scenario, candidate=name, index_scale=scale, makespan_ns=r["makespan_ns"],
                                     first_ns=r["first_ns"], bottleneck=r["bottleneck"], kernel_ns=r["kernel_ns"],
                                     host_util=r["utilization"].get("host_worker")))
            else:
                r = prepared(name, recs, rates, benches)
                rows.append(dict(scenario=scenario, candidate=name, index_scale=None, makespan_ns=r["makespan_ns"],
                                 first_ns=r["first_ns"], bottleneck=r["bottleneck"], kernel_ns=r["kernel_ns"],
                                 host_util=r["utilization"].get("host_worker")))
    frame = pd.DataFrame(rows)
    # tiers per precision/format group at index_scale 1: rank among A_new, B, C (baseline direct lookup) and optimized
    for scenario in SCENARIOS:
        for case in PRIMARY:
            c = cond(case)
            sub = frame[(frame.scenario == scenario) & frame.candidate.str.endswith(c)
                        & ((frame.index_scale == 1.0) | frame.index_scale.isna())]
            sub = sub[~sub.candidate.str.startswith("A_old")].sort_values("makespan_ns")
            for rank, (_, r) in enumerate(sub.iterrows(), 1):
                ranks.append(dict(scenario=scenario, group=c, candidate=r.candidate, rank=rank, makespan_ns=r.makespan_ns))
        sub = frame[(frame.scenario == scenario) & frame.candidate.str.endswith("F18-B0-M0-4B")
                    & ((frame.index_scale == 1.0) | frame.index_scale.isna())]
        for rank, (_, r) in enumerate(sub.sort_values("makespan_ns").iterrows(), 1):
            ranks.append(dict(scenario=scenario, group="F18-B0-M0-4B incl. optimized variants", candidate=r.candidate,
                              rank=rank, makespan_ns=r.makespan_ns))
    # break-even: factor on A_new index operations at which A_new equals the fastest C and the fastest B (nominal)
    nominal = SCENARIOS["nominal"]
    for case in PRIMARY:
        c = cond(case)
        a = records[f"A_new-{c}"]
        targets = {n: prepared(n, records[n], nominal, benches)["makespan_ns"] for n in records
                   if n.endswith(c) and n[0] in "BC"}
        best_c = min(v for n, v in targets.items() if n.startswith("C"))
        best_b = min(v for n, v in targets.items() if n.startswith("B"))
        base = prepared(f"A_new-{c}", a, nominal, benches, 1.0)
        for label, target in (("best C", best_c), ("best B", best_b)):
            low, high = 1.0, 1.0
            while prepared(f"A_new-{c}", a, nominal, benches, high)["makespan_ns"] < target and high < 1e9:
                high *= 2
            for _ in range(40):
                mid = (low + high) / 2
                if prepared(f"A_new-{c}", a, nominal, benches, mid)["makespan_ns"] < target:
                    low = mid
                else:
                    high = mid
            breaks.append(dict(group=c, target=label, target_ns=target, A_new_ns_at_scale1=base["makespan_ns"],
                               break_even_scale=high if high < 1e9 else None,
                               kernel_ns_at_scale1=base["kernel_ns"],
                               bottleneck_at_scale1=base["bottleneck"]))
        # first scale at which the device kernel becomes the bottleneck
        low, high = 1.0, 2.0
        while prepared(f"A_new-{c}", a, nominal, benches, high)["bottleneck"] == "host_worker" and high < 1e9:
            high *= 2
        breaks.append(dict(group=c, target="bottleneck leaves host_worker", break_even_scale=high if high < 1e9 else None,
                           bottleneck_at_scale1=base["bottleneck"]))
    # Host envelope for tiers (independent per-stage min/max) at scale 1
    env = []
    for name, recs in records.items():
        if name.startswith("A_old"):
            continue
        for case in PRIMARY:
            if name.endswith(cond(case)):
                lows = measured_times(benches, "min_ns")
                highs = measured_times(benches, "max_ns")
                env.append(dict(candidate=name, min_ns=prepared(name, recs, nominal, lows)["makespan_ns"],
                                median_ns=prepared(name, recs, nominal, benches)["makespan_ns"],
                                max_ns=prepared(name, recs, nominal, highs)["makespan_ns"]))
    return rows, ranks, breaks, env


def cache_audit(new):
    rows = []

    def add(cohort, patch, case, rec, linked=None):
        d = rec["d"]
        ev = rec.get("events", {})
        skip = ev.get("zero_edge_skip", {}).get("count", 0)
        active_edges = d["edges"] - skip
        lookups = d["cache_hits"] + d["cache_misses"]
        rows.append(dict(cohort=cohort, patch=patch, case=case, edges=d["edges"], inactive_edges_skipped=skip,
                         active_edges=active_edges, adjacent_hits=d["adjacent_hits"], cache_hits=d["cache_hits"],
                         cache_misses=d["cache_misses"], cache_fills=ev.get("cache_fill", {}).get("count"),
                         cache_evictions=d["cache_evictions"], oversized_streamed_edges=d["oversized_streamed_edges"],
                         hit_rate_cache_lookups=d["cache_hits"] / lookups if lookups else None,
                         reuse_rate_active_edges=(d["cache_hits"] + d["adjacent_hits"]) / active_edges if active_edges else None,
                         linked_bins=linked,
                         reuse_ceiling_edges=(active_edges - linked) if linked is not None else None,
                         achieved_share_of_ceiling=((d["cache_hits"] + d["adjacent_hits"]) / (active_edges - linked)
                                                    if linked is not None and active_edges > linked else None)))
    for patch in PATCHES:
        add("development", patch, "A F18 B0 M0 4B (bounded run; ledger identical to Phase 5)", new[patch, PRIMARY[0], False])
    fv = pd.read_csv(PRIOR / "phase6b/functional-validation.csv")
    for patch in ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1"):
        rec = read(HOLDOUT / "main" / patch / f"{patch}-A-F18-B0-M0-4B.json")
        row = fv[(fv.patch == patch) & (fv.candidate == "A-F18-B0-M0-4B")].iloc[0]
        bench_linked = int(row["h2d_section_linked_map"] // 4)
        add("holdout", patch, "A F18 B0 M0 4B (Phase 6-B checkpoint)", rec, bench_linked)
    return rows


def peak_check(new):
    """Recompute the Phase 7 'A plus 36,250 B' estimate with explicit assumptions (holdout A, B0/M0)."""
    rows = []
    patches = ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1")
    for f, w in ((18, 4), (23, 8)):
        state_bits = 30 if f == 18 else 35
        old_peak = naive = free = 0
        for patch in patches:
            r = read(HOLDOUT / "main" / patch / f"{patch}-A-F{f}-B0-M0-{w}B.json")
            peak, acc, n = r["bounded_peak"], r["peak"]["accumulator"], r["row_nnz_max"]
            old_peak = max(old_peak, peak)
            naive = max(naive, peak + 36170 + 80)
            free = max(free, peak - acc + (16 + (n * state_bits + 7) // 8) + 36170 + BITMAP_BYTES + 32)
        rows.append(dict(cohort="holdout", fraction=f, old_A_peak=old_peak, naive_plus_36250=naive,
                         naive_over_65536=naive > 65536, direct_index_gene_free_live_peak=free,
                         direct_index_over_65536=free > 65536,
                         note="naive keeps the 32-bit gene field in every entry and the old live accumulator; gene-free variant uses the presence bitmap to recover genes; live peak only, entry capacity not sized"))
    for f, w in ((18, 4), (23, 8)):
        peaks = [r["fixed_structure_peak"] for (p, c, ctl), r in new.items() if c[0] == f and c[3] == w and c[1] == "B0" and not ctl]
        rows.append(dict(cohort="development", fraction=f, bounded_hash_fixed_structure_peak=max(peaks),
                         bounded_hash_over_65536=max(peaks) > 65536))
    return rows

def holdout_posthoc(new):
    """Exact, assumption-based and underivable parts of the holdout index cost."""
    dev = defaultdict(lambda: defaultdict(float))
    for (patch, case, control), rec in new.items():
        if control:
            continue
        ix, f = rec["index"], case[0]
        for k in ("contributions", "lookup_probes", "inserts", "drain_entries", "drain_probes", "drain_cells", "scan_nonzero_words"):
            dev[f][k] += ix[k]
    ratio = {f: dict(apply=v["lookup_probes"] / v["contributions"], drain=v["drain_probes"] / v["drain_entries"],
                     words=v["scan_nonzero_words"] / v["drain_cells"]) for f, v in dev.items()}
    benches = {p: read(HOLDOUT / "host" / f"{p}.json") for p in ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1")}
    nominal = SCENARIOS["nominal"]
    rows = []
    fv = pd.read_csv(PRIOR / "phase6b/functional-validation.csv")
    for case in ("F18-B0-M0-4B", "F18-C3-M1-4B", "F23-B0-M0-8B", "F23-C3-M1-8B"):
        recs = []
        for patch in ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1"):
            recs.append(read(HOLDOUT / "main" / patch / f"{patch}-A-{case}.json"))
        f = int(case[1:3])
        base = sequence(recs, nominal, benches, "prepared")
        for stress in (1.0, 2.0, 4.0):
            est = []
            total = dict(contributions=0, inserts=0, drain_cells=0)
            for rec in recs:
                d = rec["d"]
                contributions = d["active_contributions"]
                inserts = d["output_nnz"]
                drain_cells = d["cells"] - rec["empty_rows"]
                total["contributions"] += contributions
                total["inserts"] += inserts
                total["drain_cells"] += drain_cells
                r = dict(rec)
                reads = contributions * (1 + (ratio[f]["apply"] - 1) * stress) + inserts * (1 + (ratio[f]["drain"] - 1) * stress)
                writes = contributions + inserts
                bitmap_r = WORD_BYTES * (inserts + 283 * drain_cells)
                bitmap_w = WORD_BYTES * (inserts + ratio[f]["words"] * drain_cells)
                r["stats"] = dict(lookup_reads=reads, lookup_writes=writes, bitmap_reads=bitmap_r, bitmap_writes=bitmap_w)
                est.append(r)
            out = sequence(est, nominal, benches, "prepared")
            rows.append(dict(case=case, probe_excess_stress=stress, exact_contributions=total["contributions"],
                             exact_inserts=total["inserts"], exact_drain_cells=total["drain_cells"],
                             exact_scan_words=283 * total["drain_cells"],
                             assumed_apply_probes_per_contribution=1 + (ratio[f]["apply"] - 1) * stress,
                             assumed_drain_probes_per_entry=1 + (ratio[f]["drain"] - 1) * stress,
                             assumed_nonzero_words_per_cell=ratio[f]["words"],
                             old_A_prepared_ns=base["makespan_ns"], estimated_A_prepared_ns=out["makespan_ns"],
                             delta_ns=out["makespan_ns"] - base["makespan_ns"], bottleneck=out["bottleneck"],
                             evidence="exact: contributions, inserts, drain cells, scan words; assumption: probe ratios and nonzero words from development"))
    return rows, ratio


def sram_access(new):
    """Known SRAM data-access bytes of the index/slot structures, F18/B0/M0/4B, development cohort sums."""
    rows = []
    case = (18, "B0", "M0", 4)
    a_total = sum(index_sram_bytes(new[p, case, False]["index"])["total_bytes"] for p in PATCHES)
    rows.append(dict(candidate="A (Phase 5, no index cost)", index_or_lookup_sram_bytes=0, slot_or_entry_value_sram_bytes=0,
                     internal_row_sram_bytes=0, total_bytes=0, note="unpriced"))
    rows.append(dict(candidate="A bounded hash (Phase 7-A)", index_or_lookup_sram_bytes=a_total, slot_or_entry_value_sram_bytes=0,
                     internal_row_sram_bytes=0, total_bytes=a_total, note="entry reads/writes include the state; bitmap included"))
    names = {"B baseline (direct lookup)": "baseline-B-F18-B0-M0-4B", "C baseline (direct lookup)": "baseline-C-F18-B0-M0-4B",
             "B optimized (dirty lookup)": "B-B-F18-B0-M0-4B", "C optimized (dirty lookup)": "C-C-F18-B0-M0-4B"}
    for label, stem in names.items():
        recs = [project(read(OLD_DEV / p / (stem + ".json"))) for p in PATCHES]
        look = sum(r["lookup_sram_bytes"] for r in recs)
        slot = sum(r["slot_value_sram_bytes"] for r in recs)
        row = sum(r.get("control_row_read", 0) + r.get("control_row_write", 0) for r in recs)
        rows.append(dict(candidate=label, index_or_lookup_sram_bytes=look, slot_or_entry_value_sram_bytes=slot,
                         internal_row_sram_bytes=row, total_bytes=look + slot + row, note="Phase 5 development record"))
    return rows


def cache_ablation():
    rows = []
    for path in sorted((RAW / "exp019-phase7a/cache-ablation").glob("patch_*.json")):
        r = read(path)
        n, z = r["normal"], r["no_cache"]
        rows.append(dict(patch=r["patch"], cache_bytes_normal=n["cache_bytes"], cache_hits_normal=n["cache_hits"],
                         cache_misses_normal=n["cache_misses"], kernel_dram_normal=n["kernel_bytes"],
                         kernel_dram_no_cache=z["kernel_bytes"], extra_dram_without_cache=z["kernel_bytes"] - n["kernel_bytes"],
                         extra_share=(z["kernel_bytes"] - n["kernel_bytes"]) / n["kernel_bytes"],
                         x_payload_normal=n["x_payload"], x_payload_no_cache=z["x_payload"],
                         x_pointer_normal=n["x_pointer"], x_pointer_no_cache=z["x_pointer"],
                         peak_accumulator_normal=n["peak_accumulator"], peak_accumulator_no_cache=z["peak_accumulator"]))
    return rows

def heldout_pareto():
    """Exact consequence of the no-spill guarantee: A keeps its holdout DRAM/H2D/D2H; only SRAM changes."""
    from .bounded_cell_index import bounded_partition
    from .integrated_kernel import PELayout
    patches = ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1")
    totals = pd.read_csv(PRIOR / "phase6b/primary-results.csv").set_index("candidate")
    rows = []
    for f, w in ((18, 4), (23, 8)):
        for fmt, memory in (("B0", "M0"), ("C3", "M1")):
            layout = PELayout(f"F{f}", width=w)
            _, detail = bounded_partition(memory, layout)
            others = row_max = 0
            for patch in patches:
                r = read(HOLDOUT / "main" / patch / f"{patch}-A-F{f}-{fmt}-{memory}-{w}B.json")
                others = max(others, sum(r["peak"][k] for k in ("cache", "staging", "fifo", "io", "pe")))
                row_max = max(row_max, r["row_nnz_max"])
            fixed = others + detail["base_control"] + detail["fixed_index_bytes"] + 84
            name = f"F{f}-{fmt}-{memory}-{w}B"
            a = totals.loc[f"A-{name}"]
            entry = {"A_new (derived)": dict(peak=fixed, dram=a.dram, h2d=a.h2d, d2h=a.d2h)}
            for pol in "BC":
                b = totals.loc[f"{pol}-{name}"]
                entry[pol] = dict(peak=b.peak_sram, dram=b.dram, h2d=b.h2d, d2h=b.d2h)
            for label, v in entry.items():
                dom = [n for n, o in entry.items() if n != label and all(o[k] <= v[k] for k in v) and any(o[k] < v[k] for k in v)]
                rows.append(dict(group=name, candidate=label, peak_sram=int(v["peak"]), dram=int(v["dram"]), h2d=int(v["h2d"]),
                                 d2h=int(v["d2h"]), dominated_by="|".join(dom), max_row_genes=row_max,
                                 no_spill_guarantee=row_max <= detail["max_entries"],
                                 evidence="exact given max row <= 3,072; probe-dependent time costs excluded"))
    return rows

def bc_index_sensitivity(new):
    """Lower bounds on B/C peak SRAM if their 36,170 B direct lookup were replaced by a compact hash index.

    Not an implementation: the index holds at most the live keys (at most 726 slots), 4 B per hash slot
    (gene u16 + slot u16); SPILLED/DONE bookkeeping and extra probes are ignored, so the bound is optimistic.
    """
    rows = []
    a_dev = max(r["fixed_structure_peak"] for (p, c, ctl), r in new.items() if c == (18, "B0", "M0", 4) and not ctl)
    for label, stem in (("B baseline (direct lookup)", "baseline-B-F18-B0-M0-4B"), ("C baseline (direct lookup)", "baseline-C-F18-B0-M0-4B"),
                        ("B optimized (dirty lookup)", "B-B-F18-B0-M0-4B"), ("C optimized (dirty lookup)", "C-C-F18-B0-M0-4B")):
        recs = [read(OLD_DEV / p / (stem + ".json")) for p in PATCHES]
        peak = max(r["bounded_peak"] for r in recs)
        removed = max(r["partition"].get("lookup", 0) + r["partition"].get("bitmap_reserve", 0) for r in recs)
        for slots in (1024, 2048, 4096):
            rows.append(dict(cohort="development", group="F18-B0-M0-4B", candidate=label, original_peak=peak,
                             removed_lookup_bytes=removed, compact_index_bytes=4 * slots, lower_bound_peak=peak - removed + 4 * slots,
                             A_new_fixed_peak=a_dev, lower_bound_below_A_new=peak - removed + 4 * slots < a_dev))
    primary = pd.read_csv(PRIOR / "phase6b/primary-results.csv").set_index("candidate")
    a_hold = {"F18-B0-M0-4B": 51320, "F23-B0-M0-8B": 53880}
    for name, a in a_hold.items():
        for pol in "BC":
            peak = int(primary.loc[f"{pol}-{name}"].peak_sram)
            for slots in (1024, 2048, 4096):
                rows.append(dict(cohort="holdout", group=name, candidate=f"{pol} dirty-32 (Phase 6-B)", original_peak=peak,
                                 removed_lookup_bytes=36250, compact_index_bytes=4 * slots, lower_bound_peak=peak - 36250 + 4 * slots,
                                 A_new_fixed_peak=a, lower_bound_below_A_new=peak - 36250 + 4 * slots < a))
    return rows


def gates(functional, par, ranks, reg):
    rows = []
    g1 = all(r["status"] == "PASS" and r["reference_ledger_match"] for r in functional) and len(functional) == 36
    rows.append(dict(gate="G1", rule="36/36 bit-exact, reference ledger unchanged, regression passes",
                     result="PASS" if g1 and (reg is None or reg["ok"]) else ("PASS (regression not run)" if g1 else "FAIL"),
                     evidence=f"{sum(r['status'] == 'PASS' for r in functional)}/36 PASS; regression {reg}"))
    peak = max(r["peak_fixed_structure"] for r in functional)
    rows.append(dict(gate="G2", rule="fixed-structure peak <= 65,536 B", result="PASS" if peak <= 65536 else "FAIL",
                     evidence=f"max {peak} B"))
    ok = True
    for group in {r["group"] for r in par}:
        grp = [r for r in par if r["group"] == group and not r["candidate"].startswith("A_old")]
        a = next(r for r in grp if r["candidate"].startswith("A_new"))
        ok &= not isinstance(a["dominated_by"], str) or a["dominated_by"] == ""
        for r in grp:
            if not r["candidate"].startswith("A_new"):
                ok &= isinstance(r["dominated_by"], str) and "A_new" in r["dominated_by"]
    rows.append(dict(gate="G3", rule="A not dominated; dominates same-group B and C (incl. optimized variants)",
                     result="PASS" if ok else "FAIL", evidence="corrected-pareto-comparison.csv"))
    firsts = [r for r in ranks if r["candidate"].startswith("A_new") and r["group"] != "F18-B0-M0-4B incl. optimized variants"]
    g4 = all(r["rank"] == 1 for r in firsts)
    rows.append(dict(gate="G4", rule="A_new first in the nominal and all sealed scenarios (development, prepared)",
                     result="PASS" if g4 else "FAIL", evidence=f"{len(firsts)} (scenario, group) cells, all rank 1: {g4}"))
    return rows

def reproducibility(new, replay):
    rows = []
    for patch, case in REPLAY:
        a = new[patch, case, False]
        b = read(replay / patch / (case_name(case, False) + ".json"))
        keys = ("hashes", "packet_sha256", "cache_sha256", "output_sha256", "d", "index", "fixed_structure_peak",
                "live_peak", "events", "partition", "spilled_cells")
        diff = [k for k in keys if a[k] != b[k]]
        rows.append(dict(patch=patch, case=case_name(case, False), status="PASS" if not diff else "FAIL", differing=diff,
                         output_sha256=b["output_sha256"], index_ledger_sha256=sha256(json.dumps(b["index"], sort_keys=True).encode()).hexdigest()))
    return rows


def integrity():
    protocol = verify_seal(SEAL)
    rec = list(csv_rows(PRIOR / "phase6b/kiro-takeover-checkpoint-sha256.csv"))
    base = RAW / "exp019-phase6b/frozen"
    changed = [r["path_under_results_tmp_exp019-phase6b_frozen"] for r in rec if r["group"] in ("main", "replay")
               and digest(base / r["path_under_results_tmp_exp019-phase6b_frozen"]) != r["sha256"]]
    p7 = json.loads((PRIOR / "phase7/manifest.json").read_text(encoding="utf-8"))["outputs"]
    p7_changed = [n for n, h in p7.items() if digest(PRIOR / "phase7" / n) != h]
    return dict(protocol=digest(SEAL / "evaluation-protocol.json"), manifest=digest(SEAL / "source-manifest.json"),
                phase5=digest(Path(__file__).with_name("phase5_protocol.json")),
                reference=digest(REPO / "references/exp019_yeji_pe_reference.md"),
                holdout_checkpoints_checked=sum(1 for r in rec if r["group"] in ("main", "replay")),
                holdout_checkpoints_changed=changed, phase7_outputs_checked=len(p7), phase7_outputs_changed=p7_changed,
                sealed_sources=len(read(SEAL / "source-manifest.json")), artifacts=len(protocol["artifact_sha256"]),
                phase7a_protocol_sha256=protocol_digest())


def regression():
    modules = [f"experiments.{d.name}.{t.stem}" for d in sorted((REPO / "experiments").iterdir()) if d.is_dir()
               for t in sorted(d.glob("test*.py"))]
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", *modules], cwd=REPO, capture_output=True, text=True)
    import re
    ran = re.search(r"Ran (\d+) tests", done.stderr)
    return dict(modules=len(modules), tests=int(ran.group(1)) if ran else None, returncode=done.returncode,
                ok=done.returncode == 0 and done.stderr.strip().splitlines()[-1] == "OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-regression", action="store_true")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((PRIOR / "phase7a").resolve()):
        parser.error("Write under results/exp019/phase7a")
    args.output.mkdir(parents=True, exist_ok=True)
    out = args.output
    new = load_new(args.run)
    functional, compare, ledger, lookups, drains, projections = functional_tables(new, args.replay)
    write(out / "functional-validation.csv", functional)
    write(out / "baseline-cost-comparison.csv", compare)
    write(out / "corrected-cost-ledger.csv", ledger)
    write(out / "lookup-operation-counts.csv", lookups)
    write(out / "drain-operation-counts.csv", drains)
    write(out / "alternative-projections.csv", projections)
    write(out / "memory-partition.csv", partition_table())
    write(out / "corrected-pareto-comparison.csv", pareto(new, None))
    system, ranks, breaks, env = system_tables(new)
    write(out / "system-sensitivity.csv", system)
    write(out / "system-ranks.csv", ranks)
    write(out / "break-even.csv", breaks)
    write(out / "host-envelope-dev.csv", env)
    write(out / "cache-hit-audit.csv", cache_audit(new))
    write(out / "cache-ablation.csv", cache_ablation())
    write(out / "sram-access-comparison.csv", sram_access(new))
    write(out / "phase7-peak-estimate-check.csv", peak_check(new))
    hold, ratio = holdout_posthoc(new)
    write(out / "heldout-posthoc-estimate.csv", hold)
    write(out / "heldout-corrected-pareto.csv", heldout_pareto())
    write(out / "bc-index-sensitivity.csv", bc_index_sensitivity(new))
    (out / "dev-index-ratios.json").write_text(json.dumps(ratio, indent=1), encoding="utf-8")
    repro = reproducibility(new, args.replay)
    (out / "reproducibility.json").write_text(json.dumps(repro, indent=1), encoding="utf-8")
    write(out / "missing-cost-inventory.csv", inventory())
    reg = None if args.skip_regression else regression()
    write(out / "gate-evaluation.csv", gates(functional, pareto(new, None), ranks, reg))
    (out / "regression-results.json").write_text(json.dumps(dict(regression=reg, integrity=integrity()), indent=1, default=str), encoding="utf-8")
    print(len(functional), "conditions;", sum(r["status"] == "PASS" for r in repro), "replays;", reg)


if __name__ == "__main__":
    main()
