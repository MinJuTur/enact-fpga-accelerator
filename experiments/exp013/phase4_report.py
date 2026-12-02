"""Integrate Phase 3 and Phase 4 checkpoint evidence into development summaries."""
import argparse
from collections import Counter
import csv
from html import escape
from pathlib import Path

from experiments.exp012.phase4 import write_json
from experiments.exp012.phase6 import chart
from experiments.exp012.validation import digest

from .grouping import POLICIES
from .phase3 import CONTROLS, read
from .phase3_report import flatten, measured, write_csv
from .phase4 import BUDGETS, PATCHES, complete_support_audit

POLICY_ORDER = (*CONTROLS, *POLICIES)
DEVELOPMENT = ("patch_3_2", *PATCHES)
GROUPS = POLICIES[1:-1]


def heatmap(path, lookup):
    width, left, top, dx, dy = 1000, 145, 105, 102, 32
    height = top + dy*len(POLICY_ORDER) + 34
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="Arial,sans-serif" fill="#182433" font-size="13">',
           '<text x="16" y="26" font-size="20" font-weight="700">EXP-013 — kernel DRAM savings vs B3</text>',
           '<text x="16" y="49">Full support • positive = fewer bytes • color intensity capped at 10%</text>']
    for j, (patch, budget) in enumerate((p, b) for p in DEVELOPMENT for b in BUDGETS):
        x = left + j*dx
        svg.extend((f'<text x="{x+dx/2}" y="72" text-anchor="middle">{patch}</text>',
                    f'<text x="{x+dx/2}" y="91" text-anchor="middle">{budget} KiB</text>'))
        for i, name in enumerate(POLICY_ORDER):
            y = top + i*dy
            if j == 0:
                svg.append(f'<text x="16" y="{y+19}">{escape(name)}</text>')
            row = lookup[patch, budget, name]
            number = row.get("observed_gain_pct")
            tint = "#269476" if number is not None and number > 0 else "#c54c41"
            opacity = min(abs(number)/10, 1)*.55 + .12 if number else 0
            svg.append(f'<rect x="{x+1}" y="{y+1}" width="{dx-2}" height="{dy-2}" fill="#eff2f5"/>')
            svg.append(f'<rect x="{x+1}" y="{y+1}" width="{dx-2}" height="{dy-2}" fill="{tint}" opacity="{opacity:.3f}"/>')
            label = f"{number:+.3f}%" if number is not None else "infeasible"
            svg.append(f'<text x="{x+dx/2}" y="{y+20}" text-anchor="middle">{label}</text>')
    path.write_text("\n".join([*svg, "</g></svg>"]), encoding="utf-8")


def load_records(raw, phase3):
    records, sources, profiles = {}, {}, {}
    for patch in DEVELOPMENT:
        if patch == "patch_3_2":
            evidence = read(phase3/"evidence.json")
            folder = Path(evidence["raw_root"])
            paths = {k: folder / v["file"] for k, v in evidence["case_files"].items()}
            for key, path in paths.items():
                assert digest(path) == evidence["case_files"][key]["sha256"], path
            profiles[patch] = read(phase3/"host_profile.json")
        else:
            folder = raw/patch
            paths = {f.stem.removeprefix("case-"): f for f in folder.glob("case-*.json")}
            profiles[patch] = {f.name: read(f) for f in sorted(folder.glob("attempt-*.json"))}
            assert any(run["status"] == "ok" for run in profiles[patch].values())
        for key, path in paths.items():
            row = read(path)
            config = row["configuration"]
            mode, budget, policy = (config[k] for k in ("arithmetic", "budget_kib", "policy"))
            assert key == f"{mode}-{budget}-{policy}"
            records[patch, mode, budget, policy] = row
            sources[f"{patch}/{key}"] = dict(path=path.as_posix(), sha256=digest(path),
                                             reuse=row.get("reuse"), phase3_reuse=row.get("reused_datapath_from"))
            if row.get("reuse"):
                assert digest(Path(row["reuse"]["path"])) == row["reuse"]["sha256"]
    return records, sources, profiles


