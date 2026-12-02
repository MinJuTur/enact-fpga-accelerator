"""Validate held-out checkpoints and report results against the frozen decision."""
import argparse
import csv
from collections import Counter
from pathlib import Path

from experiments.exp012.phase4 import write_json
from experiments.exp012.validation import digest

from .phase3 import read
from .phase3_report import flatten, write_csv
from .phase6 import FROZEN, preflight


def total(row):
    return row["result"].get("kernel_dram_total_bytes")


def held_out(raw, protocol):
    cases, profiles, provenance, selections, refs = {}, {}, {}, {}, {}
    for patch in protocol["evaluation_patches"]:
        folder = raw/patch
        manifest = read(folder/"manifest.json")
        completion = read(folder/"completion.json")
        assert completion["patch"] == patch and manifest["frozen_sha256"] == FROZEN
        for path, checksum in manifest["provenance"]["phase6_sources"].items():
            assert digest(Path(path)) == checksum, path
        index_path = folder/"case-index.json"
        assert digest(index_path) == completion["case_index_sha256"]
        index = read(index_path)
        for name, checksum in index.items():
            path = folder/name
            assert digest(path) == checksum, path
            row = read(path)
            cfg = row["configuration"]
            assert cfg["patch"] == patch
            key = (patch,cfg["phase"],cfg["budget_kib"],cfg["policy"])
            assert key not in cases and name == f"case-{key[1]}-{key[2]}-{key[3]}.json"
            assert cfg["policy"] in protocol["policies"] and cfg["budget_kib"] in protocol["budget_kib"]
            assert cfg["scenario"]["capacity"] == protocol["configuration"]["capacity_bytes"][str(cfg["budget_kib"])]
            assert cfg["lookahead"] == protocol["configuration"]["lookahead"]
            assert cfg["max_group"] == protocol["configuration"]["max_group"] and cfg["cache_pct"] == 25
            cases[key] = row
            refs["/".join(map(str,key))] = dict(path=path.as_posix(),sha256=checksum)
        support = {(b,p) for v,mode,b,p in cases if v == patch and mode == "support"}
        assert support == {(c["budget_kib"],c["policy"]) for c in protocol["support_conditions"] if c["patch"] == patch}
        selection = completion["selection"]
        candidates = []
        for b,p in sorted(support):
            row = cases[patch,"support",b,p]
            if p == "cell_cached" or row["configuration"]["selected_policy"] == "cell_cached" or total(row) is None:
                continue
            delta = total(row)-total(cases[patch,"support",b,"cell_cached"])
            candidates.append((delta,b,protocol["policies"].index(p),p))
        best=min(candidates,default=None)
        expected_rep=(None if best is None else
                      dict(budget_kib=best[1],policy=best[3],support_gain_b=-best[0]))
        assert selection["representative_group"] == expected_rep
        assert {tuple(x) for x in selection["apparent_wins"]} == {(b,p) for d,b,_,p in candidates if d<0}
        assert {(b,p) for v,m,b,p in cases if v == patch and m == "value"} == {
            tuple(x) for x in selection["value_cases"]}
        wins = {tuple(x) for x in selection["apparent_wins"]}
        confirmation = wins | {(b,"cell_cached") for b,_ in wins}
        assert {(b,p) for v,m,b,p in cases if v == patch and m == "confirmation"} == confirmation
        baseline_pair = {(best[1] if best else min(protocol["budget_kib"]), "cell_cached")}
        assert {tuple(case) for case in selection["value_cases"]} == confirmation | baseline_pair | (
            {(best[1], best[3])} if best else set())
        for b,p in confirmation:
            before = cases[patch,"support",b,p]
            after = cases[patch,"confirmation",b,p]
            assert after["result"] == before["result"] and after["validation"] == before["validation"]
            assert after["confirmation_original_sha256"] == index[f"case-support-{b}-{p}.json"]
        profiles[patch] = {f.name:read(f) for f in sorted(folder.glob("attempt-*.json"))}
        assert any(run["status"]=="ok" for run in profiles[patch].values())
        selections[patch] = selection
        provenance[patch] = dict(manifest=manifest,manifest_sha256=digest(folder/"manifest.json"),
                                 completion=completion,completion_sha256=digest(folder/"completion.json"))
    return cases, profiles, provenance, selections, refs


