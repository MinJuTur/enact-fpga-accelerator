"""Consolidate development evidence without reopening the dataset."""
import argparse
from html import escape
from pathlib import Path
from statistics import median

from experiments.exp012.validation import digest
from .phase4 import FORMATS, PATCHES, REPEATS, BUDGETS, PREVIOUS, csv_read, json_read, write_output


def summaries(patch, rows):
    def series(case, stage):
        return [r for r in rows if r["case"] == case and r["phase"] == stage]

    def seconds(case, stage):
        return series(case, stage)[0]["seconds"]

    common = {stage: seconds(patch, stage) for stage in (
        "load_assignment_c", "schedule", "linked_x", "input_fingerprint", "source_audit")}
    common["quantization"] = seconds(f"{patch}/F18", "quantization")
    common["common_validation"] = seconds(f"{patch}/F18", "common_validation")
    host = sum(common[k] for k in ("load_assignment_c", "schedule", "linked_x", "quantization"))
    timing = []
    for name in FORMATS:
        case = f"{patch}/F18/{name}"
        for i in range(1, REPEATS+1):
            detail = {name: seconds(case, f"{name}_{i}") for name in ("choose","sections","join","decode")}
            encode = sum(detail[k] for k in ("choose","sections","join"))
            timing.append(dict(patch=patch, format=name, repeat=i, **common, **detail,
                               source_audit_hash=seconds(case, "source_audit_hash"),
                               measured_encode=encode,
                               host_preparation_and_encode=host+encode,
                               host_plus_common_validation=host+encode+common["common_validation"],
                               max_profile_rss=max(r["sampled_peak_rss_bytes"] for r in rows if r["case"] in
                                                   (case, f"{patch}/F18", patch)
                                                   and r["phase"] not in ("source_audit_hash", "decoded_csr", "independent_F18_oracle")),
                               file_io_in_encode=False))
    return timing


def chart(output, packets, traffic):
    base = {r["patch"]:int(r["packet_bytes"]) for r in packets
            if r["format"]=="B0" and r["precision"]=="F18"}
    h2d = {(r["patch"],r["format"]):100*(1-int(r["packet_bytes"])/base[r["patch"]])
           for r in packets if r["precision"]=="F18"}
    kernel = {(r["patch"],f'{r["budget_kib"]}/{r["format"]}'):float(r["kernel_gain_pct"])
              for r in traffic if r["route"]=="B" and r["memory"]=="M1"}
    colors = dict(C1="#6d859a", C3="#126975", C7="#b85635")
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="435" viewBox="0 0 1100 435">',
           '<rect width="1100" height="435" fill="#fff"/>',
           '<g font-family="Arial, sans-serif" fill="#18232e" font-size="13">',
           '<text x="36" y="35" font-size="22" font-weight="bold">EXP-014 development input formats</text>']
    for panel, title in enumerate(("Packed H2D", "Kernel DRAM · 64 KiB", "Kernel DRAM · 512 KiB")):
        x = 40+panel*355
        svg.append(f'<text x="{x}" y="85" font-size="16" font-weight="bold">{escape(title)}</text>')
        for tick in (0,10,20,30,40):
            tx = x+92+tick*5
            svg.append(f'<path d="M{tx} 103 V380" stroke="#e0e6ea"/>'
                       f'<text x="{tx}" y="399" text-anchor="middle">{tick}%</text>')
        for i, patch in enumerate(PATCHES):
            y = 112+68*i
            svg.append(f'<text x="{x}" y="{y+22}">{patch}</text>')
            for j, fmt in enumerate(colors):
                value = (h2d[patch,fmt] if panel==0 else
                         kernel[patch,f"{BUDGETS[panel-1]}/{fmt}"])
                cy = y+14*j
                svg.append(f'<rect x="{x+92}" y="{cy}" width="{max(0,value)*5:.2f}" height="10" fill="{colors[fmt]}">'
                           f'<title>{patch} {fmt} {value:.2f}%</title></rect>')
    for i, (fmt, color) in enumerate(colors.items()):
        x = 688+85*i
        svg.append(f'<rect x="{x}" y="25" width="15" height="10" fill="{color}"/>'
                   f'<text x="{x+20}" y="35">{fmt}</text>')
    svg.append('<text x="40" y="422">Savings vs B0. Kernel uses M1 candidate vs M0 B0, '
               'observed access trace and legacy map assumption.</text></g></svg>')
    with (output/"comparison.svg").open("x",encoding="utf-8") as stream:
        stream.write("\n".join(svg)+"\n")


