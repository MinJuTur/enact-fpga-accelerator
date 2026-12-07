"""Phase 8-A analysis: tables over the 54 executed holdout A conditions and the preserved Phase 6-B B/C records."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

import pandas as pd

from .bounded_cell_index import bounded_partition, entry_bits
from .cost_model import deterministic_timeline, sequence
from .evaluation_protocol import digest, verify_seal
from .integrated_kernel import PELayout, capacity
from .phase5 import PRIOR, RAW, REPO, read
from .phase6a import csv_rows
from .phase6b import SEAL, matrix_rows
from .phase7a_report import SCALES, index_sram_bytes, model_stats, new_record
from .phase8a import HOST6B, MAIN6B, PHASE7A_SOURCES, REPLAY_CASES, protocol_digest
from .phase8a_fixtures import CASES, run_fixture
from .summarize_heldout import measured_times

P6B = PRIOR / "phase6b"
P7A = PRIOR / "phase7a"
PATCHES = ("patch_1_5", "patch_2_2", "patch_6_3", "patch_2_1", "patch_6_1", "patch_5_1")
SCENARIOS = read(SEAL / "evaluation-protocol.json")["model"]["scenarios"]
NOMINAL = SCENARIOS["nominal"]
UP_SCALES = (2.0, 4.0, 8.0, 16.0, 32.0)


def write(path, rows):
    rows = list(rows)
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def label(row):
    return row["case_id"].removeprefix(row["patch"] + "-")


def load(raw):
    rows = [r for r in matrix_rows() if r["interface"] == "A"]
    out = {}
    for r in rows:
        out[r["case_id"]] = (r, read(raw / r["patch"] / (r["case_id"] + ".json")))
    return rows, out


def percentile(hist, q):
    items = sorted((int(k), v) for k, v in hist.items())
    total = sum(v for _, v in items)
    need, acc = q * total, 0
    for k, v in items:
        acc += v
        if acc >= need:
            return k
    return items[-1][0]


def pooled(hists):
    out = defaultdict(int)
    for h in hists:
        for k, v in h.items():
            out[int(k)] += v
    return out


def hist_row(hist):
    hist = {int(k): v for k, v in hist.items()}
    total = sum(hist.values())
    mean = sum(k * v for k, v in hist.items()) / total
    row = dict(count=total, mean=mean, p50=percentile(hist, .5), p90=percentile(hist, .9), p99=percentile(hist, .99),
               p999=percentile(hist, .999), max=max(int(k) for k in hist))
    for t in (1, 2, 4, 8, 16):
        row[f"share_probes_gt_{t}"] = sum(v for k, v in hist.items() if int(k) > t) / total
    return row


def functional(recs):
    rows = []
    for cid, (row, r) in recs.items():
        ix = r["index"]
        rows.append(dict(order=row["order"], patch=r["patch"], case_id=cid, role=row["role"], fraction=row["fraction"],
                         format=row["format"], memory=row["memory"], state_width=row["state_width"], status=r["status"],
                         overflow=r["overflow"], empty_rows=r["empty_rows"], row_nnz_max=r["row_nnz_max"],
                         peak_active_entries=ix["peak_entries"], spilled_cells=r["spilled_cells"],
                         inserts_equal_output_entries=ix["inserts"] == r["d"]["output_nnz"],
                         **{f"csr_{k}": v for k, v in r["hashes"].items()}, output_sha256=r["output_sha256"],
                         reference_ledger_match=r["reference_ledger_match"], compared_with_phase6b="|".join(r["compared_with_phase6b"]),
                         peak_live=r["live_peak"], peak_fixed_structure=r["fixed_structure_peak"], wall_s=round(r["wall_ns"] / 1e9, 1)))
    return rows


def memory_rows(recs):
    rows = []
    for cid, (row, r) in recs.items():
        p, d = r["partition"], r["peak"]
        io_peak = d["io"] + 84
        regions = dict(cache=(d["cache"], p["cache"]), staging=(d["staging"], p["staging"]), fifo=(d["fifo"], p["fifo"]),
                       io=(io_peak, p["io"]), pe=(d["pe"], p["pe"]))
        rows.append(dict(
            case_id=cid, role=row["role"], total_reserved=p["total"], table_bytes=p["table_bytes"], bitmap_bytes=p["bitmap_bytes"],
            index_control_bytes=p["index_control_bytes"], fixed_index_bytes=p["fixed_index_bytes"],
            original_accumulator_region=p["original_accumulator_bytes"], unused_accumulator_bytes=p["unused_accumulator_bytes"],
            live_row_limit_bytes=p["live_row_limit_bytes"], peak_live_accumulator=d["accumulator"],
            accumulator_live_margin=p["live_row_limit_bytes"] - d["accumulator"], **{f"peak_{k}": v[0] for k, v in regions.items()},
            **{f"limit_{k}": v[1] for k, v in regions.items()}, **{f"margin_{k}": v[1] - v[0] for k, v in regions.items()},
            others_peak=r["others_peak"], peak_fixed_structure=r["fixed_structure_peak"],
            margin_fixed_structure=65536 - r["fixed_structure_peak"], peak_live_total=r["live_peak"],
            margin_live_total=65536 - r["live_peak"], peak_active_entries=r["index"]["peak_entries"],
            peak_load_factor=r["index"]["peak_entries"] / r["index"]["slots"], entry_limit=r["index"]["max_entries"],
            entry_margin=r["index"]["max_entries"] - r["index"]["peak_entries"],
            regions_eligible=all(v[0] <= v[1] for v in regions.values()) and r["fixed_structure_peak"] <= 65536))
    return rows


def probe_rows(recs):
    rows, groups = [], defaultdict(list)
    for cid, (row, r) in recs.items():
        ix = r["index"]
        h = hist_row(r["apply_probe_histogram"])
        assert h["count"] == ix["contributions"]
        rows.append(dict(scope="condition", case_id=cid, patch=r["patch"], fraction=row["fraction"], format=row["format"],
                         memory=row["memory"], width=row["state_width"], contributions=ix["contributions"], hits=ix["hits"],
                         inserts=ix["inserts"], probes=ix["lookup_probes"], peak_active_entries=ix["peak_entries"],
                         peak_load_factor=ix["peak_entries"] / ix["slots"], **h))
        groups[row["fraction"]].append(r["apply_probe_histogram"])
    for f, hs in groups.items():
        rows.append(dict(scope=f"pooled F{f}", **hist_row(pooled(hs))))
    return rows


def drain_rows(recs):
    rows, groups = [], defaultdict(list)
    for cid, (row, r) in recs.items():
        ix, d = r["index"], r["d"]
        h = hist_row(r["drain_probe_histogram"])
        assert h["count"] == ix["drain_entries"] + ix["precheck_lookups"] + ix["flush_entries"]
        rows.append(dict(scope="condition", case_id=cid, patch=r["patch"], cells=d["cells"], drain_cells=ix["drain_cells"],
                         empty_cells=d["cells"] - ix["drain_cells"], scan_words=ix["drain_scan_words"],
                         scan_words_equal_283_per_cell=ix["drain_scan_words"] == 283 * ix["drain_cells"],
                         nonzero_words=ix["scan_nonzero_words"], nonzero_words_per_cell=ix["scan_nonzero_words"] / max(1, ix["drain_cells"]),
                         entries=ix["drain_entries"], output_records=d["output_nnz"], clears=ix["drain_clears"],
                         drain_probes=ix["drain_probes"], flushes=ix["flushes"], stale_checks=ix["stale_checks"],
                         **{f"probe_{k}": v for k, v in h.items()}))
        groups[row["fraction"]].append(r["drain_probe_histogram"])
    for f, hs in groups.items():
        rows.append(dict(scope=f"pooled F{f}", **{f"probe_{k}": v for k, v in hist_row(pooled(hs)).items()}))
    return rows


def packed_aligned(recs):
    rows = []
    for memory in ("M0", "M1"):
        for f, w in ((18, 4), (23, 8), (23, 5)):
            layout = PELayout(f"F{f}", width=w)
            base = capacity(memory)
            _, d = bounded_partition(memory, layout)
            access = (entry_bits(layout) + 7) // 8
            aligned_table = 4096 * access
            peaks = [r["fixed_structure_peak"] for cid, (row, r) in recs.items()
                     if row["fraction"] == f and row["state_width"] == w and row["memory"] == memory]
            packed_peak = max(peaks) if peaks else None
            delta = aligned_table - d["table_bytes"]
            aligned_fixed = aligned_table + d["bitmap_bytes"] + d["index_control_bytes"]
            rows.append(dict(memory=memory, fraction=f, external_width=w, entry_logical_bits=entry_bits(layout),
                             entry_access_bytes=access, reserved_bits_per_aligned_entry=access * 8 - entry_bits(layout),
                             packed_table_bytes=d["table_bytes"], aligned_table_bytes=aligned_table,
                             table_difference=delta, packed_fixed_index_bytes=d["fixed_index_bytes"],
                             aligned_fixed_index_bytes=aligned_fixed, original_accumulator_region=base.accumulator,
                             packed_unused=d["unused_accumulator_bytes"], aligned_unused=base.accumulator - aligned_fixed,
                             aligned_fits_accumulator_region=aligned_fixed <= base.accumulator,
                             aligned_live_limit_3072_entries=16 + 3072 * access,
                             aligned_live_limit_fits_table=16 + 3072 * access <= aligned_table,
                             measured_max_fixed_structure_peak_packed=packed_peak,
                             aligned_fixed_structure_peak=None if packed_peak is None else packed_peak + delta,
                             aligned_peak_within_65536=None if packed_peak is None else packed_peak + delta <= 65536,
                             note="aligned entries are a storage sensitivity, not the executed representation; the executed model counts bit-packed capacity and 8/9 B accesses"))
    return rows


def old_records():
    rows = [r for r in matrix_rows()]
    return {r["case_id"]: read(MAIN6B / r["patch"] / (r["case_id"] + ".json")) for r in rows}


def comparison(recs, primary, old):
    """Corrected 12-candidate comparison and the two Pareto definitions."""
    frozen = {(r["interface"], r["memory"]): r for r in csv_rows(SEAL / "frozen-memory-partitions.csv")}
    bc = primary.set_index("candidate")
    out, par1, par2 = [], [], []
    names = [(f, fmt, mem, w) for f, w in ((18, 4), (23, 8)) for fmt, mem in (("B0", "M0"), ("C3", "M1"))]
    for f, fmt, mem, w in names:
        group = f"F{f}-{fmt}-{mem}-{w}B"
        sel = [r for cid, (row, r) in recs.items() if row["role"] == "primary" and (row["fraction"], row["format"], row["memory"], row["state_width"]) == (f, fmt, mem, w)]
        assert len(sel) == 6
        a_peak = max(r["fixed_structure_peak"] for r in sel)
        a_live = max(r["live_peak"] for r in sel)
        a_res = sel[0]["partition"]["reserved_used"]
        a = dict(peak=a_peak, reserved=a_res, dram=sum(r["d"]["kernel_bytes"] + r["d"]["map_lookup_bytes"] for r in sel),
                 h2d=sum(r["d"]["h2d_bytes"] for r in sel), d2h=sum(r["d"]["d2h_bytes"] for r in sel))
        out.append(dict(candidate=f"A_new-{group}", interface="A (bounded index)", fixed_structure_peak=a_peak, live_peak=a_live,
                        reserved_in_use=a_res, dram=a["dram"], h2d=a["h2d"], d2h=a["d2h"],
                        sram_access_bytes=sum(index_sram_bytes(r["index"])["total_bytes"] for r in sel),
                        spills=sum(r["spilled_cells"] for r in sel), row_spill_cells=0))
        entries = {"A_new": a}
        for pol in "BC":
            b = bc.loc[f"{pol}-{group}"]
            unused = int(frozen[(pol, mem)]["unused"])
            e = dict(peak=int(b.peak_sram), reserved=65536 - unused, dram=int(b.dram), h2d=int(b.h2d), d2h=int(b.d2h))
            entries[pol] = e
            out.append(dict(candidate=f"{pol}-{group}", interface=f"{pol} (Phase 6-B)", fixed_structure_peak=e["peak"],
                            live_peak=e["peak"], reserved_in_use=e["reserved"], dram=e["dram"], h2d=e["h2d"], d2h=e["d2h"],
                            sram_access_bytes=int(b.known_sram_data_access_bytes), spills=int(b.spills),
                            row_spill_cells=int(b.row_spill_cells)))
        for tag, keys, target in (("fixed-structure/live peak", ("peak", "dram", "h2d", "d2h"), par1),
                                  ("reserved bytes in use", ("reserved", "dram", "h2d", "d2h"), par2)):
            for n, v in entries.items():
                dom = [m for m, o in entries.items() if m != n and all(o[k] <= v[k] for k in keys) and any(o[k] < v[k] for k in keys)]
                target.append(dict(definition=tag, group=group, candidate=n, sram_metric=v[keys[0]], dram=v["dram"], h2d=v["h2d"],
                                   d2h=v["d2h"], dominated_by="|".join(dom)))
    return out, par1 + par2


def model_ops(ix):
    m = model_stats(ix)
    return m["lookup_reads"] + m["lookup_writes"] + (m["bitmap_reads"] + m["bitmap_writes"]) / 8


def baseline_vs_new(recs, old):
    rows = []
    for cid, (row, r) in recs.items():
        o = old[cid]
        rows.append(dict(case_id=cid, role=row["role"], old_dram=o["d"]["kernel_bytes"] + o["d"]["map_lookup_bytes"],
                         new_dram=r["d"]["kernel_bytes"] + r["d"]["map_lookup_bytes"],
                         dram_equal=o["d"]["kernel_bytes"] + o["d"]["map_lookup_bytes"] == r["d"]["kernel_bytes"] + r["d"]["map_lookup_bytes"],
                         h2d_equal=o["d"]["h2d_bytes"] == r["d"]["h2d_bytes"], d2h_equal=o["d"]["d2h_bytes"] == r["d"]["d2h_bytes"],
                         packet_equal=o["packet_sha256"] == r["packet_sha256"], output_equal=o["output_sha256"] == r["output_sha256"],
                         cache_trace_equal=o["cache_sha256"] == r["cache_sha256"], csr_equal=o["hashes"] == r["hashes"],
                         old_peak_live=o["bounded_peak"], new_peak_live=r["live_peak"], new_peak_fixed_structure=r["fixed_structure_peak"],
                         fixed_minus_old_live=r["fixed_structure_peak"] - o["bounded_peak"],
                         old_index_sram_bytes=0, new_index_sram_bytes=index_sram_bytes(r["index"])["total_bytes"],
                         model_ops=model_ops(r["index"]),
                         old_kernel_ns_checkpoint=o["kernel_ns"], new_kernel_ns_checkpoint=r["kernel_ns"]))
    return rows


def traffic(recs):
    rows = []
    for cid, (row, r) in recs.items():
        ix = r["index"]
        rows.append(dict(case_id=cid, patch=r["patch"], role=row["role"], h2d=r["d"]["h2d_bytes"], d2h=r["d"]["d2h_bytes"],
                         kernel_expanded=r["d"]["kernel_bytes"] + r["d"]["map_lookup_bytes"], spill_events=r["d"]["spill_events"],
                         reload_events=r["d"]["reload_events"], cache_hits=r["d"]["cache_hits"], cache_misses=r["d"]["cache_misses"],
                         entry_bytes=ix["entry_bytes"], **index_sram_bytes(ix),
                         contributions=ix["contributions"], inserts=ix["inserts"], probes=ix["lookup_probes"],
                         drain_entries=ix["drain_entries"], drain_probes=ix["drain_probes"], scan_words=ix["drain_scan_words"],
                         nonzero_words=ix["scan_nonzero_words"], precheck_lookups=ix["precheck_lookups"], flushes=ix["flushes"]))
    return rows


def group_records(recs):
    out = defaultdict(list)
    for patch in PATCHES:
        for cid, (row, r) in recs.items():
            if row["patch"] == patch:
                out[label(row)].append(r)
    return out


def sequence_for(name, records, scenario, benches, boundary, scale=1.0):
    return sequence([new_record(r, scale) for r in records], scenario, benches, boundary)


def system(recs):
    benches = {p: read(HOST6B / f"{p}.json") for p in PATCHES}
    groups = group_records(recs)
    old = pd.read_csv(P6B / "bandwidth-sensitivity.csv")
    rows = []
    for name, records in groups.items():
        for scenario, rates in SCENARIOS.items():
            for boundary in ("prepared", "raw"):
                n = sequence_for(name, records, rates, benches, boundary)
                o = old[(old.candidate == name) & (old.scenario == scenario) & (old.boundary == boundary)].iloc[0]
                rows.append(dict(candidate=f"A_new-{name}", reference=name, scenario=scenario, boundary=boundary,
                                 makespan_ns=n["makespan_ns"], first_ns=n["first_ns"], patches_per_s=n["patches_per_s"],
                                 kernel_ns=n["kernel_ns"], prep_ns=n["prep_ns"], post_ns=n["post_ns"], bottleneck=n["bottleneck"],
                                 utilization=json.dumps(n["utilization"]), old_A_makespan_ns=o.makespan_ns, delta_ns=n["makespan_ns"] - o.makespan_ns,
                                 old_A_kernel_ns=o.kernel_ns))
    frame = pd.DataFrame(rows)
    primary = old[(old.role == "primary")]
    ranks = []
    for scenario in SCENARIOS:
        for boundary in ("prepared", "raw"):
            pool = [dict(candidate=r.candidate, makespan_ns=r.makespan_ns, kind="B/C Phase 6-B") for r in
                    primary[(primary.scenario == scenario) & (primary.boundary == boundary) & ~primary.candidate.str.startswith("A-")].itertuples()]
            pool += [dict(candidate=r.candidate, makespan_ns=r.makespan_ns, kind="A bounded") for r in
                     frame[(frame.scenario == scenario) & (frame.boundary == boundary) & frame.reference.isin(
                         [c for c in primary.candidate.unique() if c.startswith("A-")])].itertuples()]
            for i, r in enumerate(sorted(pool, key=lambda x: (x["makespan_ns"], x["candidate"])), 1):
                ranks.append(dict(scenario=scenario, boundary=boundary, rank=i, **r))
    return frame, pd.DataFrame(ranks), benches, groups


def intervals(groups, benches):
    lows, highs = measured_times(benches, "min_ns"), measured_times(benches, "max_ns")
    unc = pd.read_csv(P6B / "uncertainty-analysis.csv")
    rows = []
    for name, records in groups.items():
        if not any(r["row"]["role"] == "primary" for r in records[:1]):
            continue
        for boundary in ("prepared", "raw"):
            lo = sequence_for(name, records, NOMINAL, lows, boundary)["makespan_ns"]
            md = sequence_for(name, records, NOMINAL, benches, boundary)["makespan_ns"]
            hi = sequence_for(name, records, NOMINAL, highs, boundary)["makespan_ns"]
            rows.append(dict(candidate=f"A_new-{name}", boundary=boundary, min_ns=lo, median_ns=md, max_ns=hi))
    for r in unc[unc.candidate.str.match(r"^[BC]-F(18|23)-(B0-M0|C3-M1)-(4|8)B$")].itertuples():
        rows.append(dict(candidate=r.candidate, boundary=r.boundary, min_ns=r.min_ns, median_ns=r.median_ns, max_ns=r.max_ns))
    frame = pd.DataFrame(rows)
    tiers = []
    for boundary in ("prepared", "raw"):
        sub = frame[frame.boundary == boundary].reset_index(drop=True)
        parent = list(range(len(sub)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for i in range(len(sub)):
            for j in range(i + 1, len(sub)):
                if max(sub.min_ns[i], sub.min_ns[j]) <= min(sub.max_ns[i], sub.max_ns[j]):
                    parent[find(i)] = find(j)
        clusters = defaultdict(list)
        for i in range(len(sub)):
            clusters[find(i)].append(i)
        ordered = sorted(clusters.values(), key=lambda g: min(sub.median_ns[i] for i in g))
        for k, g in enumerate(ordered, 1):
            for i in g:
                tiers.append(dict(boundary=boundary, candidate=sub.candidate[i], min_ns=sub.min_ns[i], median_ns=sub.median_ns[i],
                                  max_ns=sub.max_ns[i], overlap_tier=k))
    return pd.DataFrame(tiers)


def sensitivity(groups, benches):
    bw = pd.read_csv(P6B / "bandwidth-sensitivity.csv")
    nominal = bw[(bw.scenario == "nominal") & (bw.boundary == "prepared") & (bw.role == "primary")]
    rows, breaks = [], []
    for name, records in groups.items():
        if records[0]["row"]["role"] != "primary":
            continue
        for scale in SCALES + UP_SCALES:
            r = sequence_for(name, records, NOMINAL, benches, "prepared", scale)
            rows.append(dict(candidate=f"A_new-{name}", index_scale=scale, makespan_ns=r["makespan_ns"], kernel_ns=r["kernel_ns"],
                             bottleneck=r["bottleneck"]))
        group = name.split("-", 1)[1]
        targets = {pol: nominal[nominal.candidate == f"{pol}-{group}"].makespan_ns.iloc[0] for pol in "BC"}
        for pol, target in targets.items():
            high = 1.0
            while sequence_for(name, records, NOMINAL, benches, "prepared", high)["makespan_ns"] < target and high < 1e9:
                high *= 2
            low = high / 2 if high > 1 else 1.0
            for _ in range(40):
                mid = (low + high) / 2
                if sequence_for(name, records, NOMINAL, benches, "prepared", mid)["makespan_ns"] < target:
                    low = mid
                else:
                    high = mid
            breaks.append(dict(candidate=f"A_new-{name}", versus=f"{pol}-{group}", target_ns=target,
                               break_even_index_scale=high if high < 1e9 else None))
        high = 1.0
        while sequence_for(name, records, NOMINAL, benches, "prepared", high)["bottleneck"] == "host_worker" and high < 1e9:
            high *= 2
        breaks.append(dict(candidate=f"A_new-{name}", versus="bottleneck leaves host_worker", break_even_index_scale=high))
    return pd.DataFrame(rows), pd.DataFrame(breaks)


def estimate_vs_execution(recs, system_frame):
    est = pd.read_csv(P7A / "heldout-posthoc-estimate.csv")
    ratios = json.loads((P7A / "dev-index-ratios.json").read_text(encoding="utf-8"))
    rows = []
    for case in ("F18-B0-M0-4B", "F18-C3-M1-4B", "F23-B0-M0-8B", "F23-C3-M1-8B"):
        sel = [r for cid, (row, r) in recs.items() if row["role"] == "primary" and label(row) == f"A-{case}"]
        ix = defaultdict(float)
        for r in sel:
            for k in ("contributions", "lookup_probes", "inserts", "drain_entries", "drain_probes", "drain_cells", "drain_scan_words",
                      "scan_nonzero_words"):
                ix[k] += r["index"][k]
        f = int(case[1:3])
        actual_ms = system_frame[(system_frame.reference == f"A-{case}") & (system_frame.scenario == "nominal") & (system_frame.boundary == "prepared")].iloc[0]
        for e in est[est.case == case].itertuples():
            rows.append(dict(case=case, probe_excess_stress=e.probe_excess_stress,
                             exact_contributions_estimated=e.exact_contributions, exact_contributions_executed=int(ix["contributions"]),
                             exact_inserts_estimated=e.exact_inserts, exact_inserts_executed=int(ix["inserts"]),
                             exact_drain_cells_estimated=e.exact_drain_cells, exact_drain_cells_executed=int(ix["drain_cells"]),
                             exact_scan_words_estimated=e.exact_scan_words, exact_scan_words_executed=int(ix["drain_scan_words"]),
                             assumed_apply_probes_per_contribution=e.assumed_apply_probes_per_contribution,
                             executed_apply_probes_per_contribution=ix["lookup_probes"] / ix["contributions"],
                             assumed_drain_probes_per_entry=e.assumed_drain_probes_per_entry,
                             executed_drain_probes_per_entry=ix["drain_probes"] / ix["drain_entries"],
                             assumed_nonzero_words_per_cell=e.assumed_nonzero_words_per_cell,
                             executed_nonzero_words_per_cell=ix["scan_nonzero_words"] / ix["drain_cells"],
                             estimated_A_prepared_ns=e.estimated_A_prepared_ns, executed_A_prepared_ns=actual_ms.makespan_ns,
                             estimate_minus_executed_ns=e.estimated_A_prepared_ns - actual_ms.makespan_ns,
                             old_A_prepared_ns=e.old_A_prepared_ns))
    return rows


def fixtures():
    rows = []
    for f, w, fmt, memory in CASES:
        a = run_fixture(f, w, fmt, memory)
        b = run_fixture(f, w, fmt, memory)
        ix = a["ledger"]
        rows.append(dict(fraction=f, width=w, format=fmt, memory=memory, direct_equals_wire=a["direct_equals_wire"],
                         spilled_cells=str(a["spilled_cells"]), external_segments=a["external_segments"],
                         flushes=ix["flushes"], flush_entries=ix["flush_entries"], flush_scan_words=ix["flush_scan_words"],
                         flush_probes=ix["flush_probes"], flush_clears=ix["flush_clears"], precheck_lookups=ix["precheck_lookups"],
                         precheck_probes=ix["precheck_probes"], peak_entries=ix["peak_entries"], entry_limit=ix["max_entries"],
                         indptr=str(a["indptr"]), overflow_keys=a["overflow_keys"], partial_write_bytes=a["partial_write"],
                         partial_read_bytes=a["partial_read"], output_sha256=a["output_sha256"],
                         deterministic_rerun_equal=a["digest"] == b["digest"]))
    return rows


def reproducibility(main, replay):
    rows = []
    for cid in REPLAY_CASES:
        a = read(main / cid.split("-A-")[0] / (cid + ".json"))
        b = read(replay / cid.split("-A-")[0] / (cid + ".json"))
        keys = ("hashes", "packet_sha256", "cache_sha256", "output_sha256", "d", "index", "apply_probe_histogram",
                "drain_probe_histogram", "partition", "events", "fixed_structure_peak", "live_peak", "spilled_cells", "peak")
        diff = [k for k in keys if a[k] != b[k]]
        timeline = lambda r: sha256(json.dumps(deterministic_timeline(new_record(r), NOMINAL), sort_keys=True, default=str).encode()).hexdigest()
        ta, tb = timeline(a), timeline(b)
        rows.append(dict(case_id=cid, status="PASS" if not diff and ta == tb else "FAIL", differing=diff, fixed_host_timeline_equal=ta == tb,
                         output_sha256=b["output_sha256"], index_ledger_sha256=sha256(json.dumps(b["index"], sort_keys=True).encode()).hexdigest(),
                         wall_s_main=round(a["wall_ns"] / 1e9, 1), wall_s_replay=round(b["wall_ns"] / 1e9, 1)))
    return rows


def integrity(main):
    protocol = verify_seal(SEAL)
    rec = list(csv_rows(P6B / "kiro-takeover-checkpoint-sha256.csv"))
    base = RAW / "exp019-phase6b/frozen"
    changed6b = [r["path_under_results_tmp_exp019-phase6b_frozen"] for r in rec if r["group"] in ("main", "replay")
                 and digest(base / r["path_under_results_tmp_exp019-phase6b_frozen"]) != r["sha256"]]
    p7 = read(PRIOR / "phase7/manifest.json")["outputs"]
    p7a = read(P7A / "manifest.json")["outputs"]
    changed7 = [n for n, h in p7.items() if digest(PRIOR / "phase7" / n) != h]
    changed7a = [n for n, h in p7a.items() if digest(P7A / n) != h]
    raw_manifest = read(main / "manifest.json")
    p7a_sources = read(P7A / "manifest.json")["new_sources"]
    src_dir = Path(__file__).parent
    return dict(evaluation_protocol=digest(SEAL / "evaluation-protocol.json"), source_manifest=digest(SEAL / "source-manifest.json"),
                phase5_protocol=digest(src_dir / "phase5_protocol.json"), pe_reference=digest(REPO / "references/exp019_yeji_pe_reference.md"),
                phase7a_protocol_full_sha256=digest(src_dir / "phase7a_protocol.json"),
                phase7a_protocol_matches_phase7a_manifest=digest(src_dir / "phase7a_protocol.json") == read(P7A / "manifest.json")["protocol_sha256"],
                phase8a_protocol_sha256=protocol_digest(), phase8a_protocol_equals_run_manifest=protocol_digest() == raw_manifest["protocol_sha256"],
                sealed_sources=len(read(SEAL / "source-manifest.json")), artifacts=len(protocol["artifact_sha256"]),
                phase6b_checkpoints_checked=sum(1 for r in rec if r["group"] in ("main", "replay")), phase6b_changed=changed6b,
                phase7_outputs_checked=len(p7), phase7_changed=changed7,
                phase7a_outputs_checked=len(p7a), phase7a_changed=changed7a,
                phase7a_sources_unchanged={n: digest(src_dir / n) == h for n, h in p7a_sources.items()},
                run_inputs_equal_sealed={p: raw_manifest["inputs"][p] == protocol["input_fingerprints"][p]["files"] for p in protocol["holdouts"]},
                phase7a_gates={r["gate"]: r["result"] for r in csv_rows(P7A / "gate-evaluation.csv")},
                phase7a_dev_conditions_pass=sum(1 for r in csv_rows(P7A / "functional-validation.csv") if r["status"] == "PASS"),
                phase7a_replays_pass=sum(1 for r in read(P7A / "reproducibility.json") if r["status"] == "PASS"))


def regression():
    modules = [f"experiments.{d.name}.{t.stem}" for d in sorted((REPO / "experiments").iterdir()) if d.is_dir()
               for t in sorted(d.glob("test*.py"))]
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", *modules], cwd=REPO, capture_output=True, text=True)
    ran = re.search(r"Ran (\d+) tests", done.stderr)
    return dict(modules=len(modules), tests=int(ran.group(1)) if ran else None, returncode=done.returncode,
                ok=done.returncode == 0 and done.stderr.strip().splitlines()[-1] == "OK")


def gates(func, mem, par, ranks, tiers, reg, aligned):
    g = []
    ok1 = all(r["status"] == "PASS" and r["reference_ledger_match"] for r in func) and len(func) == 54
    g.append(dict(gate="H1", rule="54/54 bit-exact, reference ledger unchanged, regression passes",
                  result="PASS" if ok1 and (reg is None or reg["ok"]) else "FAIL", evidence=f"{sum(r['status'] == 'PASS' for r in func)}/54; regression {reg}"))
    ok2 = all(r["regions_eligible"] for r in mem) and all(r["aligned_peak_within_65536"] and r["aligned_fits_accumulator_region"] for r in aligned)
    g.append(dict(gate="H2", rule="fixed-structure peak <= 65,536 B (packed and byte-aligned) and region limits",
                  result="PASS" if ok2 else "FAIL", evidence=f"max packed {max(r['peak_fixed_structure'] for r in mem)} B"))
    ok3 = all(r["spilled_cells"] == 0 for r in func) and all(r["entry_margin"] >= 0 for r in mem)
    g.append(dict(gate="H3", rule="peak active entries <= 3,072 everywhere (no spill)", result="PASS" if ok3 else "FAIL",
                  evidence=f"max peak entries {max(r['peak_active_entries'] for r in func)}"))
    for definition in ("fixed-structure/live peak", "reserved bytes in use"):
        sub = [r for r in par if r["definition"] == definition]
        a_ok = all(r["dominated_by"] == "" or r["dominated_by"] != r["dominated_by"] for r in sub if r["candidate"] == "A_new")
        bc_ok = all(isinstance(r["dominated_by"], str) and "A_new" in r["dominated_by"] for r in sub if r["candidate"] != "A_new")
        g.append(dict(gate="H4 (" + definition + ")", rule="A not dominated; same-group B and C dominated",
                      result="PASS" if a_ok and bc_ok else "FAIL", evidence=f"A not dominated: {a_ok}; B/C dominated by A: {bc_ok}"))
    best = {}
    for (s, b), grp in ranks[ranks.boundary == "prepared"].groupby(["scenario", "boundary"]):
        best[s] = grp.sort_values("rank").iloc[0]
    ok5 = all(v["kind"] == "A bounded" for v in best.values())
    prep = tiers[tiers.boundary == "prepared"]
    a_tier = sorted(set(prep[prep.candidate.str.startswith("A_new")].overlap_tier))
    g.append(dict(gate="H5", rule="best prepared candidate is A in all eight scenarios; Host envelope overlap reported",
                  result="PASS" if ok5 else "FAIL", evidence=f"first place is A in {sum(v['kind'] == 'A bounded' for v in best.values())}/8 scenarios; A tiers {a_tier}"))
    return g


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-regression", action="store_true")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((PRIOR / "phase8a").resolve()):
        parser.error("Write under results/exp019/phase8a")
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    rows, recs = load(args.run)
    old = old_records()
    primary = pd.read_csv(P6B / "primary-results.csv")
    func = functional(recs)
    mem = memory_rows(recs)
    aligned = packed_aligned(recs)
    write(out / "functional-validation.csv", func)
    write(out / "memory-occupancy.csv", mem)
    write(out / "lookup-probe-statistics.csv", probe_rows(recs))
    write(out / "drain-costs.csv", drain_rows(recs))
    write(out / "packed-aligned-capacity.csv", aligned)
    write(out / "corrected-traffic-ledger.csv", traffic(recs))
    write(out / "baseline-vs-bounded-a.csv", baseline_vs_new(recs, old))
    comp, par = comparison(recs, primary, old)
    write(out / "corrected-interface-comparison.csv", comp)
    write(out / "corrected-pareto-comparison.csv", par)
    frame, ranks, benches, groups = system(recs)
    frame.to_csv(out / "system-model-results.csv", index=False, encoding="utf-8")
    ranks.to_csv(out / "scenario-ranks.csv", index=False, encoding="utf-8")
    tiers = intervals(groups, benches)
    tiers.to_csv(out / "uncertainty-analysis.csv", index=False, encoding="utf-8")
    sens, breaks = sensitivity(groups, benches)
    sens.to_csv(out / "index-scale-sensitivity.csv", index=False, encoding="utf-8")
    breaks.to_csv(out / "break-even.csv", index=False, encoding="utf-8")
    write(out / "posthoc-estimate-vs-execution.csv", estimate_vs_execution(recs, frame))
    write(out / "forced-fixtures.csv", fixtures())
    repro = reproducibility(args.run, args.replay)
    (out / "reproducibility.json").write_text(json.dumps(dict(phase8a=repro, phase7a=read(P7A / "reproducibility.json")), indent=1, default=str), encoding="utf-8")
    seal = integrity(args.run)
    (out / "seal-verification.json").write_text(json.dumps(seal, indent=1, default=str), encoding="utf-8")
    reg = None if args.skip_regression else regression()
    (out / "regression-results.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")
    write(out / "gate-evaluation.csv", gates(func, mem, par, ranks, tiers, reg, aligned))
    print(len(func), "conditions;", sum(r["status"] == "PASS" for r in repro), "replays;", reg)


if __name__ == "__main__":
    main()