def plot(path, cases, protocol):
    policies = protocol["policies"][1:]
    contexts = [(p,b) for p in protocol["evaluation_patches"] for b in protocol["budget_kib"]]
    values = {}
    for patch,b in contexts:
        base=total(cases[patch,"support",b,"cell_cached"])
        for policy in policies:
            n=total(cases[patch,"support",b,policy])
            values[patch,b,policy]=None if n is None else 100*(n-base)/base
    width, height = 970, 125 + 46*len(contexts)
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
         '<rect width="100%" height="100%" fill="white"/>',
         '<g font-family="Arial,sans-serif" font-size="14" fill="#172437">',
         '<text x="20" y="32" font-weight="700" font-size="22">Held-out kernel DRAM change vs B3</text>',
         '<text x="20" y="57">Full support • increase is positive • color intensity saturates at ±10%</text>']
    for i,p in enumerate(policies):
        svg.append(f'<text x="{270+180*i}" y="91" text-anchor="middle">{p}</text>')
    for i,(p,b) in enumerate(contexts):
        y=105+46*i
        svg.append(f'<text x="20" y="{y+27}">{p} · {b} KiB</text>')
        for j,policy in enumerate(policies):
            x=185+180*j
            v=values[p,b,policy]
            color="#218167" if v is not None and v < 0 else "#c45743"
            alpha=0 if not v else .12+.54*min(abs(v)/10,1)
            label="infeasible" if v is None else f"{v:+.4f}%"
            svg.extend((f'<rect x="{x}" y="{y}" width="170" height="40" rx="4" fill="#edf1f5"/>',
                        f'<rect x="{x}" y="{y}" width="170" height="40" rx="4" fill="{color}" opacity="{alpha:.3f}"/>',
                        f'<text x="{x+85}" y="{y+25}" text-anchor="middle">{label}</text>'))
    path.write_text("\n".join([*svg,"</g></svg>"]),encoding="utf-8")


def integrate(cases, protocol, metrics):
    evidence = read(Path("results/exp013/phase4/evidence.json"))
    development = {}
    for id, info in evidence["cases"].items():
        patch, label = id.split("/")
        if label.startswith("support-"):
            assert digest(Path(info["path"])) == info["sha256"]
            row = read(Path(info["path"]))
            cfg = row["configuration"]
            development[patch,"support",cfg["budget_kib"],cfg["policy"]] = row
    assert len(development) == 88
    held = {k:v for k,v in cases.items() if k[1] == "support"}
    assert len(held) == 50
    rows, context_rows = [], []
    common = set(protocol["policies"])
    for name, matrix in (("development",development),("held_out",held)):
        contexts = sorted({(p,b) for p,_,b,_ in matrix})
        for patch,b in contexts:
            batch = {p:r for (v,_,k,p),r in matrix.items() if v == patch and k == b}
            valid = {p:total(r) for p,r in batch.items() if total(r) is not None}
            baseline = valid["cell_cached"]
            best = min(valid.values())
            common_best = min(v for p,v in valid.items() if p in common)
            winners = [p for p,v in valid.items() if v == best]
            best_group = min((p for p in valid if p in common-{"cell_cached"}
                              and batch[p]["configuration"]["selected_policy"] != "cell_cached"),
                             key=valid.get,default=None)
            context=dict(dataset=name,patch=patch,budget_kib=b,policy_count=len(batch),
                         feasible_policy_count=len(valid),b3_b=baseline,
                         b3_lowest_or_tied=baseline==best,b3_unique_lowest=baseline==best and len(winners)==1,
                         b3_tied_lowest=baseline==best and len(winners)>1,
                         b3_only_feasible=len(valid)==1,
                         complete_feasible_comparison=len(valid)==len(batch),
                         b3_lowest_or_tied_common=baseline==common_best,lowest_policies="|".join(winners),
                         best_common_group=best_group,best_common_group_gain_b=None if best_group is None
                         else baseline-valid[best_group],exp011_shared_fraction_linked=metrics[patch]["shared_bin_fraction_linked"],
                         exp011_full_contributions=metrics[patch]["contributions"],exp011_cells=metrics[patch]["cells"])
            context_rows.append(context)
            for policy,row in batch.items():
                n = valid.get(policy)
                rows.append(dict(dataset=name,patch=patch,budget_kib=b,policy=policy,
                                 selected_policy=row["configuration"]["selected_policy"],
                                 common_policy=policy in common,status=row["result"]["status"],
                                 kernel_dram_b=n,b3_b=baseline,gain_b=baseline-n if n is not None else None,
                                 gain_pct=100*(baseline-n)/baseline if n is not None else None,
                                 rank_in_stage=1+sum(v<n for v in valid.values()) if n is not None else None,
                                 rank_in_common=(1+sum(v<n for p,v in valid.items() if p in common)
                                                 if n is not None and policy in common else None)))
    assert len(rows)==138 and len(context_rows)==18
    return rows,context_rows


