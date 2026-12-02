"""Build portable summaries from the separately checkpointed Phase 3 cases."""
import argparse
import csv
from pathlib import Path

from experiments.exp012.phase4 import write_json
from experiments.exp012.phase6 import chart
from experiments.exp012.validation import digest

from .grouping import POLICIES
from .phase3 import CONTROLS, read


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with path.open(encoding="utf-8", newline="") as stream:
        roundtrip = list(csv.DictReader(stream))
    if len(roundtrip) != len(rows) or any(
        actual[k] != ("" if v is None else str(v))
        for row, actual in zip(rows, roundtrip) for k, v in row.items()
    ):
        raise AssertionError(f"CSV round-trip failure: {path.name}")


def flatten(row, prefix=""):
    for key, value in row.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from flatten(value, name + "_")
        else:
            yield name, value


def measured(row):
    return row["result"].get("kernel_dram_total_bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths = {p.stem.removeprefix("case-"): p for p in args.raw.glob("case-*.json")}
    for p in args.raw.glob("repaired-*.json"):
        paths[p.stem.removeprefix("repaired-")] = p
    rows = {name: read(p) for name, p in paths.items()}
    for budget in (64, 512):
        for policy in (*CONTROLS, *POLICIES):
            if f"support-{budget}-{policy}" not in rows:
                raise ValueError(f"Missing support-{budget}-{policy}")
    for name, row in rows.items():
        if row["result"]["status"] == "ok":
            if not row["validation"]["passed"] or not row.get("baseline_check", {"passed": True})["passed"]:
                raise ValueError(f"Unvalidated result {name}")
            result = row["result"]
            active = result.get("fanout_updates",
                                result.get("arithmetic_statistics", {}).get("active_contributions"))
            if active != row["validation"]["reference_statistics"]["active_contributions"]:
                raise ValueError(f"Active contribution count differs from the independent reference: {name}")
            if any(result["live"].values()):
                raise ValueError(f"Live state after drain: {name}")
            mode = row["configuration"]["arithmetic"]
            canonical = rows[f"{mode}-64-cell_cached"]["validation"]["sha256"]
            if row["validation"]["sha256"] != canonical:
                raise ValueError(f"Canonical CSR hashes differ within arithmetic mode: {name}")
    args.output.mkdir(parents=True, exist_ok=False)
    traffic, grouping, predictions, capacity, validation, runtime, decisions = [], [], [], [], {}, [], {}
    for case, row in sorted(rows.items(), key=lambda entry: (
        entry[1]["configuration"]["arithmetic"] != "support", entry[1]["configuration"]["budget_kib"],
        (*CONTROLS, *POLICIES).index(entry[1]["configuration"]["policy"])
    )):
        cfg, result = row["configuration"], row["result"]
        mode, budget, policy = (cfg[key] for key in ("arithmetic", "budget_kib", "policy"))
        base = rows[f"{mode}-{budget}-cell_cached"]
        keys = dict(case=case, arithmetic=mode, budget_kib=budget, policy=policy, status=result["status"],
                    selected_policy=cfg["selected_policy"], cache_pct=cfg["cache_pct"], output_path=cfg["output_path"])
        event_keys = ("cache_hit", "adjacent_hit", "x_pointer_read", "partial_read", "partial_write",
                      "temp_read", "temp_write", "final_write", "schedule_read", "group_schedule_read")
        if result["status"] == "ok":
            costs = result["breakdown"]
            observed = measured(base)-measured(row)
            delta = {f"delta_{k}_b": v-costs[k] for k, v in base["result"]["breakdown"].items()}
            traffic.append(keys | dict(kernel_dram_b=measured(row), observed_gain_b=observed,
                           observed_gain_pct=100*observed/measured(base),
                           x_dram_misses=result["events"].get("x_pointer_read", {}).get("count", 0),
                           pcie_h2d_total_b=result["pcie"]["h2d_x"]+result["pcie"]["h2d_schedule"])
                           | {f"{k}_b": v for k, v in costs.items()} | delta
                           | dict(flatten(result["pcie"], "pcie_")) | dict(flatten(result["dma_dram"], "dma_"))
                           | dict(flatten({k: result["events"].get(k, dict(count=0, entries=0, payload=0, metadata=0))
                                           for k in event_keys}, "event_")))
            allocation, peak = result["capacity"], result["peak"]
            capacity.append(keys | dict(flatten(allocation, "allocated_")) | dict(flatten(peak, "peak_"))
                            | dict(capacity_checks=result["capacity_checks"], headroom_b=allocation["total"]-peak["total"],
                                   checks_passed=peak["total"] <= allocation["total"]
                                   and peak["accumulator"] <= allocation["accumulator"]))
        else:
            traffic.append(keys)
            capacity.append(keys)
        diag = row.get("grouping", {})
        grouping.append(keys | dict(flatten(diag)) | dict(
            phase2_policy_fallback_scope="patch" if row["patch_fallback"] else "none",
            group_policy_fallbacks=0, patch_fallbacks=int(row["patch_fallback"]),
            fallback_reason=row["fallback_reason"],
            grouped_cell_fraction=diag.get("grouped_cells", 0)/11840,
            noncontiguous_group_fraction=diag["noncontiguous_groups"]/diag["groups"] if "groups" in diag else None,
            contribution_p90_p50_ratio=(diag["active_group_contributions"]["p90"] /
                diag["active_group_contributions"]["p50"] if diag.get("active_group_contributions", {}).get("p50")
                else None),
            bound_rejected_candidate_groups=row["bound_rejected_candidate_groups"]))
        if row["prediction"] is not None and result["status"] == "ok":
            predicted = row["prediction"]
            if policy == "adaptive":
                predicted = (predicted["baseline"] if row["patch_fallback"] else
                             predicted["estimates"][cfg["selected_policy"]]["cost"])
            predicted_delta = {k: v-predicted[k] for k, v in base["prediction"].items()}
            observed_delta = {k: base["result"]["breakdown"][k]-v
                              for k, v in result["breakdown"].items()}
            forecast = sum(predicted_delta.values())
            signed = forecast-observed
            pred_row = keys | dict(predicted_gain_b=forecast, observed_gain_b=observed,
                                   signed_error_b=signed, absolute_error_b=abs(signed),
                                   prediction_sign_agrees=(forecast > 0) == (observed > 0))
            pred_row.update({f"predicted_gain_{k}_b": v for k, v in predicted_delta.items()})
            pred_row.update({f"observed_gain_{k}_b": v for k, v in observed_delta.items()})
            if policy == "adaptive" and mode == "support":
                static = [rows[f"support-{budget}-{p}"] for p in POLICIES[:-1]]
                oracle = min((candidate for candidate in static if measured(candidate) is not None), key=measured)
                regret = measured(row)-measured(oracle)
                pred_row.update(oracle_policy=oracle["configuration"]["policy"], oracle_kernel_dram_b=measured(oracle),
                                oracle_gap_b=regret,
                                decision=("missed_opportunity" if row["patch_fallback"] and regret > 0 else
                                          "correct_fallback" if row["patch_fallback"] else
                                          "regression" if observed < 0 else
                                          "oracle_match" if regret == 0 else "positive_suboptimal"))
                decisions[budget] = pred_row
            predictions.append(pred_row)
        elif result["status"] == "infeasible":
            predictions.append(keys | {"exclusion_reason": result["reason"]})
        runtime.append(keys | dict(started_utc=row["started_utc"], ended_utc=row["ended_utc"],
                                   seconds=row["seconds"], reused_datapath_from=row.get("reused_datapath_from"))
                       | {f"{item['phase']}_{field}": item[field] for item in row["profile"]
                          for field in ("seconds", "sampled_peak_rss_bytes")})
        validation[case] = dict(status=result["status"], validation=row.get("validation"),
                                baseline_check=row.get("baseline_check"),
                                validated_raw_contributions=row.get("validated_raw_contributions"),
                                verified_active_contributions=(row["validation"]["reference_statistics"]
                                                               ["active_contributions"]
                                                               if result["status"] == "ok" else None))
    for name, table in (("traffic_breakdown", traffic), ("grouping_statistics", grouping),
                        ("prediction_accuracy", predictions), ("capacity", capacity), ("runtime", runtime)):
        write_csv(args.output/f"{name}.csv", table)
    write_json(args.output/"validation.json", validation)
    manifest = read(args.raw/"manifest.json")
    resume = args.raw/"manifest-resume.json"
    resume_manifest = read(resume) if resume.exists() else None
    if resume_manifest:
        resume_manifest["command"].append("--resume-baseline-schema-repair")
    profiles = sorted(args.raw.glob("runtime-*.json"))
    failures = sorted(args.raw.glob("failure-*.json"))
    completed_profiles = {p.name: read(p) for p in profiles}
    write_json(args.output/"host_profile.json", dict(
        completed_attempts=completed_profiles,
        failed_attempts={p.name: read(p) for p in failures}))
    write_json(args.output/"evidence.json", dict(
        raw_root=args.raw.as_posix(), manifest=manifest, resume_manifest=resume_manifest,
        case_files={k: dict(file=p.name, sha256=digest(p)) for k, p in sorted(paths.items())},
        original_repaired_checkpoints={p.name: digest(p) for k, repaired in paths.items()
                                       if repaired.name.startswith("repaired-")
                                       for p in (args.raw/f"case-{k}.json",)},
        profile_files={p.name: digest(p) for p in [*profiles, *failures]},
        run_logs={p.name: digest(p) for p in (args.raw/"progress.log", args.raw/"regression-tests.log",
                                              args.raw/"git-before-phase3.txt",
                                              args.raw/"prior-source-hashes.txt") if p.exists()},
        report_source_sha256=digest(Path(__file__))))
    for budget in (64, 512):
        data = []
        for row in traffic:
            if row["arithmetic"] == "support" and row["budget_kib"] == budget and row["status"] == "ok":
                data.append((row["policy"], [[value/1e6 for value in (
                    row["x_payload_b"]+row["x_pointer_b"], row["schedule_control_b"]+row["address_index_b"],
                    row["partial_read_b"]+row["partial_write_b"], row["output_reorder_b"], row["output_b"])]]))
        chart(args.output/f"traffic-{budget}.svg", f"EXP-013 patch_3_2 kernel DRAM at {budget} KiB",
              "Full support | Row/Tile32: 0% cache + temporary CSR | Other policies: 25% cache",
              "MB", ["X read", "Schedule + directory", "Partial", "Temporary CSR", "Final CSR"], data, ["stack"])
    support = [r for r in traffic if r["arithmetic"] == "support"]
    value = [r for r in traffic if r["arithmetic"] == "value"]
    summary = ["# EXP-013 Phase 3 — patch_3_2", "",
               f"Support {len(support)}개 조건 중 {sum(r['status'] == 'ok' for r in support)}개 통과. "
               f"F18 value {len(value)}개 조건 중 {sum(r['status'] == 'ok' for r in value)}개 통과.", "",
               "| 정책 | 64 KiB kernel DRAM (B) | 512 KiB kernel DRAM (B) |",
               "| --- | ---: | ---: |"]
    for policy in (*CONTROLS, *POLICIES):
        results = [measured(rows[f"support-{b}-{policy}"]) for b in (64, 512)]
        cells = [f"{n:,}" if n is not None else "infeasible" for n in results]
        summary.append(f"| {policy} | {cells[0]} | {cells[1]} |")
    summary.extend(("", "## 사전 선택과 사후 oracle", ""))
    for budget, item in decisions.items():
        summary.append(f"- {budget} KiB는 `{item['selected_policy']}`을 선택했다. "
                       f"예상·관측 순절감은 각각 {item['predicted_gain_b']:,} B와 {item['observed_gain_b']:,} B, "
                       f"oracle 차이는 {item['oracle_gap_b']:,} B다.")
        candidates = [r for r in support if r["budget_kib"] == budget and r["status"] == "ok"
                      and r["policy"] in POLICIES[1:-1] and r["selected_policy"] != "cell_cached"]
        if candidates:
            best = min(candidates, key=lambda r: r["kernel_dram_b"])
            x_gain = best["delta_x_payload_b"]+best["delta_x_pointer_b"]
            other_change = x_gain-best["observed_gain_b"]
            summary.append(f"  그룹 후보 중 최소 트래픽은 `{best['policy']}`의 {best['kernel_dram_b']:,} B였다. "
                           f"B3 대비 X 절감 {x_gain:,} B와 그 외 비용 순증가 {other_change:,} B를 기록했다.")
        errors = [r["absolute_error_b"] for r in predictions if r["arithmetic"] == "support"
                  and r["budget_kib"] == budget and "absolute_error_b" in r]
        summary.append(f"  예측 가능 조건의 최대 절대 오차는 {max(errors):,} B다.")
        waste = [r for r in predictions if r["arithmetic"] == "support" and r["budget_kib"] == budget
                 and r["output_path"] == "group_temp_then_csr" and "absolute_error_b" in r]
        if waste:
            largest = max(waste, key=lambda r: r["absolute_error_b"])
            delta_temp = largest["observed_gain_output_reorder_b"]-largest["predicted_gain_output_reorder_b"]
            summary.append(f"  `{largest['policy']}`의 Temp CSR 상계는 관측 비용보다 {delta_temp:,} B 컸다.")
    sampled = [stamp for stages in completed_profiles.values() for stamp in stages]
    skipped = sum(row.get("reused_datapath_from") is not None for row in rows.values())
    simulated = sum(row["result"]["status"] == "ok" and not row.get("reused_datapath_from")
                    for row in rows.values())
    summary.extend(("", "## 정확성 및 실행 자원", "",
                    f"- {simulated}개 모델 실행과 {skipped}개 동일 데이터 경로 재사용을 기록했다."))
    if sampled:
        max_rss = max(stamp["sampled_peak_rss_bytes"] for stamp in sampled)
        adaptive_cost = sum(stamp["seconds"] for stamp in sampled if stamp["phase"] == "adaptive_search_and_prediction")
        summary.append(f"- 완료 시도의 최대 샘플 RSS는 {max_rss/1024**3:.2f} GiB였다. "
                       f"Adaptive 탐색·예측에 총 {adaptive_cost:.2f}초를 사용했다.")
    for budget in (64, 512):
        support_nnz = rows[f"support-{budget}-cell_cached"]["validation"]["output_nnz"]
        value_nnz = rows[f"value-{budget}-cell_cached"]["validation"]["output_nnz"]
        summary.append(f"- {budget} KiB B3 support nnz는 {support_nnz:,}, F18 value nnz는 "
                       f"{value_nnz:,}이다. 양자화에 따른 차이는 {support_nnz-value_nnz:,}개다.")
    group_support = [row.get("grouping", {}) for row in rows.values()
                     if row["configuration"]["arithmetic"] == "support" and row.get("grouping", {}).get("groups")]
    if group_support and all(not any(g["within_group_dram_bytes_removed"].values()) for g in group_support):
        summary.append("- 같은 그룹 스케줄 안에서 edge별 dispatch를 bin별로 합쳐 추가로 줄어든 DRAM 바이트는 "
                       "모든 그룹 support 조건에서 0 B였다. 같은 bin을 연달아 방문하는 shadow replay에서도 "
                       "기존 staging/cache가 중복 DRAM 접근을 흡수했다.")
    summary.extend(("", "## 비교 범위", "",
        "- Row·Tile32는 EXP-012 B3 Temp CSR 및 캐시 0%다. 나머지는 EXP-012 기준 캐시 25%와 reserve를 사용한다.",
        "- Kernel 합계는 X, schedule/control, address/index, partial read/write, 최종 CSR, 재정렬의 합이다. "
        "CSV의 event 열은 같은 항목의 세부 내역이며 PCIe와 DMA는 별도 경계다.",
        "- B3 기준과 각 후보는 cold cache로 시작한다. 동일 후보의 그룹 사이에서는 cache LRU와 staging 상태가 이어진다. "
        "그룹 내 DRAM 절감 항목은 같은 그룹 스케줄의 fan-out을 edge별 접근으로 풀어 쓴 shadow replay와의 차이다. "
        "실제 B3 대비 X 차이는 별도 열에 있다.",
        "- Adaptive는 패치 전체 스케줄 하나를 고른다. 개별 singleton은 그룹 실행기의 일반 경로에서 처리하며 "
        "그룹별 B3 전환 및 부분 spill은 구현 범위 밖이다.",
        "- 비용 예측은 입력 incidence, row 길이와 active weight만 사용해 각 스케줄의 캐시를 재생한다. "
        "최종 CSR 공통 비용은 양쪽 상계에서 상쇄되며, Temp CSR은 중복 gene을 제거하기 전의 row nnz 상계로 가격을 매긴다.",
        "- 메모리 제외 수는 그룹 탐색 과정에서 시도한 고유 튜플 중 accumulator 상계 초과 건수다. "
        "후보 전체 모집단이나 제외 그룹의 실제 필요 메모리는 이 값으로 추정할 수 없다.",
        "- 수치는 논리 DRAM 트래픽이다. 시간 및 RSS는 호스트 시뮬레이터 기록이며 FPGA latency·에너지 평가는 별도다.",
        "", "원본 설정별 JSON과 진행 로그는 evidence.json에 기록된 로컬 실행 디렉터리에 있다.",
        "", "## 재현 명령", "", "```powershell",
        "$env:OMP_NUM_THREADS = '1'", "$env:OPENBLAS_NUM_THREADS = '1'", "$env:MKL_NUM_THREADS = '1'",
        '$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }',
        "& $python -B -m unittest experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v",
        "& $python -B -m experiments.exp013.phase3 --data-root $dataRoot --output $raw",
        "& $python -B -m experiments.exp013.phase3_report --raw $raw --output $report", "```"))
    if resume_manifest:
        summary.extend(("", "첫 실제 실행의 64 KiB 기준은 기존 기록의 검증 필드 2개가 빠져 게이트에서 멈췄다. "
                        "기록된 산술 통계와 EXP-011 nnz를 대조해 필드를 채운 후 `--resume-baseline-schema-repair`로 재개했다. "
                        "원본 checkpoint는 보존했고, 입력을 재로딩한 뒤 기준 모델 결과를 재사용했다."))
    (args.output/"README.md").write_text("\n".join(summary)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
