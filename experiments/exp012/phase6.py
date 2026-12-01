"""Analyze saved EXP-012 records. Does not load biological data or run a model."""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import csv
from hashlib import sha256
from html import escape
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile

from .phase4_report import EVENTS, csv_write, kernel_split, write
from .phase5 import DEVELOPMENT


MODELS = {"temp": "B3 Temp", "direct": "B3 Ordered direct", "fifo": "C FIFO", "lru": "C LRU"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Evidence:
    """Resolve historical identifiers through a hash-checked portable index."""

    def __init__(self, root):
        self.root = root.resolve()
        self.index = json.loads((self.root/"index.json").read_bytes())

    def read(self, logical):
        entry = self.index["files"][logical.as_posix()]
        path = (self.root/entry["path"]).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Evidence entry escapes its root: {logical}")
        data = path.read_bytes()
        if sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Evidence hash mismatch: {logical}")
        return data


def load_records(root, phase, archive, provenance, reader=Path.read_bytes):
    status = root/"scenario-status.json"
    status_bytes = reader(status)
    provenance[status.as_posix()] = sha256(status_bytes).hexdigest()
    audits = {}
    with (ZipFile(archive) if archive is not None else nullcontext()) as package:
        for entry in json.loads(status_bytes):
            assert entry["status"] == "ok", entry["id"]
            folder = root if entry["batch"] == root.name else root/"workers"/entry["batch"]
            path = folder/f"case-{entry['id']}.json"
            data = reader(path)
            if package is not None:
                assert package.read(path.as_posix()) == data, path
            record = json.loads(data)
            patch = entry.get("patch", "patch_3_2")
            if folder not in audits:
                audit = folder/"input-audit.json"
                evidence = reader(audit)
                if package is not None:
                    assert package.read(audit.as_posix()) == evidence, audit
                audits[folder] = json.loads(evidence)["files"]["sha256"]
                provenance[audit.as_posix()] = sha256(evidence).hexdigest()
            input_data = record["input"]
            result, validation = record["result"], record["validation"]
            kernel = result.get("kernel_dram_total_bytes")
            policy = (record["configuration"].get("finalization", "host_symbolic_scatter")
                      if kernel is not None else "legacy_synthetic_reclassification")
            setting = dict(patch=patch, scope=entry["scope"], input_files_sha256=audits[folder],
                           input_fingerprints=input_data, configuration=record["configuration"],
                           effective_output_policy=policy)
            setting_id = sha256(canonical(setting).encode()).hexdigest()
            assert validation["passed"] and validation["canonical"] and validation["statistics_match"]
            assert result["status"] == "ok"
            events = result["events"]
            split = kernel_split(events)
            if kernel is not None:
                assert sum(split.values()) == kernel == result["kernel_payload_bytes"] + result["kernel_metadata_bytes"]
            assert result["pcie"]["h2d_x"] + result["pcie"]["h2d_schedule"] == result["dma_dram"]["dma_preload"]
            assert result["pcie"]["d2h"] == result["dma_dram"]["dma_readback"]
            for bound in ("cache", "staging", "accumulator", "total"):
                assert result["peak"][bound] <= (result["capacity"][bound] or 0)
            key = f"P{phase}-{entry['id']}"
            provenance[path.as_posix()] = sha256(data).hexdigest()
            row = dict(record_id=key, phase=phase, original_id=entry["id"], patch=patch, group=entry["group"],
                       model=entry["model"], order=entry["order"], budget_kib=entry["budget"], scope=entry["scope"],
                       arithmetic=entry["arithmetic"], format=entry["mode"],
                       output_policy=policy,
                       setting_sha256=setting_id, source=path.as_posix(), source_sha256=provenance[path.as_posix()],
                       kernel_dram_bytes=kernel, synthetic_accounted_bytes=result["accounted_kernel_bytes"] if kernel is None else None,
                       kernel_payload_bytes=result["kernel_payload_bytes"], kernel_metadata_bytes=result["kernel_metadata_bytes"],
                       raw_contributions=input_data["raw_contributions"], output_nnz=validation["output_nnz"],
                       kernel_bytes_per_raw_contribution=(kernel/input_data["raw_contributions"] if kernel is not None else None),
                       **result["pcie"], **result["dma_dram"], **split,
                       **{f"{event}_{part}": events.get(event, {}).get(part, 0)
                          for event in EVENTS for part in ("count", "payload", "metadata", "entries")})
            yield row, setting, record


def minimum(rows, groups):
    ans = {}
    for model in groups:
        pool = [r for r in rows if r["model"] == model]
        if not pool:
            continue
        best = min(row["kernel_dram_bytes"] for row in pool)
        ans[model] = dict(bytes=best, ids=[row["record_id"] for row in pool if row["kernel_dram_bytes"] == best],
                          orders=[row["order"] for row in pool if row["kernel_dram_bytes"] == best])
    return ans


def compare_patch(rows, exp011):
    output, input_room, best = [], [], []
    for patch in DEVELOPMENT:
        baseline = exp011[patch]
        for budget in (64, 512):
            subset = [row for row in rows if row["patch"] == patch and row["budget_kib"] == budget]
            def pick(model, order):
                return next(r for r in subset if r["model"] == model and r["order"] == order)
            model_best = minimum(subset, ("temp", "direct", "fifo"))
            best.append(dict(patch=patch, budget_kib=budget, models=model_best,
                             winning_model=min(model_best, key=lambda m: model_best[m]["bytes"])))
            b, c, d = pick("temp", "row"), pick("fifo", "row"), pick("direct", "cell_cached")
            t32, t64, bc = (pick("temp", order) for order in ("tile32", "tile64", "cell_cached"))
            output.append(dict(patch=patch, budget_kib=budget,
                               b_id=b["record_id"], c_id=c["record_id"], direct_id=d["record_id"],
                               tile32_id=t32["record_id"], tile64_id=t64["record_id"], cell_cached_id=bc["record_id"],
                               b_row_kernel_bytes=b["kernel_dram_bytes"], c_row_kernel_bytes=c["kernel_dram_bytes"],
                               c_minus_b_kernel_bytes=c["kernel_dram_bytes"]-b["kernel_dram_bytes"],
                               c_vs_b_change_pct=100*(c["kernel_dram_bytes"]/b["kernel_dram_bytes"]-1),
                               direct_kernel_bytes=d["kernel_dram_bytes"], best_b_temp_bytes=model_best["temp"]["bytes"],
                               direct_savings_vs_best_temp_pct=100*(1-d["kernel_dram_bytes"]/model_best["temp"]["bytes"]),
                               **{f"{label}_{part}": r[field] for label, r in (
                                   ("b_row",b), ("c_row",c), ("tile32",t32), ("tile64",t64), ("cell_cached",bc), ("direct",d))
                                  for part, field in (
                                      ("x_payload_bytes","input_read_payload"), ("x_pointer_bytes","x_pointer_read_metadata"),
                                      ("partial_bytes","Partial"), ("output_bytes","Output"), ("contribution_bytes","Contribution"),
                                      ("directory_init_bytes","index_init_metadata"), ("directory_read_bytes","index_read_metadata"),
                                      ("directory_update_bytes","index_update_metadata"),
                                      ("h2d_x_bytes","h2d_x"), ("h2d_schedule_bytes","h2d_schedule"), ("d2h_bytes","d2h"))},
                               **{f"{label}_partial_{direction}_{part}_bytes": r[f"partial_{direction}_{part}"]
                                  for label,r in (("b_row",b),("c_row",c))
                                  for direction in ("read","write") for part in ("payload","metadata")}))
            if budget == 64:
                uncached = pick("direct", "cell")
                linked = int(baseline["linked_bins"])
                once = int(baseline["payload_once_4_2_bytes"])
                direct_x = d["input_read_payload"] + d["x_pointer_read_metadata"]
                observed = direct_x-b["input_read_payload"]-b["x_pointer_read_metadata"]
                ideal_per_row = direct_x-once-16*linked
                ideal_no_refetch = direct_x-once-8*(linked+1)
                input_room.append(dict(patch=patch,budget_kib=budget,direct_id=d["record_id"],row_id=b["record_id"],
                                       uncached_cell_id=uncached["record_id"], direct_kernel_bytes=d["kernel_dram_bytes"],
                                       direct_x_bytes=direct_x, row_x_bytes=b["input_read_payload"]+b["x_pointer_read_metadata"],
                                       cache_x_payload_savings_bytes=uncached["input_read_payload"]-d["input_read_payload"],
                                       cache_x_pointer_savings_bytes=uncached["x_pointer_read_metadata"]-d["x_pointer_read_metadata"],
                                       observed_savings_bytes=observed, observed_pct=100*observed/d["kernel_dram_bytes"],
                                       linked_bins=linked, exp011_payload_once_bytes=once,
                                       ideal_per_row_pointer_bytes=16*linked, ideal_distinct_pointer_bytes=8*(linked+1),
                                       ideal_per_row_savings_bytes=ideal_per_row, ideal_distinct_pointer_savings_bytes=ideal_no_refetch,
                                       ideal_per_row_pct=100*ideal_per_row/d["kernel_dram_bytes"],
                                       ideal_distinct_pointer_pct=100*ideal_no_refetch/d["kernel_dram_bytes"]))
    return output, input_room, best


def chart(path, title, subtitle, unit, labels, data, series):
    """Horizontal grouped/stacked bars. Each data row is label, per-bar segments."""
    palette = ("#287987", "#ad573b", "#65789b", "#d19c35", "#677c4a")
    width, left, span = 920, 228, 600
    height = 116+sum(20*len(bars)+9 for _,bars in data)
    maximum = max(sum(segments) for _,bars in data for segments in bars)
    legend = labels if len(series) == 1 else series
    body = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            '<rect width="100%" height="100%" fill="white"/>',
            '<g font-family="Arial,sans-serif" fill="#152333" font-size="12">',
            f'<text x="18" y="25" font-size="19" font-weight="700">{escape(title)}</text>',
            f'<text x="18" y="45">{escape(subtitle)}</text>']
    for i,name in enumerate(legend):
        x=18+i*(width//len(legend))
        body += [f'<rect x="{x}" y="61" width="11" height="11" fill="{palette[i]}"/>',
                 f'<text x="{x+16}" y="71">{escape(name)}</text>']
    y = 89
    for label,bars in data:
        body.append(f'<text x="18" y="{y+12}">{escape(label)}</text>')
        for i,segments in enumerate(bars):
            x = left
            for j,value in enumerate(segments):
                barwidth = span*value/maximum
                color = palette[j if len(series)==1 else i]
                body.append(f'<rect x="{x:.2f}" y="{y}" width="{barwidth:.2f}" height="15" fill="{color}"/>')
                x += barwidth
            body.append(f'<text x="{x+6:.2f}" y="{y+12}">{sum(segments):.2f} {unit}</text>')
            y += 20
        y += 9
    path.write_text("\n".join(body+["</g></svg>"]),encoding="utf-8")


def make_figures(out, basics, comparison, room, best, p4best):
    scope = "Full F18 support, packed and linked X, early finish"
    series = [MODELS[m] for m in ("temp","direct","fifo")]
    chart(out/"fig1-patch32-model-min.svg", "Minimum kernel DRAM by budget on patch_3_2",
          scope+" · Phase 4 basic matrix", "MB", [],
          [(f"{r['budget_kib']} KiB", [[r["models"][m]["bytes"]/1e6] for m in ("temp","direct","fifo")])
           for r in p4best], series)
    contributions = {r["patch"]:r["raw_contributions"] for r in basics}
    chart(out/"fig2-development-normalized.svg", "Development patches · minimum kernel DRAM",
          scope+" · B per raw contribution, within the measured matrix", "B", [],
          [(f"{r['patch']} · {r['budget_kib']} KiB",
            [[r["models"][m]["bytes"]/contributions[r["patch"]]] for m in ("temp","direct","fifo")]) for r in best], series)
    rows64 = [r for r in basics if r["budget_kib"]==64 and r["order"]=="row"]
    groups = ["X / edges","Contribution","Directory","Partial","Output"]
    chart(out/"fig3-row-stack.svg", "Row kernel DRAM breakdown at 64 KiB",
          scope+" · B3 Temp and C FIFO, decimal MB", "MB", groups,
          [(f"{r['patch']} · {MODELS[r['model']]}",[[r[g]/1e6 for g in groups]])
           for r in sorted(rows64,key=lambda r:(DEVELOPMENT.index(r["patch"]),r["model"]!="temp"))], ["stack"])
    chart(out/"fig4-temp-partial.svg", "B3 Temp partial read + write at 64 KiB",
          scope+" · four schedules, decimal MB · all shown policies had 0 B at 512 KiB", "MB", [],
          [(r["patch"], [[r[f"{label}_partial_bytes"]/1e6] for label in ("b_row","tile32","tile64","cell_cached")])
           for r in comparison if r["budget_kib"]==64], ["Row","Tile32","Tile64","Cell-cached"])
    chart(out/"fig5-input-headroom.svg", "Input reuse headroom relative to ordered direct",
          "64 KiB, same output and other costs · share of baseline kernel DRAM", "%", [],
          [(r["patch"],[[r[k]] for k in ("observed_pct","ideal_per_row_pct","ideal_distinct_pointer_pct")]) for r in room],
          ["Observed row","Linked once + 2 pointers/bin","Linked once + distinct pointers"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("phase4","phase5","archive4","archive5","exp011","evidence"):
        parser.add_argument("--"+flag,type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    historical = ("phase4","phase5","archive4","archive5","exp011")
    if args.evidence is not None:
        if any(getattr(args, key) is not None for key in historical):
            parser.error("--evidence cannot be combined with historical paths")
        package = Evidence(args.evidence)
        args.phase4, args.phase5, args.exp011 = (Path(package.index[key]) for key in ("phase4","phase5","exp011"))
        reader = package.read
    else:
        if any(getattr(args, key) is None for key in historical):
            parser.error("Specify --evidence or all historical paths")
        reader = Path.read_bytes
    out = args.output
    provenance = {}
    records4 = list(load_records(args.phase4,4,args.archive4,provenance,reader))
    records5 = list(load_records(args.phase5,5,args.archive5,provenance,reader))
    assert len(records4)==83 and len(records5)==42
    unique, recorded = {}, {}
    for row,setting,record in records4+records5:
        stored = unique.setdefault(row["setting_sha256"],dict(setting=setting,record_ids=[]))
        if stored["record_ids"]:
            representative = recorded[stored["record_ids"][0]][1]
            assert representative["validation"] == record["validation"] and representative["result"]["events"] == record["result"]["events"]
        stored["record_ids"].append(row["record_id"])
        recorded[row["record_id"]] = row,record
    assert len(unique)==120 and sum(any(k.startswith("P4-") for k in u["record_ids"]) for u in unique.values())==78
    reuse = args.phase5/"phase4-reuse-manifest.json"
    reuse_bytes = reader(reuse)
    provenance[reuse.as_posix()] = sha256(reuse_bytes).hexdigest()
    archived = []
    for reuse_row in json.loads(reuse_bytes):
        row = recorded[reuse_row["id"]][0]
        assert row["source_sha256"] == reuse_row["original_case_sha256"]
        archived.append(row)
    basics = archived + [row for row,_,_ in records5 if row["arithmetic"]=="support"]
    assert len(archived)==13 and len(basics)==52
    values = [row for row,_,_ in records5 if row["arithmetic"]=="value"]
    assert len(values)==3
    exp011_path = args.exp011/"patch_metrics.csv"
    exp011_bytes = reader(exp011_path)
    provenance[exp011_path.as_posix()] = sha256(exp011_bytes).hexdigest()
    with StringIO(exp011_bytes.decode("utf-8"), newline="") as f:
        exp011 = {row["patch"]:row for row in csv.DictReader(f) if row["gene_mode"]=="full" and row["patch"] in DEVELOPMENT}
    workload = [dict(patch=patch,**{k:int(row[k]) for k in ("bins","cells","linked_bins","shared_bins","edges","contributions","output_nnz")},
                     shared_linked_pct=100*int(row["shared_bins"])/int(row["linked_bins"]),
                     contributions_per_cell=int(row["contributions"])/int(row["cells"]),
                     linked_once_payload_bytes=int(row["payload_once_4_2_bytes"]),
                     replay_payload_bytes=int(row["payload_replay_4_2_bytes"])) for patch,row in exp011.items()]
    comparison,room,best = compare_patch(basics,exp011)
    p4best = [dict(budget_kib=b,models=minimum([r for r,_,_ in records4
                                              if r["group"].startswith("4B-") and r["budget_kib"]==b],("temp","direct","fifo")))
              for b in (64,128,256,512)]
    quantized = []
    for row in values:
        rec = recorded[row["record_id"]][1]
        audit, stats = rec["output_audit"], rec["validation"]
        prior = recorded["P4-"+audit["phase4_case"]][0]
        assert prior["source_sha256"]==audit["phase4_case_sha256"]
        quantized.append(dict(value_id=row["record_id"],support_id=prior["record_id"], **audit,
                              **stats["reference_statistics"], **{k:stats[k] for k in ("sha256","value_mismatches","overflow_mismatches")},
                              kernel_delta_bytes=row["kernel_dram_bytes"]-prior["kernel_dram_bytes"],
                              h2d_delta_bytes=sum(row[x]-prior[x] for x in ("h2d_x","h2d_schedule")),
                              d2h_delta_bytes=row["d2h"]-prior["d2h"]))
    assert len({canonical(q["sha256"]) for q in quantized})==1
    failed = args.phase4/"workers/sensitivity-05/case-079.json"
    failed_log = args.phase4/"workers/sensitivity-05.log"
    for file in (failed,failed_log):
        provenance[file.as_posix()] = sha256(reader(file)).hexdigest()
    assert reader(Path(recorded["P4-079"][0]["source"])).startswith(reader(failed))
    out.mkdir(parents=True,exist_ok=False)
    csv_write(out/"integrated-results.csv",[r for r,_,_ in records4+records5])
    csv_write(out/"development-comparison.csv",comparison)
    csv_write(out/"development-workloads.csv",workload)
    csv_write(out/"input-reuse-headroom.csv",room)
    csv_write(out/"format-ablation.csv",[r for r,_,_ in records4 if r["group"]=="sensitivity"])
    write(out/"unique-settings.json",unique)
    write(out/"baseline-selection.json",dict(development=best,phase4_basic=p4best,
          c_lru_scope="Phase 4 sensitivity only: P4-074, patch_3_2 row 64 KiB"))
    write(out/"full-f18-value.json",quantized)
    write(out/"failed-attempts.json",[dict(source=failed.as_posix(),log=failed_log.as_posix(),
          status="failed_json_serialization",successful_retry="P4-079",included_in_normal_records=False)])
    write(out/"source-hashes.json",dict(inputs=provenance,
          archives={p.as_posix():digest(p) for p in (args.archive4,args.archive5) if p is not None},
          analysis_sources={p.as_posix():digest(p) for p in (Path("experiments/exp012/phase6.py"),
               Path("experiments/exp012/phase4_report.py"),Path("experiments/exp012/phase5.py"))}))
    make_figures(out,basics,comparison,room,best,p4best)
    print(dict(normal_records=len(recorded), unique_settings=len(unique), phase_counts=dict(Counter(r["phase"] for r,_ in recorded.values())),
               development_support=len(basics), full_value=len(values), phase4_reused=len(archived)))


if __name__ == "__main__":
    main()