def write_report(out, cases, protocol, profiles, manifest, selections, refs, metrics, log_paths):
    traffic, grouping, predictions, capacity, runtime = [], [], [], [], []
    validation, comparisons = {}, []
    for key,row in cases.items():
        patch,phase,b,policy=key
        cfg,res=row["configuration"],row["result"]
        status=res["status"]
        fields=dict(patch=patch,phase=phase,arithmetic=cfg["arithmetic"],budget_kib=b,policy=policy,
                    selected_policy=cfg["selected_policy"],status=status,output_path=cfg["output_path"],cache_pct=25)
        m=metrics[patch]
        diag=row.get("grouping",{})
        grouping.append(fields | dict(flatten(diag)) | dict(
            bound_rejections=row["bound_rejected_candidate_groups"],patch_fallback=row["patch_fallback"],
            fallback_reason=row["fallback_reason"],group_level_b3_transitions=0,
            grouped_cell_fraction=diag.get("grouped_cells",0)/int(m["cells"]),
            noncontiguous_group_fraction=diag["noncontiguous_groups"]/diag["groups"] if diag.get("groups") else None,
            contribution_p90_p50_ratio=(diag["active_group_contributions"]["p90"]/
                diag["active_group_contributions"]["p50"] if diag.get("active_group_contributions",{}).get("p50") else None)))
        runtime.append(fields | dict(seconds=row["seconds"],started_utc=row["started_utc"],ended_utc=row["ended_utc"])
                       | {f"{s['phase']}_{k}":s[k] for s in row["profile"]
                          for k in ("seconds","rss_start_bytes","sampled_peak_rss_bytes")})
        proof=row.get("validation")
        validation["/".join(map(str,key))]=dict(status=status,validation=proof,reason=res.get("reason"),
                                              validated_raw_contributions=row.get("validated_raw_contributions"),
                                              confirmation_original_sha256=row.get("confirmation_original_sha256"))
        if status != "ok":
            traffic.append(fields | dict(reason=res.get("reason")))
            capacity.append(fields)
            continue
        baseline=cases[patch,phase,b,"cell_cached"]
        v=baseline["validation"]
        assert proof["passed"] and proof["sha256"]==v["sha256"] and proof["support_mismatches"]==0
        if phase=="value":
            assert proof["value_mismatches"]==proof["overflow_mismatches"]==0
        assert row["validated_raw_contributions"]==int(m["contributions"]) and not any(res["live"].values())
        costs,bcost=res["breakdown"],baseline["result"]["breakdown"]
        assert sum(costs.values())==total(row)
        assert sum(e["payload"]+e["metadata"] for k,e in res["events"].items()
                   if k not in {*res["pcie"],"dma_preload","dma_readback"})==total(row)
        assert res["peak"]["total"]<=res["capacity"]["total"] and res["peak"]["accumulator"]<=res["capacity"]["accumulator"]
        delta={k:bcost[k]-v for k,v in costs.items()}
        gain=total(baseline)-total(row)
        assert gain==sum(delta.values())
        x=delta["x_payload"]+delta["x_pointer"]
        fanout=sum(diag.get("within_group_dram_bytes_removed",{}).values())
        extra=dict(kernel_dram_b=total(row),gain_b=gain,gain_pct=100*gain/total(baseline),x_gain_b=x,
                   other_net_increase_b=x-gain,fanout_gain_b=fanout,
                   schedule_without_fanout_x_gain_b=x-fanout if diag.get("groups") else None,
                   exp011_shared_fraction_linked=m["shared_bin_fraction_linked"],exp011_full_contributions=m["contributions"],
                   exp011_payload_replay_upper_b=m["payload_saved_4_2_bytes"],
                   x_dram_misses=res["events"].get("x_pointer_read",{}).get("count",0))
        events={k:res["events"].get(k,dict(count=0,metadata=0,payload=0,entries=0))
                for k in ("cache_hit","adjacent_hit","input_read","x_pointer_read","schedule_read",
                          "group_schedule_read","partial_read","partial_write","temp_read","temp_write","final_write")}
        traffic.append(fields | extra | dict(flatten(res["pcie"],"pcie_")) | dict(flatten(res["dma_dram"],"dma_")) |
                       dict(flatten(events,"event_")) | {f"{k}_b":v for k,v in costs.items()} |
                       {f"delta_{k}_b":v for k,v in delta.items()})
        capacity.append(fields | dict(flatten(res["capacity"],"allocated_")) | dict(flatten(res["peak"],"peak_"))
                        | dict(checks=res["capacity_checks"],group_metadata_peak_b=res.get("group_metadata_peak"),
                               bound_peak_minus_active_b=diag.get("max_bound_minus_accumulator_peak")))
        forecast={k:v-row["prediction"][k] for k,v in row["base_prediction"].items()}
        err={k:v-delta[k] for k,v in forecast.items()}
        predictions.append(fields | dict(predicted_gain_b=sum(forecast.values()),observed_gain_b=gain,
                            signed_error_b=sum(err.values()),absolute_error_b=abs(sum(err.values())),
                            sign_agrees=(sum(forecast.values())>0)==(gain>0)) |
                           dict(flatten(forecast,"forecast_")) | dict(flatten(err,"error_")))
        if phase=="value" and policy!="cell_cached":
            comparisons.append(dict(patch=patch,budget_kib=b,policy=policy,value_gain_b=gain,
                                    support_gain_b=total(cases[patch,"support",b,"cell_cached"])-
                                                   total(cases[patch,"support",b,policy])))
    integrated, contexts = integrate(cases,protocol,metrics)
    out.mkdir(parents=True,exist_ok=False)
    for name,table in (("traffic_breakdown",traffic),("grouping_statistics",grouping),("prediction_accuracy",predictions),
                       ("capacity",capacity),("runtime",runtime),("integrated_comparison",integrated),("context_ranking",contexts)):
        write_csv(out/f"{name}.csv",table)
    write_json(out/"validation.json",validation)
    write_json(out/"host_profile.json",profiles)
    write_json(out/"evidence.json",dict(cases=refs,patch_provenance=manifest,value_selection=selections,
               frozen_sha256=FROZEN,report_source_sha256=digest(Path(__file__)),
               log_sha256={p.as_posix():digest(p) for p in log_paths if p.exists()}))
    plot(out/"held-out-change.svg",cases,protocol)
    write_summary(out,cases,protocol,contexts,profiles,selections,predictions,comparisons,
                  sum(p.read_text(encoding="utf-8").count("REUSE CHECKPOINT ")
                      for p in log_paths if p.name=="progress.log" and p.exists()))


