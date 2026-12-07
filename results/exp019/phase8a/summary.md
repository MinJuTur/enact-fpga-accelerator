# EXP-019 Phase 8-A 요약: 유한 색인 A의 보류군 사후 직접 검증

범위: Phase 7-A에서 고정한 유한 색인 구조(4,096 slot 해시 테이블 + 존재 bitmap + entry 한도 3,072)를 보류군 6패치 x A 9조건 = 54조건에서 실행했다. 구조, 정책, 한도는 바꾸지 않았다.

이 검증은 **사후 검증**이다. 보류군 결과(Phase 6-B)를 이미 본 뒤 구조를 정했기 때문에 독립 검증이나 봉인 평가가 아니다. 이 문서의 결과는 "Phase 7-A 구조가 보류군 입력에서도 기능적으로 올바르고 64 KiB 안에 들어간다"는 직접 확인이며, 인터페이스 선정의 독립 증거가 아니다.

## 1. 봉인 보존

- 프로토콜(`5e7bef30…`), manifest(`68fea02c…`), Phase 5(`a1831a49…`), PE 참고(`9de1cd9b…`) 해시 일치. 소스 118개, artifact 6개 통과.
- Phase 7-A 전체 프로토콜 SHA-256 `e861ac0d6590cf6f4152fcddebc142ec5c74e2442ebeb958b75383d345d4f97f`가 Phase 7-A manifest와 일치(축약형이 아닌 전체 값으로 비교).
- Phase 7-A 소스 8개(`bounded_cell_index.py`, `bounded_cell_drain.py` 포함) 불변.
- Phase 6-B 체크포인트 170개, Phase 7 산출물 32개, Phase 7-A 산출물 37개 해시 불변.
- 이번 실행의 입력 지문 6패치가 봉인된 보류군 지문과 같다. 상세는 `seal-verification.json`.

## 2. 프로토콜과 소스 지문

- Phase 8-A 프로토콜 `experiments/exp019/phase8a_protocol.json`을 실행 전에 고정했다. SHA-256 `abc2a49c040bf1c1785eae43cbb6fd4480333054d32b0a6fbe446769f322e2ea`. 실행 manifest(`run-manifest.json`)의 값과 같다.
- 사전 등록한 판정 H1~H6 (`protocol.json`). 평가 결과는 `gate-evaluation.csv`.
- 실행 소스 11개 지문은 `run-manifest.json`의 `sources`에 있다.
- 실행 이력: 54조건을 foreground로 시작해 도구 시간 한도(30분)에 걸려 53/54에서 중단했다. 체크포인트는 원자적으로 쓰이고 manifest 일치를 확인한 뒤 남은 1조건(patch_5_1 F23/B0/M1/5B, 154 s)만 이어서 실행했다. 이미 끝난 조건은 다시 실행하지 않았다. `run_in_background` 시도는 로그 없이 실패했고 결과를 만들지 않았다.

## 3. Regression

`regression-results.json`: 37개 모듈, **173개 테스트 통과**. 기존 170에 신규 3이 더해진 값이다(신규 테스트 파일 `test_bounded_limit.py`, `test_phase8a.py`의 테스트 수). 제거하거나 약화한 테스트는 없다.

## 4. 54조건 완료와 정확성

- 54/54 PASS, 실패 파일 없음 (`functional-validation.csv`). 역할별: primary 24, storage_sensitivity 12, partition_control 18.
- 전체 CSR(indptr, indices, values, overflow)이 독립 oracle과 bit-exact.
- 기존 A(Phase 6-B)와 비교: packet, 출력, cache trace, CSR, DRAM, H2D, D2H가 54조건 모두 같다 (`baseline-vs-bounded-a.csv`). 참조 장부(d에서 peak 키를 뺀 값, 이벤트, cache 해시, overflow)도 같다.
- 누락, 중복, 잔여 entry 없음. 54조건 모두 overflow 0건(I11 sticky overflow 경로는 강제 fixture에서만 확인).
- spill된 cell 0. 한도 초과 없음.

## 5. 용량과 load factor

