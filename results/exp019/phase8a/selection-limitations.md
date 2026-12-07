# 선정 결론의 범위와 한계 (Phase 8-A 갱신)

## 1. 기존 결과에서 유효한 결론 (Phase 6-B까지, 변경 없음)

- 보류 162조건의 전체 CSR bit-exact와 64 KiB 논리 예산 적격.
- 기존 장부의 A/B/C DRAM, H2D, D2H. 신규 A도 54조건에서 이 값이 같다.
- 봉인된 8개 시나리오의 인터페이스 층 순서(A < C < B)와 Host 병목.
- 전체 42패치 정밀도 근거(F18/F23 C1~C3 42/42). 독립 C4는 BLOCKED.

## 2. 이번에 확인한 결론 (보류군 54조건, **사후 검증**)

- Phase 7-A 구조(해시 4,096 slot + bitmap + 한도 3,072)가 보류군 6패치 x 9조건에서 전체 CSR을 oracle과 bit-exact로 재현하고 기존 A 출력과 같다.
- 고정 구조 포함 peak 51,176–53,952 B, aligned 저장 가정 52,344–56,512 B. 모두 65,536 B 이하.
- 최대 활성 entry 2,638, load factor 0.644, 실데이터 spill 0.
- 평균 탐사 1.0993, p99 3, p99.9 5, 최대 31.
- 8개 시나리오 모두 prepared 1위가 A. 같은 그룹 B/C를 두 Pareto 정의 모두에서 지배.
- Phase 7-A 추정(prepared +90.3 ms)과 실행(+92.0 ms)의 차이 -1.75 ms.
- 이 결과는 보류군 결과(Phase 6-B)를 본 뒤 구조를 정한 사후 검증이다. 독립 검증이나 봉인 평가가 아니다.

## 3. 여전히 미확정인 결론

| 항목 | 이유 |
|---|---|
| A의 SRAM 우위가 인터페이스 고유한가 | B/C를 소형 해시 색인(8 KB)으로 바꾸면 B/C peak 하한 30.8–37.1 KB로 A(51.3–54.0 KB)보다 낮다(Phase 7-A 계산). 구현하지 않았다. SRAM 지배는 평가한 B/C 구현 한정 |
| C의 DRAM | 색인에 쓰던 SRAM이 줄면 C 행 버퍼를 키워 fallback이 줄 수 있다. 계산하지 않았다 |
| 시간 우위의 원인 | B/C의 Host 비용(key-last sideband, B의 복원)이 모델 시간을 지배. 이 비용을 줄이는 구현은 평가하지 않았다. A의 이점은 Host 단계 비용 구조에 의존한다 |
| spill/flush 경로 | 실데이터 54조건 모두 0건. 강제 fixture 5구성으로만 검증. 실데이터 spill 비용은 측정 값이 없다 |
| 한도 3,072의 일반성 | 관측 최대 2,638. 이 6패치 기준이며 다른 입력의 보증이 아니다 |
| 최악 탐사 길이와 포트 | 관측 최대 31(patch_5_1). 사이클당 탐사 수, banking, 충돌 stall은 정하지 않았다. 1 ns/probe는 대리 값 |
| 입력 cache tag/LRU 연산 | A, B, C 공통으로 장부에 없다 |
| 시간 모델 | Host 구간 envelope에서 A(tier 1)와 C(tier 2), B(tier 3)가 겹치지 않으나 raw 경계는 12후보 모두 한 tier. 실제 장치에 적용할 수 없다 |
| 구성 간(F18 vs F23, B0 vs C3) 순위 | 차이 약 77 ms로 envelope 안. 순위로 확정하지 않는다 |
| C4 | 역사적 채점 규약 BLOCKED |
| 실제 FPGA | clock, II, DSP/LUT/BRAM, RAW/forwarding, stall, backpressure, 포트·banking, 전력, packer, decoder |
| 모델 범위 | Python 기능 모델. 참조 커널이 cache/packet/spill/output 장부를 계산하고 유한 색인이 누적기를 대체해 모든 cell에서 비교 |

## 4. 판단

사전 고정한 H1~H6 모두 PASS이므로 A는 유지한다. 유지의 근거 중 SRAM 지배는 평가한 B/C 구현에, 시간 우위는 Host 비용 구조에 의존한다. 따라서 Phase 7 #6 PARTIAL은 PASS로 바꾸지 않는다. 이번에 해소된 범위는 A 쪽 색인·정렬 비용과 보류군 기능 확인(사후)이고, 남은 범위는 B/C 색인 대안과 독립 검증이다.