def write_summary(out,cases,protocol,contexts,profiles,selections,predictions,comparisons,reused):
    held=[r for r in contexts if r["dataset"]=="held_out"]
    support=[r for k,r in cases.items() if k[1]=="support"]
    ns=Counter(r["result"]["status"] for r in support)
    values=[r for k,r in cases.items() if k[1]=="value"]
    nv=Counter(r["result"]["status"] for r in values)
    confirm=[r for k,r in cases.items() if k[1]=="confirmation"]
    unique=sum(r["b3_unique_lowest"] for r in held)
    tied=sum(r["b3_tied_lowest"] for r in held)
    only_b3=sum(r["b3_only_feasible"] for r in held)
    complete=sum(r["complete_feasible_comparison"] for r in held)
    complete_lowest=sum(r["complete_feasible_comparison"] and r["b3_lowest_or_tied"] for r in held)
    wins=sum(len(v["apparent_wins"]) for v in selections.values())
    failures=sum(run["status"]=="failed" for attempts in profiles.values() for run in attempts.values())
    all_stages=[s for patches in profiles.values() for run in patches.values() for s in run["profile"]]
    peak=max(s["sampled_peak_rss_bytes"] for s in all_stages)
    ordered=[r for r in support if r["result"]["status"]=="ok" and r.get("grouping",{}).get("groups")]
    fanout_zero=sum(not any(r["grouping"]["within_group_dram_bytes_removed"].values()) for r in ordered)
    temp_paths=sum(r["configuration"]["output_path"]=="group_temp_then_csr" for r in ordered)
    rejected={b:sum(r["bound_rejected_candidate_groups"] or 0 for r in support
                    if r["configuration"]["budget_kib"]==b) for b in protocol["budget_kib"]}
    lines=["# EXP-013 Phase 6 — held-out 평가", "",
        f"Support {ns['ok']}/50 통과, 용량 제외 {ns['infeasible']}개. F18 value {nv['ok']}/{len(values)} 통과. "
        f"확인 재실행 {len(confirm)}개. 실행 가능 정책 기준 B3 단독 최저 {unique}/10, 공동 최저 {tied}/10. "
        f"단독 최저 집계에는 B3만 실행 가능한 조합 {only_b3}개가 포함된다. 확인된 양의 support 순이득 {wins}개.", "",
        (f"사전 판정 규칙에 따라 완전 비교 {complete}개 중 {complete_lowest}개가 B3 기본 선택을 지지한다. "
         "용량 제외가 있는 조합에는 실행 가능한 정책만 표시했다." if not wins
         else "사전 판정 규칙에 따라 B3보다 낮은 재현 조건을 반례 및 적용 한계로 남긴다."), "",
        "| 패치 | KiB | 실행 가능 / 전체 | B3 (B) | 최선 그룹 | 그룹 순절감 (B) | 최저 정책 |",
        "| --- | ---: | ---: | ---: | --- | ---: | --- |"]
    for row in held:
        gain=row["best_common_group_gain_b"]
        lines.append(f"| {row['patch']} | {row['budget_kib']} | {row['feasible_policy_count']}/{row['policy_count']} | {row['b3_b']:,} | "
                     f"{row['best_common_group'] or '—'} | {f'{gain:,}' if gain is not None else '—'} | "
                     f"{row['lowest_policies'].replace('|', ', ')} |")
    lines.extend(("", "## 정확성·작업량", ""))
    for patch in protocol["evaluation_patches"]:
        row=next(r for r in held if r["patch"]==patch)
        support_nnz=cases[patch,"support",64,"cell_cached"]["validation"]["output_nnz"]
        value=next(r for (p,phase,_,policy),r in cases.items()
                   if p==patch and phase=="value" and policy=="cell_cached")
        value_nnz=value["validation"]["output_nnz"]
        representative=selections[patch]["representative_group"]
        choice= "실행 가능한 그룹 없음" if representative is None else f"{representative['policy']} / {representative['budget_kib']} KiB"
        lines.append(f"- {patch} · linked 공유율 {100*float(row['exp011_shared_fraction_linked']):.2f}%, "
                     f"세포 {int(row['exp011_cells']):,}개, 기여 {int(row['exp011_full_contributions']):,}개, 사후 대표 {choice}, "
                     f"support/value nnz {support_nnz:,}/{value_nnz:,}.")
    lines.extend(("", "대표 조건은 support 실행 후 최선 그룹의 B3 대비 바이트 차이로 골랐다. "
                  "양자화에 따른 nnz 차이는 트래픽 순위와 별도다. 패치는 동일 조직에서 나왔다.", ""))
    lo=min(held,key=lambda r:float(r["exp011_shared_fraction_linked"]))["patch"]
    hi=max(held,key=lambda r:float(r["exp011_shared_fraction_linked"]))["patch"]
    for patch in (lo,hi):
        outcomes=[r for r in held if r["patch"]==patch]
        results=[f"{r['budget_kib']} KiB에서 {r['best_common_group_gain_b']:,} B"
                 if r["best_common_group_gain_b"] is not None else f"{r['budget_kib']} KiB에서 그룹 제외"
                 for r in outcomes]
        lines.append(f"공유율 {'최저' if patch==lo else '최고'} 패치 {patch}의 최선 그룹 순절감은 "
                     + ", ".join(results) + "였다.")
    if comparisons:
        lines.extend(("대표 및 승리 후보의 순절감은 각각 동일 산술의 B3 바이트에서 후보 바이트를 뺀 값이다.", "",
                      "| 패치 | KiB | 정책 | Support 순절감 (B) | Value 순절감 (B) |",
                      "| --- | ---: | --- | ---: | ---: |"))
        lines.extend(f"| {r['patch']} | {r['budget_kib']} | {r['policy']} | {r['support_gain_b']:,} | "
                     f"{r['value_gain_b']:,} |" for r in comparisons)
    error=max((r["absolute_error_b"] for r in predictions if r["phase"]=="support"),default=0)
    lines.extend(("", "## 실행과 비교 경계", "",
        f"- support 모델 성공 실행 {ns['ok']}개, capacity 제외 {ns['infeasible']}개. "
        f"F18 성공 실행 {nv['ok']}개, 확인 재실행 {len(confirm)}개, checkpoint 재사용 {reused}건, 실패 시도 {failures}건. "
        "기존 개발 support 88개는 원본 JSON에서 통합했다.",
        f"- 동일 스케줄 shadow replay 대비 fan-out 추가 절감이 0 B인 그룹은 {fanout_zero}/{len(ordered)}개였다. "
        f"support 정적 비용 예측의 최대 절대 오차는 {error:,} B였다.",
        f"- 임시 CSR 경로는 그룹 {temp_paths}개에서 사용됐다. "
        f"상계를 넘은 후보의 조건별 고유 튜플 수를 합하면 64 KiB에서 {rejected[64]:,}건, "
        f"512 KiB에서 {rejected[512]:,}건이다. 조건 간 동일 튜플은 중복될 수 있다. "
        "조기 중단으로 끝난 infeasible 설정은 전체 후보 튜플 수가 기록된 것으로 해석할 수 없다.",
        f"- 입력 fingerprint·로딩·준비·탐색·시뮬레이션·검증 시각은 프로파일에 있다. "
        f"전체 샘플링 peak RSS는 {peak/1024**3:.2f} GiB였다. 조건 시간 합계는 "
        f"{sum(r['seconds'] for r in cases.values()):.2f}초다.",
        "- 개발은 패치·예산당 11개, 평가는 5개 정책이다. 통합 표는 단계 내 순위와 공통 5개 정책의 순위를 각각 제공한다. "
        "개발 Row/Tile32는 캐시 0%와 임시 CSR 경로다. 평가 정책은 모두 캐시 25%다.",
        "- 그룹 accumulator spill/reload와 그룹별 B3 전환은 미구현이다. "
        "결과는 논리 DRAM 모델로, 관측된 비교 정책과 데이터 범위에 한정한다.", "",
        "## Phase 7 최종 재현성 검증 계획", "",
        "1. Phase 5 해시, Phase 6 실행 소스, 입력 지문, 설정 목록 및 결과 index를 대조한다.",
        "2. 독립 출력 경로의 새 로컬 디렉터리에서 대표 B3·그룹과 반례가 있으면 동일 조건을 재실행한다.",
        "3. ledger·capacity·CSR·overflow hashes의 동일성을 확인한다. "
        "호스트 시간·RSS 및 재사용 여부는 관측값으로 별도 보고한다.",
        "4. 개발 88개와 평가 50개 행의 판정·포맷·해시 근거를 다시 검산한다.", "",
        "## 실행 명령", "", "```powershell",
        "$env:OMP_NUM_THREADS = '1'", "$env:OPENBLAS_NUM_THREADS = '1'", "$env:MKL_NUM_THREADS = '1'",
        "& $python -B -m experiments.exp013.phase6 --data-root $dataRoot --output $raw",
        "& $python -B -m experiments.exp013.phase6_report --raw $raw --output $report", "```"))
    (out/"README.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    protocol=preflight()
    cases,profiles,manifest,selection,refs=held_out(args.raw,protocol)
    with Path("results/exp011/all/patch_metrics.csv").open(encoding="utf-8",newline="") as stream:
        metrics={r["patch"]:r for r in csv.DictReader(stream) if r["gene_mode"]=="full"}
    write_report(args.output,cases,protocol,profiles,manifest,selection,refs,metrics,
                 [args.raw/"regression.log",args.raw/"git-before.txt",args.raw/"prior-hashes.txt",
                  *(args.raw/p/"progress.log" for p in protocol["evaluation_patches"])])


if __name__=="__main__":
    main()