- peak 활성 entry 최대 **2,638**(= 해당 패치의 row_nnz_max). 한도 3,072 대비 여유 434. 한도는 관측 최대보다 16.5% 크다(한도의 14.1%가 여유).
- peak load factor 최대 0.644 (4,096 slot 기준).

## 6. Probe 길이 (`lookup-probe-statistics.csv`)

| 범위 | lookup 수 | 평균 | p50 | p90 | p99 | p99.9 | 최대 |
|---|---:|---:|---:|---:|---:|---:|---:|
| F18 전체 | 63,639,597 | 1.0993 | 1 | 1 | 3 | 5 | 31 |
| F23 전체 | 127,320,102 | 1.0994 | 1 | 1 | 3 | 5 | 31 |

- probe > 1 비율 7.7%, > 2 1.5%, > 4 0.16%, > 8 0.009%, > 16 0.0003%.
- 조건별 평균 1.012–1.111. 최대 31은 patch_5_1. Phase 7-A 개발군 최대(23)보다 길다. 하드웨어 설계에서 worst-case 탐사 길이를 평균으로 대신하면 안 된다.

## 7. Bitmap scan과 drain (`drain-costs.csv`)

- scan word 수 = 283 x 비어 있지 않은 cell 수. 모든 조건에서 일치 확인.
- cell당 0이 아닌 word 평균 169.6 (조건별 58–228). 빈 cell은 조건별 0–302.
- drain 탐사 평균 1.1057, p99 3, p99.9 5, 최대 31.

## 8. Packed와 aligned 저장 (`packed-aligned-capacity.csv`)

- 실행 모델은 bit-packed 표현(entry 62 bit(F18) / 67 bit(F23))과 8/9 B 접근 비용을 쓴다.
- byte-aligned(entry 8/9 B) 저장으로 바꾸면 table이 31,744→32,768 B(F18), 34,304→36,864 B(F23). 고정 색인 구조 35,064/39,160 B는 accumulator 영역(47,864–47,936 B) 안에 들어간다.
- aligned 가정의 고정 구조 포함 peak는 52,344–56,512 B로 65,536 B 이하. aligned 3,072 entry 한도의 live 크기 24,592/27,664 B는 table 안에 들어간다.
- aligned는 저장 민감도이며 실행된 표현이 아니다.

## 9. 64 KiB 총량과 영역별 (`memory-occupancy.csv`)

- 예약 65,536 B 고정. 고정 구조 포함 peak 51,176–53,952 B. 총량 여유 11,584–14,360 B.
- live peak 총량 34,621–49,362 B. 모든 영역(cache, staging, FIFO, I/O, PE)이 한도 이하. 54조건 모두 영역 적격.
- 그룹별 고정 구조 포함 peak 최대: F18/B0 51,320, F18/C3 51,392, F23/B0 53,880, F23/C3 53,952 B.

## 10. 실제 spill과 강제 spill

- 실제 보류군 입력에서는 spill/flush가 0건이다. 따라서 실데이터 spill 비용은 측정하지 못했다.
- 강제 fixture(`forced-fixtures.csv`, 운영 분할과 18,085 gene 열 사용, 5개 구성): 3,072개째에서 정확히 한도에 도달한 cell은 spill하지 않고, 한도를 넘는 cell 0이 spill했다. flush 1,536 entry(scan 283 word, 탐사 1,536, clear 1,536), 사전 검사 lookup 4,609(탐사 4,872), sticky overflow 유지(overflow key 2), 출력이 직접 계산한 값과 같고 재실행도 같다. 이 경로는 fixture 수준의 검증이며 실데이터 검증이 아니다.

## 11. 기존 A와 신규 A 비용

- DRAM, H2D, D2H, packet, 출력, cache trace는 기존 A와 같다. 신규로 늘어난 것은 SRAM 구조와 색인 연산뿐이다.
- 이전 live peak 대비 고정 구조 포함 peak 증가: 14,535–28,784 B (평균 18,567 B).
- 색인 SRAM 접근량: 조건별 19.5–450.5 MB (기존 A는 계상 안 함). 기여당 색인 연산은 Phase 7-A와 같은 구조(탐사 읽기, entry 쓰기, bitmap RMW, scan, clear).
- 모델 kernel 시간 nominal F18/B0 213.3 ms (기존 A 76.9 ms). prepared 총 시간 1.205 s vs 1.113 s (+92.0 ms, +8.3%). 병목은 기존과 같은 host_worker이다.