def collate(source, output):
    output.mkdir(parents=True, exist_ok=False)
    datasets = {name: [] for name in ("packets","traffic","alignment")}
    validations, logs, summaries_, timing, breakeven = {}, {}, [], [], []
    profile_hashes = {}
    phase2 = json_read(PREVIOUS/"phase2/workload-details.json")["patches"]
    for patch in PATCHES:
        directory = source/patch
        validations[patch] = validation = json_read(directory/"validation.json")
        logs[patch] = json_read(directory/"run.json")
        profile_hashes[patch] = {name:digest(directory/name) for name in
                                 ("packets.csv","traffic.csv","alignment.csv","run.json","validation.json")}
        for name, rows in datasets.items():
            rows.extend(csv_read(directory/f"{name}.csv"))
        for item in csv_read(directory/"packets.csv"):
            if item["format"]=="B0":
                mode = item["precision"][1:]
                if item["sha256"] != phase2[patch]["modes"][mode]["measured"]["sha256"]:
                    raise ValueError("B0 packet hash differs from Phase 2")
        timing.extend(summaries(patch, logs[patch]["profile"]))
        for key, ledger in validation["ledgers"].items():
            budget, memory = key.split("/")
            record = validation["model_validation"][key]
            if ledger["peak"]["io"]+84 > record["io_limit"]:
                raise ValueError("Single-beat scratch budget cannot host modeled transfer")
            conservative_peak = ledger["peak"]["total"]+84
            if conservative_peak > ledger["capacity"]["total"]:
                raise ValueError("Conservative joint peak exceeds total SRAM")
            e = ledger["events"]
            counts = {k:e.get(k, {}).get("count", 0) for k in (
                "cache_hit","adjacent_hit","cache_evict","cache_fill","streamed_edge","x_pointer_read",
                "partial_read","partial_write","zero_edge_skip")}
            summaries_.append(dict(patch=patch, budget_kib=budget, memory=memory, **record,
                                   **counts, kernel_bytes=ledger["kernel_dram_total_bytes"],
                                   x_payload=ledger["breakdown"]["x_payload"], x_pointer=ledger["breakdown"]["x_pointer"],
                                   cache=ledger["capacity"]["cache"], accumulator=ledger["capacity"]["accumulator"],
                                   peak_cache=ledger["peak"]["cache"], peak_staging=ledger["peak"]["staging"],
                                   peak_accumulator=ledger["peak"]["accumulator"], peak_total=ledger["peak"]["total"],
                                   conservative_peak_with_decoder=conservative_peak,
                                   capacity_checks=ledger["capacity_checks"],
                                   output_nnz=validation["csr"]["B0"]["output_nnz"]))
    comparison = [r for r in datasets["traffic"] if r["memory"]=="M0" and r["route"]=="B"]
    for patch in PATCHES:
        groups = {name:[r["measured_encode"] for r in timing if r["patch"]==patch and r["format"]==name]
                  for name in ("C3","C7")}
        host_delta = median(groups["C7"])-median(groups["C3"])
        host_delta_paired = [b-a for a,b in zip(groups["C3"],groups["C7"],strict=True)]
        for budget in BUDGETS:
            for memory in ("M0","M1"):
                c3, c7 = (next(r for r in datasets["traffic"] if r["patch"]==patch and r["budget_kib"]==str(budget)
                          and r["memory"]==memory and r["format"]==name and r["route"]=="B") for name in ("C3","C7"))
                h2d = int(c3["h2d_bytes"])-int(c7["h2d_bytes"])
                dram = int(c3["kernel_bytes"])-int(c7["kernel_bytes"])
                preload = int(c3["preload_bytes"])-int(c7["preload_bytes"])
                for pcie_bw,dram_bw in ((4,8),(8,16),(16,32)):
                    pcie = h2d/(pcie_bw*1e6)
                    kernel = dram/(dram_bw*1e6)
                    dma = preload/(dram_bw*1e6)
                    breakeven.append(dict(patch=patch,budget_kib=budget,memory=memory,path="B",
                                          delta_h2d_bytes=h2d,delta_preload_bytes=preload,delta_kernel_bytes=dram,
                                          pcie_assumed_gbs=pcie_bw,dram_assumed_gbs=dram_bw,
                                          pcie_saving_ms=pcie,preload_saving_ms=dma,kernel_saving_ms=kernel,
                                          optimistic_serial_bound_ms=pcie+dma+kernel,
                                          host_encode_delta_ms=1000*host_delta,
                                          host_paired_min_ms=1000*min(host_delta_paired),
                                          host_paired_max_ms=1000*max(host_delta_paired),
                                          optimistic_additional_decoder_budget_ms=pcie+dma+kernel-1000*host_delta))
    if (len(datasets["packets"]), len(comparison), len(datasets["traffic"]), len(timing), len(summaries_)) != (64,32,192,48,16):
        raise ValueError("Incomplete development matrix")
    for name, rows in datasets.items():
        write_output(output,f"{name}.csv",rows)
    for name, rows in (("main-comparison",comparison),("baseline-ledgers",summaries_),
                       ("ablation",[r for r in datasets["packets"] if r["format"] not in FORMATS]),
                       ("timing",timing),("break-even",breakeven)):
        write_output(output,f"{name}.csv",rows)
    write_output(output,"validation.json",validations)
    write_output(output,"run.json",dict(patches=logs, raw_file_sha256=profile_hashes,
                                       aggregation_sha256=digest(Path(__file__))))
    chart(output, datasets["packets"], datasets["traffic"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    collate(args.source,args.output)


if __name__ == "__main__":
    main()
