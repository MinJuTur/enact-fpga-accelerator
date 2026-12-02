# EXP-013 Phase 7 — 최종 감사와 대표 재현

## 최종 결과

원본 개발·평가 JSON 160개를 다시 집계해 기존 트래픽·예측·용량·검증 표와 대조했다. Support 예정 138개 중 모델 실행 110개, 기존 결과 재사용 20개, 용량 상계 제외 8개였다. 재사용은 EXP-012 Row/Tile32 12개와 동일 B3 경로 8개다. 실행 가능 support **130/130**과 F18 value **22/22**가 독립 CSR 검증을 통과했다. 누락·중복·검증 실패는 0개다. [전체 조건 manifest](final/condition-manifest.csv)

개발 완전 비교 **8/8**에서 B3와 Adaptive가 공동 최저였다. Adaptive는 전부 동일 B3를 선택했고 oracle gap은 0 B였다. Held-out 완전 비교 **8/8**에서 B3가 단독 최저였고, 두 64 KiB 조합에서는 B3만 실행 가능했다. 개발 56개와 평가 32개의 실행 가능 그룹 조건에서 순절감과 동일 순서 대조군 대비 fan-out의 추가 DRAM 절감이 모두 관측되지 않았다. 일부 그룹의 X 읽기는 줄었으나 제어·주소·출력 비용을 상쇄할 만큼 크지 않았다. 예측 최대 절대 오차는 개발 12,415,728 B, held-out 13,175,872 B였다. Phase 4 Adaptive 탐색·예측은 조건당 12.97–25.91초였다. [순위·제외 요약](final/context-summary.csv) · [예측 재집계](final/prediction-audit.csv)

최종 실행 경로는 **B3 Ordered direct Cell-cached**로 고정한다. 다중 세포 그룹화와 Adaptive 탐색은 비교 구현으로 보존한다. 결론의 범위는 동일 조직 내 패치, 고정 후보, 탐색 범위와 논리 DRAM 모델이다. FPGA 지연·에너지는 미측정이며 그룹 accumulator spill/reload와 그룹별 B3 전환은 미구현이다. [설계 결정](../../experiments/exp013/design-decision.md)

## 64 KiB 용량 제외 8개

두 패치의 Fixed-8, Fixed-16, Shared-bin-count, Shared-byte-aware를 기존 planner에서 각각 관찰했다. 65,536 B는 cache 15,984 B, accumulator 47,952 B, reserve 1,600 B로 나뉜다. Reserve는 staging 1,024 B, FIFO 256 B, I/O 128 B, control 128 B, PE scratch 64 B다. [용량 진단 기록](final/final-audit.json)

| 패치 | 네 정책의 최초 위반 셀 ordinal | 행 nnz 상계 / 독립 CSR nnz | 검사한 행 상계 | 초과량 | B3 관측 총 peak / 누적 peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| `patch_6_0` | 6 | 6,493 / 3,541 | 50,337 B | 2,385 B | 43,591 / 27,459 B |
| `patch_5_0` | 65 | 12,303 / 5,286 | 95,365 B | 47,413 B | 57,298 / 40,983 B |

행 상계는 활성 edge의 X row nnz를 합해 feature 수로 제한한 뒤 `16 + ceil(nnz × 62 / 8)` B로 계산한다. 여러 bin에서 공유하는 feature는 이 상계에서 중복 집계될 수 있다. 두 패치에서 **단일 셀 행 상계만** 47,952 B를 초과해 planner가 반환됐다. 다중 셀 누적이나 출력 경로까지 진행한 경우는 0개다. 가상의 단일 셀 그룹에 상태 24 B와 fan-out descriptor 12 B까지 더하면 bound는 각각 50,373 B와 95,401 B다. 이 36 B는 종료한 검사의 초과량에 포함되지 않는다. 출력 대기로 유지되는 행은 그룹 상계의 행 합에 들어간다.

B3의 spill과 reload는 두 패치 모두 0건이었다. 독립 CSR의 실제 행 support는 보수적 상계보다 작았다. 제외된 그룹의 peak는 미관측 상태다. `patch_6_0`은 세포가 60개여도 개별 셀의 상계가 파티션을 초과했다.

## 대표 재현

| 기존 기록과 동일한 대표 조건 | 재현 kernel DRAM | 판정 |
| --- | ---: | --- |
| A · 개발 기준 `patch_3_2` 64 KiB B3 support | 62,333,446 B | EXP-012 및 EXP-013과 일치 |
| B · 고공유율 개발 `patch_5_5` 512 KiB B3 / Fixed-16 support | 70,535,426 / 70,573,516 B | 양쪽 일치 |
| C · 저공유율 held-out 완전 비교 `patch_2_4` 64 KiB B3 / Fixed-16 support | 16,311,608 / 16,339,442 B | 양쪽 일치 |
| D · 용량 제외 `patch_6_0` 64 KiB B3 / Fixed-8 support | 545,690 B / 제외 | B3와 제외 사유 일치 |
| E · 기존 Phase 6 대표 `patch_2_4` 512 KiB B3 / Fixed-16 F18 value | 16,249,038 / 16,276,172 B | 정수값 및 overflow 해시까지 일치 |

대표 판정 9개 중 모델 결과 8개와 제외 1개에서 결정적 결과의 차이가 없었다. 비교 대상은 ledger, capacity, 입력 및 스케줄 해시와 해당 CSR 검증 값이다. 시간과 RSS는 별도로 기록했다. 재개 시도의 최대 샘플 RSS는 약 1.72 GiB다. [대표 JSON 경로와 해시](final/final-audit.json)

Phase 3 검증 필드 복원은 원본 모델 결과를 보존한 채 산술 통계와 EXP-011 nnz로 재검증했다. Phase 4의 첫 시도는 `Prepared` import 누락으로 중단됐고, 재개 결과와 실패 기록을 추적했다. Phase 7의 첫 비교는 그룹 크기 map의 JSON 문자열 키와 메모리 정수 키가 섞여 중단됐다. 진단 자료의 직렬화를 통일한 뒤 새 경로에서 재개했고, 이미 통과한 B3 두 건은 원본과 재대조한 뒤 이어받았다. 결과 집계기에도 예측 행의 상태 필드를 명시해 기존 표와 비교했다. 모델·정책·산술은 동일했다.

## 실행 명령과 범위

Windows Python 3.11.9를 사용했다. 패키지 버전은 재현 실행 manifest의 provenance에 있다. 회귀 테스트 **52/52**가 통과했다. 고정 Phase 5 문서 세 개의 SHA-256은 일치했다. 기존 9개 패치의 기록된 입력 지문은 EXP-011 manifest와 대조했고, 대표 재현 또는 원인 분석에 사용한 5개 패치의 로컬 원본은 다시 해싱했다. [소스 및 최종 산출물 해시](final/SHA256SUMS.txt)

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp013.phase7 --data-root $dataRoot --output $replay
& $python -B -m experiments.exp013.phase7_report --replay $replay --output $final
& $python -B -m experiments.exp013.phase7_figures --final $final
```

실제 재개에는 최초 경로를 `--prior`로 전달했다. 독립 재실행에서는 `$replay`를 기존 회귀·첫 시도 로그가 있는 `results/tmp/exp013-phase7/` 아래의 새 하위 경로로 지정한다. 감사·그림의 `$final`도 새 경로를 사용한다. 원본과 재현 JSON은 `results/tmp` 아래 로컬 경로에 보관했다.
