"""Generate vector figures directly from the final audited condition manifest."""
import argparse
from html import escape
from pathlib import Path

from .phase7_report import DEV_POLICIES, csv_rows


def canvas(width, height, title, subtitle):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            '<rect width="100%" height="100%" fill="white"/>',
            '<g font-family="Arial,sans-serif" fill="#162434" font-size="13">',
            f'<text x="16" y="27" font-weight="700" font-size="20">{escape(title)}</text>',
            f'<text x="16" y="51">{escape(subtitle)}</text>']


def save(path, lines):
    with path.open("x",encoding="utf-8",newline="\n") as stream:
        stream.write("\n".join([*lines,"</g></svg>"])+"\n")


def heatmap(out, rows, dataset, order):
    cohorts = sorted({(r["patch"],int(r["budget_kib"])) for r in rows if r["dataset"] == dataset})
    index = {(r["patch"],int(r["budget_kib"]),r["policy"]):r for r in rows if r["dataset"]==dataset}
    names = {"cell_cached":"B3","shared_count":"Shared-count","shared_bytes":"Shared-byte",
             "tile32":"Tile32","spatial":"Spatial","adaptive":"Adaptive","row":"Row"}
    dx,dy,left,top=100,32,158,105
    svg=canvas(left+dx*len(cohorts)+16,top+dy*len(order)+34,
               f"EXP-013 kernel DRAM change — {dataset.replace('_',' ')}",
               "Positive = more bytes than B3; color intensity caps at ±10%; E = capacity-excluded")
    for j,(patch,budget) in enumerate(cohorts):
        x=left+j*dx
        svg.extend((f'<text x="{x+dx/2}" y="74" text-anchor="middle">{patch}</text>',
                    f'<text x="{x+dx/2}" y="92" text-anchor="middle">{budget} KiB</text>'))
        for i,policy in enumerate(order):
            y=top+i*dy
            if j==0:
                name=names.get(policy,policy.replace("fixed","Fixed-"))
                svg.append(f'<text x="16" y="{y+20}">{name}</text>')
            row=index[patch,budget,policy]
            v=None if row["status"]!="ok" else -float(row["gain_pct"])
            bg="#a7b0bf" if v is None else "#bd5344" if v>0 else "#268564"
            alpha=.36 if v is None else min(abs(v)/10,1)*.48+.10 if v else 0
            label="E" if v is None else "0.000%" if v==0 else f"{v:+.3f}%"
            svg.extend((f'<rect x="{x+2}" y="{y}" width="{dx-4}" height="29" fill="#f0f3f6"/>',
                        f'<rect x="{x+2}" y="{y}" width="{dx-4}" height="29" fill="{bg}" opacity="{alpha}"/>',
                        f'<text x="{x+dx/2}" y="{y+20}" text-anchor="middle">{label}</text>'))
    save(out,svg)


def cost_panels(path, rows, baselines):
    rows=[r for r in rows if r["grouped"]=="True" and r["status"]=="ok"]
    cohorts=sorted({(r["dataset"],r["patch"],int(r["budget_kib"])) for r in rows})
    series=[("X savings","#22846d"),("Schedule + directory","#8456a0"),
            ("Temporary + final CSR + partial","#bd5945")]
    svg=canvas(1420,164+39*len(cohorts),"EXP-013 — X savings and added kernel costs",
               "Positive X is a saving; positive control or CSR is a cost. Two different panel scales.")
    for i,(label,color) in enumerate(series):
        x=16+270*i
        svg.extend((f'<rect x="{x}" y="67" width="12" height="12" fill="{color}"/>',
                    f'<text x="{x+17}" y="78">{label}</text>'))
    groups=["Lowest-DRAM group", "Lowest-DRAM temporary-CSR group"]
    for j,title in enumerate(groups):
        offset=705*j
        svg.append(f'<text x="{offset+16}" y="108" font-weight="700">{title}</text>')
        data=[]
        for cohort in cohorts:
            eligible=[r for r in rows if (r["dataset"],r["patch"],int(r["budget_kib"]))==cohort
                      and (j==0 or r["output_path"]=="group_temp_then_csr")]
            r=min(eligible,key=lambda r:int(r["kernel_dram_b"]),default=None)
            if r:
                x=float(r["x_gain_b"])
                # Whole-manifest costs are audited against matched B3. Find the matched baseline.
                b=baselines[cohort]
                control=sum(int(r[k])-int(b[k]) for k in ("schedule_control_b","address_index_b"))
                csr=sum(int(r[k])-int(b[k]) for k in ("output_b","output_reorder_b","partial_read_b","partial_write_b"))
                assert x-control-csr==int(r["gain_b"])
                data.append((r,(x,control,csr)))
            else:
                data.append((None,()))
        high=max((abs(n) for _,costs in data for n in costs),default=1)
        scale=290/max(high,1)
        origin=offset+268
        svg.append(f'<line x1="{origin}" y1="125" x2="{origin}" y2="{125+39*len(cohorts)}" stroke="#677586"/>')
        unit=1024 if j==0 else 1024**2
        unit_name="KiB" if j==0 else "MiB"
        for i,((dataset,patch,budget),(row,costs)) in enumerate(zip(cohorts,data)):
            y=131+39*i
            label=f"{patch} · {budget} · {'D' if dataset=='development' else 'H'}"
            svg.append(f'<text x="{offset+16}" y="{y+12}">{escape(label)}</text>')
            if not row:
                svg.append(f'<text x="{offset+300}" y="{y+22}">No feasible case on this path</text>')
                continue
            svg.append(f'<text x="{offset+16}" y="{y+28}" fill="#435567">{row["policy"]}</text>')
            for k,((_,color),n) in enumerate(zip(series,costs)):
                x=min(origin,origin+n*scale)
                svg.append(f'<rect x="{x:.2f}" y="{y+10*k}" width="{abs(n*scale):.2f}" height="7" fill="{color}"/>')
                svg.append(f'<text x="{offset+566}" y="{y+8+10*k}" fill="{color}">{n/unit:+.3f} {unit_name}</text>')
    svg.append(f'<text x="16" y="{145+39*len(cohorts)}">D = development; H = held-out. '
               'Two held-out 64 KiB contexts have no feasible group and are omitted here.</text>')
    save(path,svg)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--final",type=Path,required=True)
    args=parser.parse_args()
    rows=[r for r in csv_rows(args.final/"condition-manifest.csv") if r["arithmetic"]=="support"]
    heatmap(args.final/"development-change.svg",rows,"development",DEV_POLICIES)
    heatmap(args.final/"held-out-change.svg",rows,"held_out",("cell_cached","fixed8","fixed16","shared_count","shared_bytes"))
    baselines={(r["dataset"],r["patch"],int(r["budget_kib"])):r for r in rows if r["policy"]=="cell_cached"}
    cost_panels(args.final/"cost-decomposition.svg",rows,baselines)

if __name__=="__main__":
    main()