## 12. 신규 A와 B/C (Phase 6-B 보존값, 6패치 합계, `corrected-interface-comparison.csv`)

| 그룹 | 후보 | 고정 구조 포함 / live peak (B) | DRAM (B) | H2D | D2H | SRAM 접근 |
|---|---|---:|---:|---:|---:|---:|
| F18/B0/M0/4B | A | 51,320 | 319,948,346 | 125,098,920 | 144,734,848 | 1,091,106,320 |
| | B | 60,676 | 393,884,607 | 127,750,957 | 216,633,936 | 1,311,572,994 |
| | C | 65,148 | 1,477,211,559 | 127,750,957 | 144,734,848 | 1,627,925,914 |
| F23/C3/M1/8B | A | 53,952 | 345,730,284 | 85,457,340 | 217,008,824 | 1,173,983,086 |
| | B | 60,784 | 419,688,301 | 88,110,229 | 288,928,816 | 1,311,887,067 |
| | C | 65,070 | 2,662,244,973 | 88,110,229 | 217,008,824 | 1,628,308,699 |

나머지 두 그룹은 CSV 참조. A의 SRAM 접근에는 색인 접근이 포함되어 있다(B/C의 색인 접근은 Phase 6-B 값 그대로). C는 spill 15,425–16,844건(row spill cell 7,644–7,651).

**주의:** B/C의 live peak는 Phase 6-B에서 36 KB 직접 lookup을 쓴 구현이다. 소형 해시 색인으로 바꾸면 B/C peak 하한이 30.8–37.1 KB(Phase 7-A 계산)로 A보다 낮아질 수 있다. 이 대안은 이번에도 구현하지 않았다. SRAM에서 A가 B/C를 지배한다는 결과는 평가한 B/C 구현에 한정된다.

## 13. 봉인된 8개 시나리오 성능 (prepared, `system-model-results.csv`)

- A_new가 8/8 시나리오에서 1위. Host 측정은 신규 A의 packet/출력/CSR 해시가 기존 A와 54조건 모두 같아 재사용했다(새 Host 측정 없음).
- nominal 순위: A F23/B0/8B 1.193 s, A F18/B0/4B 1.205, A F23/C3/8B 1.244, A F18/C3/4B 1.270, C 2.58–2.89, B 3.92–4.22 s.
- 시나리오별 A F18/B0/4B: lookup_slow 1.534 s, joint_slow 1.559 s (기존 A 대비 +420.6/+421.7 ms, 약 +38%). 그 외 시나리오는 +92.0 ms. lookup 율을 4배 늦춰도 병목은 host_worker다.
- Host 구간 envelope(prepared): A 1.104–1.400 s(tier 1), C 2.380–3.271(tier 2), B 3.553–4.738(tier 3). tier 사이 겹침 없음. raw 경계는 12후보 모두 한 tier(겹침).
- 색인 연산 배율 민감도: 같은 그룹 C를 역전하는 배율 12.2–15.3x, B는 23.4–26.3x. kernel이 병목이 되는 배율은 8x (`break-even.csv`, `index-scale-sensitivity.csv`).
- 시간 단위는 모델 값이며 실제 FPGA 측정이 아니다. probe 시간은 1 ns/probe 대리 값이다.

## 14. Phase 7-A 추정과 실행 비교 (`posthoc-estimate-vs-execution.csv`)

- 정확히 계산 가능한 값(기여 수, insert, drain cell, scan word)은 추정=실행.
- 가정한 평균과 실제 평균: apply 탐사/기여 1.0777 vs 1.0993, drain 탐사/entry 1.0820 vs 1.1057, 0이 아닌 word/cell 162.7 vs 178.5. 실제 초과분은 가정한 값의 약 1.28배 수준으로 stress 1x(추가 없음)와 2x 사이.
- 추정 prepared 시간 F18/B0 1.20364 s vs 실행 1.20539 s: 차이 -1.75 ms(0.15%). 기존 A 대비 증가 추정 +90.3 ms, 실행 +92.0 ms.

