# EXP-013 Phase 6 — held-out 평가

Support 42/50 통과, 용량 제외 8개. F18 value 10/10 통과. 확인 재실행 0개. 실행 가능 정책 기준 B3 단독 최저 10/10, 공동 최저 0/10. 단독 최저 집계에는 B3만 실행 가능한 조합 2개가 포함된다. 확인된 양의 support 순이득 0개.

사전 판정 규칙에 따라 완전 비교 8개 중 8개가 B3 기본 선택을 지지한다. 용량 제외가 있는 조합에는 실행 가능한 정책만 표시했다.

| 패치 | KiB | 실행 가능 / 전체 | B3 (B) | 최선 그룹 | 그룹 순절감 (B) | 최저 정책 |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| patch_1_3 | 64 | 5/5 | 80,884,646 | fixed16 | -49,200 | cell_cached |
| patch_1_3 | 512 | 5/5 | 80,790,368 | fixed16 | -43,938 | cell_cached |
| patch_2_4 | 64 | 5/5 | 16,311,608 | fixed16 | -27,834 | cell_cached |
| patch_2_4 | 512 | 5/5 | 16,250,436 | fixed16 | -27,134 | cell_cached |
| patch_4_5 | 64 | 5/5 | 20,768,706 | fixed16 | -23,850 | cell_cached |
| patch_4_5 | 512 | 5/5 | 20,715,442 | fixed16 | -24,924 | cell_cached |
| patch_5_0 | 64 | 1/5 | 64,391,106 | — | — | cell_cached |
| patch_5_0 | 512 | 5/5 | 64,311,822 | fixed16 | -32,004 | cell_cached |
| patch_6_0 | 64 | 1/5 | 545,690 | — | — | cell_cached |
| patch_6_0 | 512 | 5/5 | 530,254 | fixed8 | -1,204 | cell_cached |

## 정확성·작업량

- patch_6_0 · linked 공유율 10.55%, 세포 60개, 기여 42,062개, 사후 대표 fixed8 / 512 KiB, support/value nnz 33,702/33,702.
- patch_4_5 · linked 공유율 12.56%, 세포 4,842개, 기여 1,473,596개, 사후 대표 fixed16 / 64 KiB, support/value nnz 1,272,052/1,271,554.
- patch_5_0 · linked 공유율 15.35%, 세포 6,778개, 기여 4,863,748개, 사후 대표 fixed16 / 512 KiB, support/value nnz 4,086,306/4,085,133.
- patch_1_3 · linked 공유율 12.08%, 세포 9,167개, 기여 5,922,496개, 사후 대표 fixed16 / 512 KiB, support/value nnz 5,099,004/5,097,093.
- patch_2_4 · linked 공유율 5.81%, 세포 5,332개, 기여 1,079,132개, 사후 대표 fixed16 / 512 KiB, support/value nnz 955,662/955,569.

대표 조건은 support 실행 후 최선 그룹의 B3 대비 바이트 차이로 골랐다. 양자화에 따른 nnz 차이는 트래픽 순위와 별도다. 패치는 동일 조직에서 나왔다.

공유율 최저 패치 patch_2_4의 최선 그룹 순절감은 64 KiB에서 -27,834 B, 512 KiB에서 -27,134 B였다.
공유율 최고 패치 patch_5_0의 최선 그룹 순절감은 64 KiB에서 그룹 제외, 512 KiB에서 -32,004 B였다.
대표 및 승리 후보의 순절감은 각각 동일 산술의 B3 바이트에서 후보 바이트를 뺀 값이다.

| 패치 | KiB | 정책 | Support 순절감 (B) | Value 순절감 (B) |
| --- | ---: | --- | ---: | ---: |
| patch_6_0 | 512 | fixed8 | -1,204 | -1,204 |
| patch_4_5 | 64 | fixed16 | -23,850 | -23,850 |
| patch_5_0 | 512 | fixed16 | -32,004 | -32,004 |
| patch_1_3 | 512 | fixed16 | -43,938 | -43,612 |
| patch_2_4 | 512 | fixed16 | -27,134 | -27,134 |

## 실행과 비교 경계

- support 모델 성공 실행 42개, capacity 제외 8개. F18 성공 실행 10개, 확인 재실행 0개, checkpoint 재사용 0건, 실패 시도 0건. 기존 개발 support 88개는 원본 JSON에서 통합했다.
- 동일 스케줄 shadow replay 대비 fan-out 추가 절감이 0 B인 그룹은 32/32개였다. support 정적 비용 예측의 최대 절대 오차는 13,175,872 B였다.
- 임시 CSR 경로는 그룹 16개에서 사용됐다. 상계를 넘은 후보의 조건별 고유 튜플 수를 합하면 64 KiB에서 1,534건, 512 KiB에서 0건이다. 조건 간 동일 튜플은 중복될 수 있다. 조기 중단으로 끝난 infeasible 설정은 전체 후보 튜플 수가 기록된 것으로 해석할 수 없다.
- 입력 fingerprint·로딩·준비·탐색·시뮬레이션·검증 시각은 프로파일에 있다. 전체 샘플링 peak RSS는 1.64 GiB였다. 조건 시간 합계는 911.29초다.
- 개발은 패치·예산당 11개, 평가는 5개 정책이다. 통합 표는 단계 내 순위와 공통 5개 정책의 순위를 각각 제공한다. 개발 Row/Tile32는 캐시 0%와 임시 CSR 경로다. 평가 정책은 모두 캐시 25%다.
- 그룹 accumulator spill/reload와 그룹별 B3 전환은 미구현이다. 결과는 논리 DRAM 모델로, 관측된 비교 정책과 데이터 범위에 한정한다.

## Phase 7 최종 재현성 검증 계획

1. Phase 5 해시, Phase 6 실행 소스, 입력 지문, 설정 목록 및 결과 index를 대조한다.
2. 독립 출력 경로의 새 로컬 디렉터리에서 대표 B3·그룹과 반례가 있으면 동일 조건을 재실행한다.
3. ledger·capacity·CSR·overflow hashes의 동일성을 확인한다. 호스트 시간·RSS 및 재사용 여부는 관측값으로 별도 보고한다.
4. 개발 88개와 평가 50개 행의 판정·포맷·해시 근거를 다시 검산한다.

## 실행 명령

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
& $python -B -m experiments.exp013.phase6 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp013.phase6_report --raw $raw --output $report
```
