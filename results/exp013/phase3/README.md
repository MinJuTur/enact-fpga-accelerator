# EXP-013 Phase 3 — patch_3_2

Support 22개 조건 중 22개 통과. F18 value 6개 조건 중 6개 통과.

| 정책 | 64 KiB kernel DRAM (B) | 512 KiB kernel DRAM (B) |
| --- | ---: | ---: |
| row | 231,587,444 | 121,329,380 |
| tile32 | 124,743,172 | 121,329,380 |
| cell_cached | 62,333,446 | 62,246,364 |
| fixed2 | 62,475,254 | 62,388,134 |
| fixed4 | 62,427,918 | 62,340,768 |
| fixed8 | 62,403,888 | 62,318,424 |
| fixed16 | 62,394,392 | 62,306,630 |
| spatial | 124,329,026 | 124,290,508 |
| shared_count | 124,491,990 | 124,454,674 |
| shared_bytes | 124,491,990 | 124,454,674 |
| adaptive | 62,333,446 | 62,246,364 |

## 사전 선택과 사후 oracle

- 64 KiB는 `cell_cached`을 선택했다. 예상·관측 순절감은 각각 0 B와 0 B, oracle 차이는 0 B다.
  그룹 후보 중 최소 트래픽은 `fixed16`의 62,394,392 B였다. B3 대비 X 절감 702 B와 그 외 비용 순증가 61,648 B를 기록했다.
  예측 가능 조건의 최대 절대 오차는 9,036,720 B다.
  `spatial`의 Temp CSR 상계는 관측 비용보다 9,036,720 B 컸다.
- 512 KiB는 `cell_cached`을 선택했다. 예상·관측 순절감은 각각 0 B와 0 B, oracle 차이는 0 B다.
  그룹 후보 중 최소 트래픽은 `fixed16`의 62,306,630 B였다. B3 대비 X 절감 -1,066 B와 그 외 비용 순증가 59,200 B를 기록했다.
  예측 가능 조건의 최대 절대 오차는 9,036,720 B다.
  `spatial`의 Temp CSR 상계는 관측 비용보다 9,036,720 B 컸다.

## 정확성 및 실행 자원

- 24개 모델 실행과 4개 동일 데이터 경로 재사용을 기록했다.
- 완료 시도의 최대 샘플 RSS는 1.57 GiB였다. Adaptive 탐색·예측에 총 81.64초를 사용했다.
- 64 KiB B3 support nnz는 3,837,945, F18 value nnz는 3,836,572이다. 양자화에 따른 차이는 1,373개다.
- 512 KiB B3 support nnz는 3,837,945, F18 value nnz는 3,836,572이다. 양자화에 따른 차이는 1,373개다.
- 같은 그룹 스케줄 안에서 edge별 dispatch를 bin별로 합쳐 추가로 줄어든 DRAM 바이트는 모든 그룹 support 조건에서 0 B였다. 같은 bin을 연달아 방문하는 shadow replay에서도 기존 staging/cache가 중복 DRAM 접근을 흡수했다.

## 비교 범위

- Row·Tile32는 EXP-012 B3 Temp CSR 및 캐시 0%다. 나머지는 EXP-012 기준 캐시 25%와 reserve를 사용한다.
- Kernel 합계는 X, schedule/control, address/index, partial read/write, 최종 CSR, 재정렬의 합이다. CSV의 event 열은 같은 항목의 세부 내역이며 PCIe와 DMA는 별도 경계다.
- B3 기준과 각 후보는 cold cache로 시작한다. 동일 후보의 그룹 사이에서는 cache LRU와 staging 상태가 이어진다. 그룹 내 DRAM 절감 항목은 같은 그룹 스케줄의 fan-out을 edge별 접근으로 풀어 쓴 shadow replay와의 차이다. 실제 B3 대비 X 차이는 별도 열에 있다.
- Adaptive는 패치 전체 스케줄 하나를 고른다. 개별 singleton은 그룹 실행기의 일반 경로에서 처리하며 그룹별 B3 전환 및 부분 spill은 구현 범위 밖이다.
- 비용 예측은 입력 incidence, row 길이와 active weight만 사용해 각 스케줄의 캐시를 재생한다. 최종 CSR 공통 비용은 양쪽 상계에서 상쇄되며, Temp CSR은 중복 gene을 제거하기 전의 row nnz 상계로 가격을 매긴다.
- 메모리 제외 수는 그룹 탐색 과정에서 시도한 고유 튜플 중 accumulator 상계 초과 건수다. 후보 전체 모집단이나 제외 그룹의 실제 필요 메모리는 이 값으로 추정할 수 없다.
- 수치는 논리 DRAM 트래픽이다. 시간 및 RSS는 호스트 시뮬레이터 기록이며 FPGA latency·에너지 평가는 별도다.

원본 설정별 JSON과 진행 로그는 evidence.json에 기록된 로컬 실행 디렉터리에 있다.

## 재현 명령

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp013.phase3 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp013.phase3_report --raw $raw --output $report
```

첫 실제 실행의 64 KiB 기준은 기존 기록의 검증 필드 2개가 빠져 게이트에서 멈췄다. 기록된 산술 통계와 EXP-011 nnz를 대조해 필드를 채운 후 `--resume-baseline-schema-repair`로 재개했다. 원본 checkpoint는 보존했고, 입력을 재로딩한 뒤 기준 모델 결과를 재사용했다.