## 15. Pareto와 강건성 (`corrected-pareto-comparison.csv`)

두 정의를 섞지 않고 각각 평가했다.
1. 고정 구조 포함 peak(A) vs B/C의 Phase 6-B peak SRAM: A는 지배되지 않고, 같은 그룹 B/C를 모두 지배.
2. 예약 바이트 사용량(A reserved in use 51.6–54.3 KB vs B/C 65,536 - 미사용분 65.5 KB 안팎): 같은 결론.
- 위 결론은 B/C 직접 lookup 구현 한정이라는 점이 §12에 적은 대로 남는다. 시간 우위는 B/C의 Host 비용(key-last sideband, B의 복원)에 의존한다.

## 16. A 권고 유지 여부와 최종 구성

현재 범위(평가한 B/C 구현, 모델 시간)에서 **A 권고를 유지**한다. 사전 고정한 H1~H6 모두 PASS. 상세는 `final-design-recommendation.md`.

| 구성 | 고정 구조 포함 peak (B) | 용도 |
|---|---:|---|
| A / F18 / B0(M0) / 4 B (기본) | 51,320 | 기본 |
| A / F18 / C3(M1) / 4 B | 51,392 | H2D·DRAM 용량 제약 |
| A / F23 / B0(M0) / 8 B | 53,880 | 수치 정확도 필요 |
| A / F23 / C3(M1) / 5 B | 53,952 | 정확도와 이동량 모두 제약 |

## 17. 이전 PARTIAL 항목 처리

| 항목 | 이전 | 이번 | 사유 |
|---|---|---|---|
| Phase 7 #6 인터페이스 선정 근거 | PARTIAL | **PARTIAL 유지** | A 쪽 비용과 보류군 기능 확인은 해소(사후). B/C 소형 색인 대안이 미구현이고 선정 근거가 모델 시간과 사후 분석에 의존 |
| Phase 7-A #11 spill 실데이터 | PARTIAL | **PARTIAL 유지** | 보류군 54조건에서도 spill 0. fixture만 검증 |
| Phase 7-A #13 B/C 공정성 | PARTIAL | **PARTIAL 유지** | B/C compact index 미구현 |
| Phase 7-A 보류군 기능 정확성 (selection-limitations "미확정") | 미확정 | 사후 확인됨 | 54/54 PASS. 독립 검증은 아님 |

## 18. 20개 기준

`acceptance.csv`: PASS 18, PARTIAL 2, BLOCKED 0, FAIL 0. PARTIAL은 #13(용량 경계와 fallback: 실데이터 spill 미발생, fixture만 검증)과 #17(Pareto와 강건성: B/C compact index 미구현으로 SRAM 지배가 평가한 B/C 구현 한정). 각 항목의 근거는 CSV 참조.

## 19. 한계

- Python 기능 모델이다. 참조 커널이 cache/packet/spill/output 장부를 계산하고, 유한 색인이 누적기를 대체해 모든 cell에서 비교한다.
- 입력 cache tag/LRU 연산은 A/B/C 모두 비용에 없다.
- 보류군 결과는 사후 분석이며 독립이 아니다.
- C4는 BLOCKED 유지. clock, II, 자원, 포트, banking, 전력, RAW/forwarding, backpressure 주장 없음. FPGA 성능과 에너지는 측정하지 않았다.
- 측정된 최대 probe 31은 이 6패치 기준이다. 더 큰 입력의 최악 길이는 보장하지 않는다.
- 한도 3,072는 관측 최대 2,638 대비 여유가 있으나, 이 여유가 다른 데이터에서도 유지된다는 보증은 없다. 초과 시 기존 spill 경로로 fallback하며 그 경로는 fixture로만 검증했다.

## 20. Phase 8-B 준비

착수 가능하다. 단 팀 결정 사항(`handoff.md`)이 필요하다. 이 단계에서 Phase 8-B/9는 시작하지 않았다.
