"""Summarize validated patches and freeze rank-based scheduling candidates."""
from html import escape

import numpy as np

from experiments.exp010.run import write_json

from .workload import ratio

STRATA = ("low", "middle", "high")
CRITERIA = ("shared_bin_fraction_linked", "contributions_per_cell")


def select_patches(rows):
    empty = sorted(row["patch"] for row in rows if not (row["bins"] and row["cells"] and row["features"]))
    rows = [row for row in rows if row["patch"] not in empty]
    development = {"patch_3_2"} & {row["patch"] for row in rows}
    evaluation = set()
    known = {"patch_3_2", "patch_4_0"}
    groups, excluded = {}, {}
    for criterion in CRITERIA:
        ranked = sorted((row for row in rows if row[criterion] is not None),
                        key=lambda row: (row[criterion], row["patch"]))
        excluded[criterion] = sorted(row["patch"] for row in rows if row[criterion] is None)
        groups[criterion] = {}
        for label, indices in zip(STRATA, np.array_split(np.arange(len(ranked)), 3)):
            members = [ranked[index]["patch"] for index in indices]
            dev = next((p for p in members if p in development), None)
            if dev is None:
                dev = next((p for p in members if p not in evaluation), None)
                if dev:
                    development.add(dev)
            candidate = next((p for p in reversed(members) if p in evaluation), None)
            if candidate is None:
                candidate = next((p for p in reversed(members)
                                  if p not in development and p not in known), None)
                if candidate:
                    evaluation.add(candidate)
            groups[criterion][label] = {
                "ranked_members": members, "development": dev, "evaluation": candidate,
                "limitations": [
                    reason for value, reason in (
                        (dev, "No member available for development without overlapping evaluation"),
                        (candidate, "No unused or existing evaluation member outside known patches and development"),
                    ) if value is None
                ],
            }
    return {
        "method": "Sort asc by metric then patch ID; split ranks into three nearly equal groups in order; "
                  "reuse an assigned member when possible, otherwise take the lowest eligible development "
                  "and highest eligible evaluation member; process shared fraction then M/C, low to high",
        "seed": None, "known_patches": sorted(known), "development": sorted(development),
        "evaluation": sorted(evaluation), "groups": groups, "missing_metric": excluded,
        "empty_patches": empty,
    }


def spark_chart(path, series, rows):
    """Create a compact SVG of patch-level dot plots with explicit units."""
    width, height = 900, 122 * len(series) + 45
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
                '<rect width="100%" height="100%" fill="white"/>',
                '<g font-family="sans-serif" font-size="13" fill="#12263a">']
    for index, (field, title) in enumerate(series):
        top = index * 122 + 20
        elements.append(f'<text x="35" y="{top}">{escape(title)}</text>')
        values = [(row["patch"], row.get(field)) for row in rows if row.get(field) is not None]
        elements.append(f'<path d="M35 {top+65} H865" stroke="#d0d7de"/>')
        maximum = max((value for _, value in values), default=0)
        if not values:
            elements.append(f'<text x="35" y="{top+42}">No defined values</text>')
            continue
        for rank, (patch, value) in enumerate(values):
            x = 45 + (810 * rank / max(len(values) - 1, 1))
            y = top + 65 - (42 * value / maximum if maximum else 0)
            elements.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="#176b72">'
                            f'<title>{escape(patch)}: {value:.6g}</title></circle>')
        elements.append(f'<text x="35" y="{top+88}">0 to {maximum:.6g}; patches ordered by ID</text>')
    elements.append("</g></svg>")
    path.write_text("\n".join(elements) + "\n", encoding="utf-8")


def summarize(out, metrics, distributions, validation):
    valid = sorted((row for row in metrics if row["gene_mode"] == "full"
                    and validation[row["patch"]]["full"]["passed"]
                    and validation[row["patch"]].get("reference", {}).get("passed", False)),
                   key=lambda row: row["patch"])
    coverage = len(valid), len(validation)
    selection = select_patches(valid)
    selection["coverage"] = list(coverage)
    selection["complete"] = coverage[0] == coverage[1]
    write_json(out / "selection.json", selection)
    for row in valid:
        row["pair_distance_median"] = next(
            (item.get("median") for item in distributions
             if item["patch"] == row["patch"] and item["gene_mode"] == "full"
             and item["metric"] == "shared_cell_pair_distance"), None)
    spark_chart(out / "workload.svg", [
        ("shared_bin_fraction_linked", "Shared bin fraction among linked bins"),
        ("contributions_per_cell", "Geometry-stream contributions per cell"),
        ("ideal_saved_fraction", "Ideal share of replay input payload saved"),
        ("pair_distance_median", "Median shared cell-pair distance (native geometry units)"),
    ], valid)
    reducers = (
        ("Shared bin fraction among linked bins", "shared_bins", "linked_bins", "shared_bin_fraction_linked"),
        ("Contributions per cell", "contributions", "cells", "contributions_per_cell"),
        ("Ideal payload fraction saved", "payload_saved_4_2_bytes", "payload_replay_4_2_bytes", "ideal_saved_fraction"),
        ("Output density", "output_nnz", None, "output_density"),
    )
    lines = ["# EXP-011 전체 패치 요약", "",
             f"Reference 및 full 검증을 모두 통과한 패치는 {coverage[0]}/{coverage[1]}개다.",
             "범위는 동일 조직의 패치 합계다. 전역 고유 개체 통계는 경계 감사에 별도로 기록한다.", "",
             "| 지표 | 합산 분자 / 분모 | 패치 중앙값 | 패치 최솟값–최댓값 |",
             "| --- | ---: | ---: | ---: |"]
    for label, numerator, denominator, field in reducers:
        top = sum(row[numerator] for row in valid)
        bottom = sum(row[denominator] if denominator else row["cells"] * row["features"] for row in valid)
        values = [row[field] for row in valid if row[field] is not None]
        median = f"{np.median(values):.6g}" if values else "NA"
        bounds = f"{min(values):.6g}–{max(values):.6g}" if values else "NA"
        aggregate = ratio(top, bottom)
        total = f"{aggregate:.6g}" if aggregate is not None else "NA"
        lines.append(f"| {label} | {top:,} / {bottom:,} = {total} | {median} | {bounds} |")
    lines.extend(["", "재사용 상한은 입력 payload의 이론 바이트 차이다. "
                  "포함 범위와 단위는 metadata.json에 기록했다.",
                  "", "[패치별 그래프](workload.svg) · [패치 선정](selection.json) · [검증](validation.json)"])
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