def verify_phase3_repair(phase3, expected_nnz):
    evidence = read(phase3/"evidence.json")
    folder = Path(evidence["raw_root"])
    name = "support-64-cell_cached"
    original = folder/f"case-{name}.json"
    repaired = folder/evidence["case_files"][name]["file"]
    assert digest(original) == evidence["original_repaired_checkpoints"][original.name]
    old, fixed = read(original), read(repaired)
    missing = {item["field"] for item in old["baseline_check"]["differences"]}
    assert missing == {"/validation/statistics_match", "/validation/matches_exp011_float64_nnz"}
    assert old["result"] == fixed["result"]
    derived = complete_support_audit(old["validation"], old["result"]["arithmetic_statistics"], expected_nnz)
    assert derived == fixed["validation"] and fixed["baseline_check"]["passed"]
    return dict(original=original.as_posix(), original_sha256=digest(original), repaired=repaired.as_posix(),
                repaired_sha256=digest(repaired), unchanged_model_result=True,
                statistics_match=derived["statistics_match"],
                matches_exp011_float64_nnz=derived["matches_exp011_float64_nnz"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--phase3", type=Path, default=Path("results/exp013/phase3"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    records, sources, profiles = load_records(args.raw, args.phase3)
    metrics_path = Path("results/exp011/all/patch_metrics.csv")
    with metrics_path.open(newline="", encoding="utf-8") as stream:
        metrics = {r["patch"]: r for r in csv.DictReader(stream) if r["gene_mode"] == "full"
                   and r["patch"] in DEVELOPMENT}
    repair = verify_phase3_repair(args.phase3, int(metrics["patch_3_2"]["output_nnz"]))
    traffic, grouping, prediction, capacity, runtime = [], [], [], [], []
    verification, lookup, comparisons = {}, {}, []
    for patch in DEVELOPMENT:
        m = metrics[patch]
        for mode in ("support", "value"):
            modes = [r for (p, a, _, _), r in records.items() if p == patch and a == mode]
            signature = next((r["validation"]["sha256"] for r in modes if r["result"]["status"] == "ok"), None)
            for budget in BUDGETS:
                base = records.get((patch, mode, budget, "cell_cached"))
                if mode == "support":
                    assert base and base["baseline_check"]["passed"]
                    assert all((patch, mode, budget, p) in records for p in POLICY_ORDER)
                if base is None:
                    continue
                for policy in POLICY_ORDER:
                    row = records.get((patch, mode, budget, policy))
                    if row is None:
                        continue
                    result, cfg = row["result"], row["configuration"]
                    status = result["status"]
                    key = f"{patch}/{mode}-{budget}-{policy}"
                    fields = dict(patch=patch, arithmetic=mode, budget_kib=budget, policy=policy,
                                  status=status, selected_policy=cfg["selected_policy"], output_path=cfg["output_path"],
                                  cache_pct=cfg["cache_pct"])
                    proof = row.get("validation")
                    verification[key] = dict(status=status, validation=proof, baseline=row.get("baseline_check"),
                                             validated_raw_contributions=row.get("validated_raw_contributions"))
                    diag = row.get("grouping", {})
                    grouping.append(fields | dict(flatten(diag)) | dict(
                        grouped_cell_fraction=diag.get("grouped_cells", 0)/int(m["cells"]),
                        noncontiguous_group_fraction=diag["noncontiguous_groups"]/diag["groups"] if diag.get("groups") else None,
                        contribution_p90_p50_ratio=(diag["active_group_contributions"]["p90"] /
                            diag["active_group_contributions"]["p50"] if diag.get("active_group_contributions", {}).get("p50") else None),
                        bound_rejections=row["bound_rejected_candidate_groups"],
                        patch_fallbacks=int(row["patch_fallback"]), group_level_b3_transitions=0,
                        fallback_reason=row["fallback_reason"]))
                    reuse = ("phase3" if patch == "patch_3_2" else row.get("reuse", {}).get("kind", "none"))
                    runtime.append(fields | dict(reuse=reuse, phase3_original_reuse=row.get("reused_datapath_from"),
                        started_utc=row["started_utc"], ended_utc=row["ended_utc"], seconds=row["seconds"]) |
                        {f"{s['phase']}_{k}": s[k] for s in row["profile"]
                         for k in ("seconds", "sampled_peak_rss_bytes", "rss_start_bytes")})
                    if status != "ok":
                        traffic.append(fields)
                        capacity.append(fields)
                        if mode == "support":
                            lookup[patch, budget, policy] = fields
                        continue
                    costs, bcost = result["breakdown"], base["result"]["breakdown"]
                    active = result.get("fanout_updates", result.get("arithmetic_statistics", {}).get("active_contributions"))
                    assert proof["passed"] and proof["sha256"] == signature
                    assert proof["reference_statistics"]["active_contributions"] == active
                    assert row["validated_raw_contributions"] == int(m["contributions"])
                    assert not any(result["live"].values())
                    assert sum(costs.values()) == measured(row)
                    assert result["peak"]["total"] <= result["capacity"]["total"]
                    assert result["peak"]["accumulator"] <= result["capacity"]["accumulator"]
                    delta = {k: bcost[k]-v for k, v in costs.items()}
                    gain = measured(base)-measured(row)
                    assert gain == sum(delta.values())
                    x_gain = delta["x_payload"]+delta["x_pointer"]
                    fanout = sum(diag.get("within_group_dram_bytes_removed", {}).values())
                    once = int(m["payload_once_4_2_bytes"])+16*int(m["linked_bins"])
                    detail = fields | dict(kernel_dram_b=measured(row), observed_gain_b=gain,
                        observed_gain_pct=100*gain/measured(base), observed_x_gain_b=x_gain,
                        schedule_without_fanout_x_gain_b=x_gain-fanout if diag.get("groups") else None,
                        grouped_bin_fanout_gain_b=fanout, other_net_increase_b=x_gain-gain,
                        exp011_shared_fraction_linked=m["shared_bin_fraction_linked"],
                        exp011_full_contributions=m["contributions"],
                        exp011_payload_only_replay_reuse_fraction=m["ideal_saved_fraction"],
                        exp011_payload_only_replay_reuse_upper_b=m["payload_saved_4_2_bytes"],
                        b3_x_minus_linked_once_2_pointers_b=bcost["x_payload"]+bcost["x_pointer"]-once)
                    events = {k: result["events"].get(k, dict(count=0, payload=0, metadata=0, entries=0))
                              for k in ("input_read","x_pointer_read","cache_hit","adjacent_hit","partial_read",
                                        "partial_write","temp_read","temp_write","final_write")}
                    detail.update({f"{k}_b": v for k,v in costs.items()} | {f"delta_{k}_b": v for k,v in delta.items()}
                                  | dict(flatten(result["pcie"], "pcie_")) | dict(flatten(result["dma_dram"], "dma_"))
                                  | dict(flatten(events, "event_")))
                    traffic.append(detail)
                    capacity.append(fields | dict(flatten(result["capacity"], "allocated_")) |
                                    dict(flatten(result["peak"], "peak_")) |
                                    dict(checks=result["capacity_checks"], group_metadata_peak_b=result.get("group_metadata_peak"),
                                         bound_peak_minus_actual_accumulator_b=diag.get("max_bound_minus_accumulator_peak")))
                    if mode == "support":
                        lookup[patch, budget, policy] = detail
                    predicted = row["prediction"]
                    if predicted is not None:
                        if policy == "adaptive":
                            predicted = (predicted["baseline"] if row["patch_fallback"]
                                         else predicted["estimates"][cfg["selected_policy"]]["cost"])
                        expected = {k: v-predicted[k] for k,v in base["prediction"].items()}
                        errors = {k: expected[k]-delta[k] for k in expected}
                        prediction.append(fields | dict(predicted_gain_b=sum(expected.values()), observed_gain_b=gain,
                            signed_error_b=sum(errors.values()), absolute_error_b=abs(sum(errors.values())),
                            sign_agrees=(sum(expected.values()) > 0) == (gain > 0))
                            | dict(flatten(expected, "predicted_delta_")) | dict(flatten(delta, "observed_delta_"))
                            | dict(flatten(errors, "error_")))
                if mode != "support":
                    continue
                valid_group = [lookup[patch,budget,p] for p in GROUPS
                               if lookup[patch,budget,p]["status"] == "ok"
                               and lookup[patch,budget,p]["selected_policy"] != "cell_cached"]
                best = min(valid_group, key=lambda r: r["kernel_dram_b"], default=None)
                adaptive = lookup[patch,budget,"adaptive"]
                incumbent = lookup[patch,budget,"cell_cached"]
                oracle = min([incumbent, *valid_group], key=lambda r: r["kernel_dram_b"])
                count_result = lookup[patch,budget,"shared_count"]
                byte_result = lookup[patch,budget,"shared_bytes"]
                count_vs_byte = (count_result["kernel_dram_b"]-byte_result["kernel_dram_b"]
                                 if count_result["status"] == byte_result["status"] == "ok" else None)
                same_schedule = None
                if count_vs_byte is not None:
                    a, b = (records[patch,"support",budget,p]["result"]["input"]["schedule_sha256"]
                            for p in ("shared_count", "shared_bytes"))
                    same_schedule = a == b
                comparisons.append(dict(patch=patch, budget_kib=budget, baseline_b=incumbent["kernel_dram_b"],
                    shared_bin_fraction_linked=m["shared_bin_fraction_linked"], full_contributions=m["contributions"],
                    exp011_payload_only_replay_reuse_upper_b=m["payload_saved_4_2_bytes"],
                    b3_x_minus_linked_once_2_pointers_b=incumbent["b3_x_minus_linked_once_2_pointers_b"],
                    best_group=None if best is None else best["policy"],
                    best_group_gain_b=None if best is None else best["observed_gain_b"],
                    best_group_x_gain_b=None if best is None else best["observed_x_gain_b"],
                    best_group_other_increase_b=None if best is None else best["other_net_increase_b"],
                    adaptive=adaptive["selected_policy"], adaptive_gain_b=adaptive["observed_gain_b"],
                    oracle=oracle["policy"], oracle_gap_b=adaptive["kernel_dram_b"]-oracle["kernel_dram_b"],
                    missed_opportunity=(adaptive["selected_policy"] == "cell_cached" and oracle["policy"] != "cell_cached"),
                    grouping_regression=adaptive["observed_gain_b"] < 0,
                    shared_count_minus_byte_b=count_vs_byte, shared_count_same_schedule_as_byte=same_schedule))
    assert sum(r["arithmetic"] == "support" for r in traffic) == 88
    args.output.mkdir(parents=True, exist_ok=False)
    for name, rows in (("traffic_breakdown", traffic), ("grouping_statistics", grouping),
                       ("prediction_accuracy", prediction), ("capacity", capacity), ("runtime", runtime),
                       ("development_comparison", comparisons)):
        write_csv(args.output/f"{name}.csv", rows)
    write_json(args.output/"validation.json", verification)
    write_json(args.output/"host_profile.json", profiles)
    write_json(args.output/"evidence.json", dict(cases=sources, exp011_metrics_sha256=digest(metrics_path),
        phase3_evidence_sha256=digest(args.phase3/"evidence.json"),
        phase3_baseline_schema_repair=repair,
        new_manifests={p: read(args.raw/p/"manifest.json") for p in PATCHES},
        report_source_sha256=digest(Path(__file__))))
    heatmap(args.output/"savings-heatmap.svg", lookup)
    for patch in DEVELOPMENT:
        for budget in BUDGETS:
            data = [(p, [[n/1e6 for n in (r["x_payload_b"]+r["x_pointer_b"],
                      r["schedule_control_b"]+r["address_index_b"], r["partial_read_b"]+r["partial_write_b"],
                      r["output_reorder_b"], r["output_b"])]]) for p in POLICY_ORDER
                    if (r := lookup[patch,budget,p])["status"] == "ok"]
            chart(args.output/f"traffic-{patch}-{budget}.svg", f"{patch} at {budget} KiB",
                  "Full support | Row/Tile32: 0% cache | Other policies: 25% cache",
                  "MB", ["X read","Schedule + directory","Partial","Temporary CSR","Final CSR"], data, ["stack"])
    write_summary(args.output, traffic, runtime, prediction, grouping, comparisons, verification)


def write_summary(out, traffic, runtime, prediction, grouping, comparisons, verification):
    support = [r for r in traffic if r["arithmetic"] == "support"]
    new = [r for r in runtime if r["patch"] != "patch_3_2" and r["arithmetic"] == "support"]
    kinds = Counter(r["reuse"] for r in new if r["status"] == "ok")
    values = [r for r in traffic if r["arithmetic"] == "value" and r["patch"] != "patch_3_2"]
    groups = [r for r in support if r["policy"] in GROUPS and r["status"] == "ok"
              and r["selected_policy"] != "cell_cached"]
    max_error = max(r["absolute_error_b"] for r in prediction if r["arithmetic"] == "support")
    max_temp_error = max(abs(r["error_output_reorder"]) for r in prediction if r["arithmetic"] == "support")
    better = sum((r["best_group_gain_b"] or 0) > 0 for r in comparisons)
    group_temp = [r for r in groups if r["output_path"] == "group_temp_then_csr"]
    ordered = [r for r in groups if r["output_path"] == "group_ordered"]
    input_savers = [r for r in ordered if r["observed_x_gain_b"] > 0]
    absorptions = sum(r["grouped_bin_fanout_gain_b"] == 0 for r in groups)
    both = [r for r in comparisons if r["shared_count_minus_byte_b"] is not None]
    adaptive = [r for r in runtime if r["patch"] != "patch_3_2" and r["arithmetic"] == "support"
                and r["policy"] == "adaptive"]
    lines = ["# EXP-013 Phase 4 — 개발 패치 비교", "",
             f"- 통합 support {len(support)}개 가운데 {sum(r['status']=='ok' for r in support)}개 통과.",
             f"- Phase 4 support 66개 중 실제 모델 실행 {kinds['none']}개, EXP-012 재사용 "
             f"{kinds['exp012']}개, 동일 B3 재사용 {kinds['same_b3']}개, 제외 {sum(r['status']!='ok' for r in new)}개.",
             f"- 신규 F18 value 검증 {len(values)}개. 해시는 패치·산술별 독립 CSR과 대조했다.", "",
             "| 패치 | KiB | B3 (B) | 최선 그룹 | 그룹 순절감 (B) | Adaptive | Oracle 차이 (B) |",
             "| --- | ---: | ---: | --- | ---: | --- | ---: |"]
    for r in comparisons:
        gain = r["best_group_gain_b"]
        lines.append(f"| {r['patch']} | {r['budget_kib']} | {r['baseline_b']:,} | {r['best_group'] or '—'} "
                     f"| {f'{gain:,}' if gain is not None else '—'} | {r['adaptive']} | {r['oracle_gap_b']:,} |")
    lines.extend(("", "## 연구 질문", "",
        f"- RQ1. 순절감이 양수인 그룹 후보가 존재한 조합은 {better}/8개였다. "
        f"연속 순서 출력 {len(ordered)}개 중 X를 절감한 조건은 {len(input_savers)}개였고, "
        f"이 중 기타 비용이 X 절감 이상인 조건은 "
        f"{sum(r['other_net_increase_b'] >= r['observed_x_gain_b'] for r in input_savers)}개였다. "
        "EXP-011의 payload replay 대비 절감 상한 및 linked-once + bin당 포인터 2개 가정은 "
        "B3 대비 관측 X 차이와 함께 traffic CSV에 기록했다.",
        f"- RQ2. Shared-count와 Shared-byte의 kernel DRAM이 달랐던 경우는 "
        f"{sum(r['shared_count_minus_byte_b'] != 0 for r in both)}/{len(both)}개 조합이었다. "
        f"최대 차이는 {max((abs(r['shared_count_minus_byte_b']) for r in both), default=0):,} B였고, "
        f"그룹 및 스케줄 해시가 일치한 경우는 {sum(r['shared_count_same_schedule_as_byte'] for r in both)}개였다.",
        f"- RQ3. 같은 순서의 edge별 shadow replay 대비 fan-out 추가 DRAM 절감이 0 B인 경우는 "
        f"{absorptions}/{len(groups)}개 그룹 조건이었다.",
        f"- RQ4. 임시 CSR 경로를 사용한 그룹 조건은 {len(group_temp)}개였다. 이 중 재정렬 비용이 "
        f"X 절감보다 컸던 경우는 {sum(r['output_reorder_b'] > r['observed_x_gain_b'] for r in group_temp)}개였다.",
        f"- RQ5. B3 fallback은 {sum(r['adaptive']=='cell_cached' for r in comparisons)}/8개였다. "
        f"놓친 최적화 기회 {sum(r['missed_opportunity'] for r in comparisons)}개, "
        f"B3보다 불리한 선택 {sum(r['grouping_regression'] for r in comparisons)}개. "
        f"Support 최대 절대 예측 오차는 {max_error:,} B였고 임시 CSR 항목의 최대 오차는 "
        f"{max_temp_error:,} B였다.",
        "- RQ6. 용량 제외 수는 탐색 중 상계를 초과한 고유 그룹 튜플이다. 그룹 크기, 기여 p90/p50, "
        "그룹 간 DRAM 재읽기 및 상계와 실행 peak의 차이는 grouping·capacity CSV에 있다.", ""))
    for b in BUDGETS:
        selected = [r for r in grouping if r["arithmetic"] == "support" and r["policy"] == "adaptive"
                    and r["budget_kib"] == b]
        lines.append(f"  {b} KiB Adaptive 제외 후보 수는 " +
                     ", ".join(f"{r['patch']} {r['bound_rejections']:,}개" for r in selected) + "였다.")
    lines.extend(("", "## 실행과 해석", ""))
    if adaptive:
        seconds = [float(r["adaptive_search_and_prediction_seconds"]) for r in adaptive]
        peak = max(int(r["adaptive_search_and_prediction_sampled_peak_rss_bytes"]) for r in adaptive)
        growth = max(int(r["adaptive_search_and_prediction_sampled_peak_rss_bytes"]) -
                     int(r["adaptive_search_and_prediction_rss_start_bytes"]) for r in adaptive)
        lines.append(f"- Phase 4 Adaptive 탐색·예측은 support 조건당 {min(seconds):.2f}–{max(seconds):.2f}초, "
                     f"해당 구간 최대 프로세스 RSS {peak/1024**2:.1f} MiB였다. "
                     f"구간 시작 대비 최대 증가량은 {growth/1024**2:.1f} MiB였다. RSS는 50 ms 샘플이다.")
    lines.append(f"- Phase 4 support의 조건별 시간 합계는 {sum(r['seconds'] for r in new):.2f}초다. "
                 "입력 로딩과 공통 전처리 및 독립 CSR의 전체 프로파일은 host_profile.json을 참고한다.")
    for patch in PATCHES:
        value_proofs = [v["validation"] for k,v in verification.items() if k.startswith(patch+"/value-")]
        support_nnz = verification[f"{patch}/support-64-cell_cached"]["validation"]["output_nnz"]
        value_nnz = value_proofs[0]["output_nnz"]
        lines.append(f"- {patch} support/value nnz는 {support_nnz:,}/{value_nnz:,}였다. "
                     f"차이 {support_nnz-value_nnz:,}개는 양자화에 해당한다.")
    lines.extend(("- Row·Tile32는 캐시 0% 및 B3 Temp CSR을 사용한다. 나머지는 캐시 25%와 공통 reserve를 사용한다.",
        "- B3와 각 후보는 cold cache로 시작하며, 그룹 경계에서는 해당 후보의 cache/staging 상태가 이어진다. "
        "그룹별 B3 전환과 그룹 accumulator spill/reload는 미구현이다.",
        "- B3 비교용 statistics_match는 모델 통계와 독립 통계를 비교해 생성한다. "
        "matches_exp011_float64_nnz는 독립 CSR nnz와 EXP-011 nnz를 비교해 생성한다. "
        "Phase 3 원본 및 수정 파생 기록은 그대로 보존했다.",
        "- 모델의 시간·RSS는 호스트 측정이다. DRAM 감소율은 논리 비용이며 FPGA 지연·에너지는 미측정이다.",
        ("- Phase 5 검토 근거로는 B3를 기본으로 유지하는 쪽이 우세하다. 그룹화를 다시 검토할 때는 "
         "canonical 출력 경로와 사전 탐색 비용을 함께 개선할 조건이 필요하다."
         if better == 0 else
         "- Phase 5에서는 이득이 관측된 패치·예산의 F18 결과, 출력 경로 비용과 호스트 예측 비용을 함께 검토한다."),
        "", "## 명령", "", "```powershell",
        '$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }',
        "& $python -B -m unittest experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v",
        "& $python -B -m experiments.exp013.phase4 --data-root $dataRoot --output $raw",
        "& $python -B -m experiments.exp013.phase4_report --raw $raw --output $report",
        "```", "", "스레드 설정은 OMP_NUM_THREADS, OPENBLAS_NUM_THREADS, MKL_NUM_THREADS 각각 1이다."))
    lines.append("재개할 때는 같은 출력 경로와 `--patch`를 사용해 중단된 패치의 완료 checkpoint를 재사용할 수 있다.")
    (out/"README.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
