# EXP-019 Phase 3 통합 A 기준 검증

G0-D0 Assignment C, B3 Ordered direct Cell-cached, Route B, whole-row LRU, 벡터 Host 준비를 유지하고, EXP-019의 독립 product/accumulate와 sticky overflow를 연결했다. 기존 B3는 cell last에서만 ordered CSR 행을 인계하고 해제한다. [구조 계약](architecture-contract.md) · [모듈 연결](module-mapping.csv)

## 실제 데이터

patch_3_2의 Phase 1-B 완전 4개 행과 전체 패치에서 각각 7/7 조건이 통과했다. F18/B0/M0, F18/C3/M1, F18/B0/M1은 보존된 각 34항목과 EXP-015 nominal 장치 서비스가 일치했다. 모든 조건에서 전체 정수 CSR과 overflow가 독립 기준에 일치했다. F18/F23 nnz는 각각 3,836,572와 3,837,729다. 정밀도별 빈 행은 1개, overflow와 종료 잔류는 0개다. [기능 검증](functional-validation.csv) · [과거 장부 비교](baseline-comparison.csv)

| 정밀도·입력·분할·값 폭 | H2D B | D2H B | 기본 논리 kernel B | SRAM peak+ingress B |
|---|---:|---:|---:|---:|
| F18 B0 M0 4B | 27,549,540 | 30,787,368 | 62,311,756 | 30,351 |
| F18 C3 M1 4B | 19,045,312 | 30,787,368 | 52,156,764 | 30,447 |
| F18 B0 M1 4B | 27,549,540 | 30,787,368 | 62,311,988 | 30,447 |
| F23 B0 M0 5B | 27,549,540 | 34,634,353 | 66,167,781 | 31,465 |
| F23 B0 M0 8B | 27,549,540 | 46,147,544 | 77,680,972 | 31,465 |
| F23 C3 M1 5B | 19,045,312 | 34,634,353 | 56,009,653 | 31,561 |
| F23 C3 M1 8B | 19,045,312 | 46,147,544 | 67,522,844 | 31,561 |

기존 M0/M1의 cache 분할을 유지했고 제어에 16 B를 추가해 accumulator에서 차감했다. 위 SRAM peak에는 기존 ingress 보수 상한 84 B가 들어 있다. Map probe를 포함한 바이트는 별도 열이다. 전체 패치에는 spill이 없었다. 작은 누적 partition을 적용한 단위 fixture에서 외부 fallback 후 overflow를 복원했으며 종료 잔류는 0이었다. [메모리 장부](memory-ledger.csv) · [spill fixture](regression-results.json)

## 재현과 한계

기존 135개에 신규 7개를 더한 142개 회귀가 모두 통과했다. F18/B0, F18/C3, F23/C3 5 B의 전체 대표 실행은 별도 프로세스에서 3/3 일치했다. 패킷, 순열, 캐시, 출력, 장부와 고정 Host 시간 이벤트 지문을 대조했다. 실제 로컬 Host 시간은 따로 기록했다.

EXP-015 공유 한 슬롯 엔진에 새 수요를 넣었으며 각 조건의 두 패치 복제 이벤트를 검증했다. F23의 장치율은 미측정이며 기존 F18률은 이벤트 연결 진단에만 사용했다. SRAM은 논리 예산이다. 정렬의 물리 포트, 실제 DRAM transaction, RTL timing과 FPGA 성능은 후속 검증 범위다. C4는 BLOCKED며 정밀도와 F23 폭은 후보로 유지한다.

[입력 wire](input-wire-comparison.csv) · [출력 저장 실측 바이트](output-storage-comparison.csv) · [시스템 이벤트](system-model-validation.csv) · [대표 재실행](reproducibility.json) · [재현 절차](reproduction.md) · [Phase 4 인수인계](handoff.md)
