# EXP-013 Phase 4 — 개발 패치 비교

- 통합 support 88개 가운데 88개 통과.
- Phase 4 support 66개 중 실제 모델 실행 48개, EXP-012 재사용 12개, 동일 B3 재사용 6개, 제외 0개.
- 신규 F18 value 검증 6개. 해시는 패치·산술별 독립 CSR과 대조했다.

| 패치 | KiB | B3 (B) | 최선 그룹 | 그룹 순절감 (B) | Adaptive | Oracle 차이 (B) |
| --- | ---: | ---: | --- | ---: | --- | ---: |
| patch_3_2 | 64 | 62,333,446 | fixed16 | -60,946 | cell_cached | 0 |
| patch_3_2 | 512 | 62,246,364 | fixed16 | -60,266 | cell_cached | 0 |
| patch_5_5 | 64 | 70,590,534 | fixed8 | -45,426 | cell_cached | 0 |
| patch_5_5 | 512 | 70,535,426 | fixed16 | -38,090 | cell_cached | 0 |
| patch_3_5 | 64 | 17,444,148 | fixed16 | -26,012 | cell_cached | 0 |
| patch_3_5 | 512 | 17,395,010 | fixed16 | -26,470 | cell_cached | 0 |
| patch_1_2 | 64 | 47,951,670 | fixed16 | -47,070 | cell_cached | 0 |
| patch_1_2 | 512 | 47,887,510 | fixed16 | -49,744 | cell_cached | 0 |

## 연구 질문

- RQ1. 순절감이 양수인 그룹 후보가 존재한 조합은 0/8개였다. 연속 순서 출력 32개 중 X를 절감한 조건은 15개였고, 이 중 기타 비용이 X 절감 이상인 조건은 15개였다. EXP-011의 payload replay 대비 절감 상한 및 linked-once + bin당 포인터 2개 가정은 B3 대비 관측 X 차이와 함께 traffic CSV에 기록했다.
- RQ2. Shared-count와 Shared-byte의 kernel DRAM이 달랐던 경우는 0/8개 조합이었다. 최대 차이는 0 B였고, 그룹 및 스케줄 해시가 일치한 경우는 8개였다.
- RQ3. 같은 순서의 edge별 shadow replay 대비 fan-out 추가 DRAM 절감이 0 B인 경우는 56/56개 그룹 조건이었다.
- RQ4. 임시 CSR 경로를 사용한 그룹 조건은 24개였다. 이 중 재정렬 비용이 X 절감보다 컸던 경우는 24개였다.
- RQ5. B3 fallback은 8/8개였다. 놓친 최적화 기회 0개, B3보다 불리한 선택 0개. Support 최대 절대 예측 오차는 12,415,728 B였고 임시 CSR 항목의 최대 오차는 12,415,728 B였다.
- RQ6. 용량 제외 수는 탐색 중 상계를 초과한 고유 그룹 튜플이다. 그룹 크기, 기여 p90/p50, 그룹 간 DRAM 재읽기 및 상계와 실행 peak의 차이는 grouping·capacity CSV에 있다.

  64 KiB Adaptive 제외 후보 수는 patch_3_2 13,414개, patch_5_5 31,567개, patch_3_5 98개, patch_1_2 12,261개였다.
  512 KiB Adaptive 제외 후보 수는 patch_3_2 0개, patch_5_5 0개, patch_3_5 0개, patch_1_2 0개였다.

## 실행과 해석

- Phase 4 Adaptive 탐색·예측은 support 조건당 12.97–25.91초, 해당 구간 최대 프로세스 RSS 460.5 MiB였다. 구간 시작 대비 최대 증가량은 12.5 MiB였다. RSS는 50 ms 샘플이다.
- Phase 4 support의 조건별 시간 합계는 1347.70초다. 입력 로딩과 공통 전처리 및 독립 CSR의 전체 프로파일은 host_profile.json을 참고한다.
- patch_5_5 support/value nnz는 4,482,319/4,480,622였다. 차이 1,697개는 양자화에 해당한다.
- patch_3_5 support/value nnz는 1,052,406/1,051,951였다. 차이 455개는 양자화에 해당한다.
- patch_1_2 support/value nnz는 2,953,600/2,952,716였다. 차이 884개는 양자화에 해당한다.
- Row·Tile32는 캐시 0% 및 B3 Temp CSR을 사용한다. 나머지는 캐시 25%와 공통 reserve를 사용한다.
- B3와 각 후보는 cold cache로 시작하며, 그룹 경계에서는 해당 후보의 cache/staging 상태가 이어진다. 그룹별 B3 전환과 그룹 accumulator spill/reload는 미구현이다.
- B3 비교용 statistics_match는 모델 통계와 독립 통계를 비교해 생성한다. matches_exp011_float64_nnz는 독립 CSR nnz와 EXP-011 nnz를 비교해 생성한다. Phase 3 원본 및 수정 파생 기록은 그대로 보존했다.
- 모델의 시간·RSS는 호스트 측정이다. DRAM 감소율은 논리 비용이며 FPGA 지연·에너지는 미측정이다.
- Phase 5 검토 근거로는 B3를 기본으로 유지하는 쪽이 우세하다. 그룹화를 다시 검토할 때는 canonical 출력 경로와 사전 탐색 비용을 함께 개선할 조건이 필요하다.

## 명령

```powershell
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp013.phase4 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp013.phase4_report --raw $raw --output $report
```

스레드 설정은 OMP_NUM_THREADS, OPENBLAS_NUM_THREADS, MKL_NUM_THREADS 각각 1이다.
재개할 때는 같은 출력 경로와 `--patch`를 사용해 중단된 패치의 완료 checkpoint를 재사용할 수 있다.
