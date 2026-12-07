# F23 저장폭 선정 (5B 대 8B)

두 표현은 같은 F23/I11 정수 상태(35 bit = A 34 b + overflow 1 b)를 저장한다. 5 B는 little-endian packed, 8 B는 값 배열을 8 B에 맞추고 홀수 nnz에서 4 B padding을 둔다(`integrated_output.py`). Phase 6-A가 8 B를 주 비교로 봉인한 것은 평가 기본값이며 최종 저장폭 선정이 아니다. 표는 `storage-sensitivity-comparison.csv`(6쌍, 6패치 합)에 있다.

## 보류군 결과

| 항목 | A (B0/C3) | B (B0/C3) | C (B0/C3) |
|---|---:|---:|---:|
| D2H 절감 (5B가 8B 대비) | 24.96% | 18.75% | 24.96% |
| 확장 논리 DRAM 절감 | 13.81% / 15.67% | 11.62% / 12.91% | 34.04% / 34.63% |
| H2D | 같음 | 같음 | 같음 |
| 최대 SRAM | 같음 | 3 B 차 | 같음 |
| Host post, 5B − 8B (s) | +0.058 | +0.017 | +0.058 |
| prepared makespan, 5B − 8B (ms) | +52.7 | +13.7 | +9.4 / +9.4 |
| Host 범위 겹침 | 겹침 | 겹침 | 겹침 |

- A의 D2H는 217,008,824 B(8B)에서 162,834,723 B(5B)로 54,174,101 B 줄어든다(기준 F18 4B는 144,734,848 B).
- C는 행 fallback 때문에 폭 효과가 크다. 행 상태 초기화와 drain 바이트가 줄어 DRAM이 34% 준다(`row_spill_cells`는 두 폭에서 7,651로 같음).
- 5B의 packed 비용 가정(출력당 0, 1, 4 ns): A/B0 5B prepared가 1.154 s, 1.166 s, 1.203 s이고 8B는 1.101 s다. 4 ns에서는 격차가 약 102 ms다.

## 대역폭과 손익분기 (`break-even-results.csv`, 5B − 8B의 부호가 바뀌는 구간)

| 인터페이스 | PCIe 축 (GB/s) | DRAM 축 (GB/s) |
|---|---|---|
| A | 없음 (모든 표본 8B가 짧음) | 1–2 |
| B | 1–2 | 2–4 |
| C | 2–4 | 8–16 |

따라서 모델에서 5B가 시간상 이득인 영역은 DRAM 대역폭이 1–2 GB/s 이하(A)이거나 C에서 PCIe 2 GB/s 이하와 DRAM 8 GB/s 이하다. nominal(PCIe 8, DRAM 16)에서는 8B가 짧다.

## Pareto 관계

A 안에서 5B 후보(A-F23-B0-5B, A-F23-C3-5B)는 같은 형식의 8B 후보를 D2H, DRAM에서 엄격히 지배한다(SRAM, H2D 동일). 8B가 앞서는 지표는 Host 복원 시간(중앙값 합 0.265 s 대 0.323 s)과 모델 prepared 시간(−52.7 ms)이다. 시간 차는 Host 범위 안이라 구분되지 않는다(`pareto-all-candidates.csv`).

## 물리 접근 측면의 한계

- Phase 6-A 비용 검산: patch_5_5의 C/F23/C3 5B 행 복사와 쓰기는 논리 11.0 MB가 64 B granule isolated 가정에서 149.96 MB, 8B는 17.7 MB가 141.35 MB다(`phase6a/cost-audit-limitations.md`). 즉 5B는 논리 바이트는 줄이지만 sparse point write에서 경계 교차(134,575회)로 8B보다 granule을 더 쓸 수 있다.
- A는 외부 상태 쓰기가 cell 출력의 순차 스트림이고 spill이 0건이라 이 비정렬 쓰기 문제가 보류군에서 나타나지 않는다. 5B는 대신 packer/unpacker 하드웨어가 필요하며 처리율은 미확인이다.
- 8B가 장치에서 더 빠르다고 단정하지 않는다. nominal 모델 결과일 뿐이다.

## 권고 (조건부)

- 기본: **8B** (정렬된 u64 상태, 주 비교와 같음, Host 복원이 가장 짧고 packer가 필요 없음).
- 대체: **5B**. D2H 25%와 확장 DRAM 14–16%(A)를 줄여야 하거나 장치 DRAM 대역폭이 1–2 GB/s 이하일 때. 5B packer 처리율과 물리 접근 비용이 확인돼야 한다. C와 같이 fallback이 많은 인터페이스에서는 5B의 DRAM 이점이 더 크다(34%).
