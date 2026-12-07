# 최종 통합 아키텍처 설계 명세 (인터페이스 A 기반)

표기: **[검증]** = Python 기능 모델에서 162개 조건 bit-exact로 실행된 동작. **[계약]** = 문서로 정의됐으나 이번 모델이 값을 실행하지 않은 항목. **[미정]** = 설계되지 않았고 RTL/HLS에서 정해야 하는 항목. 그림: `final-system-architecture.svg`, `final-pe-memory-flow.svg`. 근거 코드는 `experiments/exp019/`와 `experiments/exp012~015/`에 있다.

## 1. 구성 매개변수

| 매개변수 | 값 | 비고 |
|---|---|---|
| 인터페이스 | A (cell-level) | 확정 |
| 정밀도 F / 정수부 I | 18 / 11 (기본), 23 / 11 | 조건부 |
| 외부 상태 폭 W | F18: 4 B. F23: 8 B (기본) 또는 5 B | 조건부 |
| 입력 형식 / SRAM 분할 | B0 / M0 (기본), C3 / M1 | 조건부 |
| 총 논리 SRAM | 65,536 B | 고정 |
| 누적 포화 상한 | 2^(11+F) − 1 (실수로 환산 시 ÷ 2^F, 약 2,048 미만) | [검증] |

## 2. 데이터 흐름 (원본에서 출력까지)

1. **원본 ENACT 입력** [검증]: H5 count(u16 호환, 관측 최대 439), geometry CSV, 18,085 feature ordinal.
2. **Host 공간 전처리** [검증]: G0-D0, Assignment C. bin-cell 교차 edge와 가중치 w. 단일 연결 w=1, 공유 bin은 교차 면적 기반. 면적 0 접촉 제거나 다중 연결 제거는 하지 않는다.
3. **벡터화 Host 준비** [검증]: EXP-015 `prepare_edges_vectorized`. q = rint(w × 2^F). w = 1.0이면 exact 플래그와 q = 0, 반올림 결과가 2^F이면 rounded 플래그와 q = 0. 비unity q = 0은 그대로 0.
4. **B3 cell 중심 스케줄** [검증]: `schedule(work, mode="cell_cached")`가 edge를 cell 순서로 정렬. cell 마지막 edge에 last 플래그.
5. **입력 표현** [검증]: B0 또는 C3. 아래 3절.
6. **비동기 H2D** [검증: 바이트, 모델: 시간]: packet 전체를 장치 DRAM에 상주(Route B). H2D = packet 바이트(A는 key-last sideband 없음).
7. **장치 처리** [검증: 기능, 미정: RTL]: edge 스트림에서 bin을 읽고 linked-bin map(정렬 u32)을 이분 탐색해 X 행 범위를 구한다(후보당 6패치 probe 약 8.1 M회, miss당 평균 약 15회). 행은 whole-row LRU 캐시에 올리고 PE가 gene별로 소비한다.
8. **PE 기여 발행** [검증]: x(u16), q, 플래그를 받아 아래 5절 연산을 수행.
9. **누적** [검증]: 현재 cell의 resident 행에 gene별 상태를 갱신.
10. **완료와 출력** [검증]: cell-last를 소비한 뒤 행을 canonical CSR로 인계하고 해제.
11. **비동기 D2H와 Host 복원** [검증: 바이트·복원, 모델: 시간].

## 3. 필드와 wire 형식

| 경계 | 필드 | 폭 |
|---|---|---|
| H5 → Host | count | u16 호환 |
| packet header | magic, 정밀도·형식 코드, 6개 u64 개수 필드 | 64 B |
| linked-bin map | 원본 bin 번호(정렬) | u32 |
| B0 X 행 | 포인터 u64, entry = gene u32 + count u16 | 6 B/entry |
| C3 X 행 | 오프셋 u32, entry = gene u16 + count u16 | 4 B/entry |
| edge | bin u32, cell u32, word u32 | 12 B |
| edge word | q = bit 0–23, exact = bit 24, rounded = bit 25, cell-last = bit 26 | 상위 5 bit는 사용 안 함 |
| 캐시·staging의 복호화 X entry | gene u32 + count u16 | 6 B |
| 누적 행 (SRAM 내부) | 행 descriptor 16 B + ⌈n × (gene 32 b + 상태 30/35 b) / 8⌉ B, bit-packed | `Layout.accumulator(n)`. 외부 W B와 무관 |
| 출력 header | 64 B (F18: EXP-015 magic, F23: `EX19CSR1`, 정밀도, 폭) | 64 B |
| 출력 본문 | indptr u64 × (cells+1), indices u32 × nnz, [F23/8B이고 nnz 홀수면 4 B 0 padding], 상태 W B × nnz | little-endian |
| 상태 word | value (F+11 bit) \| overflow << (F+11) | F18 30 bit, F23 35 bit |

**[계약]** PE 내부 입력 워드: F18은 x16, q18, bypass1, last1, addr28(Phase 1-B). F23의 64 bit 입력 워드와 주소 폭, F18 전체 출력 워드의 주소 배치는 확정된 규약이 없다(`pe_contract.md`). 이 명세는 이를 정하지 않으며 PE 포트 후보도 정하지 않는다. 기능 모델은 gene, x, q, 플래그를 스칼라로 전달한다.

## 4. 메모리 분할과 수명 (논리, 총 65,536 B)

| 영역 | M0 (B0) | M1 (C3) | 용도 |
|---|---:|---:|---|
| cache | 15,984 | 15,960 | whole-row LRU, 복호화 X 행 |
| accumulator | 47,936 | 47,864 | 현재 cell 누적 행 (16 B는 control로 이전) |
| staging | 1,024 | 1,024 | 직전 행 보존과 oversized 행 wire-backed 스트리밍 |
| FIFO | 256 | 256 | 출력 스트림 |
| I/O | 128 | 128 | 인계·fallback scratch (+ingress 84 B 한계 검산) |
| control | 144 | 240 | cell 번호, commit/drain 상태, 외부 spill 주소 (M1은 decoder 96 B 포함) |
| PE | 64 | 64 | 연산 scratch |

측정 최대 live(A, 6패치): accumulator 20,461 B(F18), 22,110 B(F23/8B). 총 36,761–38,506 B(+84 B ingress 포함). **[검증]**

수명: 누적 행은 cell의 첫 active 기여에서 생기고 cell-last 소비 후 인계와 동시에 해제된다. 한 cell이 끝나기 전에 다른 cell의 행이 resident가 되지 않는다. 종료 시 잔류 상태는 0이다(실행 assert). 캐시는 whole-row LRU이며 보류 6패치의 hit 비율은 0.03%(165/514,307)로, 실제로는 행 버퍼처럼 동작한다.

## 5. PE 산술 [검증, 독립 재구현]

- unity(exact 또는 rounded): P = x << F. 곱셈기를 쓰지 않는다.
- 비unity: P = x × q. 폭 F18 34 b, F23 39 b. q = 0이면 기여를 발행하지 않고 cell-last 소비는 유지.
- 누적: S = A + P를 충분한 폭에서 계산하고 A' = min(S, 2^(11+F) − 1), ovf' = ovf OR (S > 상한). 상한 도달만으로 새 overflow가 생기지 않는다.
- 양자화 half-tie는 ties-to-even. 원본 half-tie와 payload 계약은 미확인이다(`pe_contract.md`).
- 정밀도별 폭: F18 A 29 b/상태 30 b, F23 A 34 b/상태 35 b.

원본 김예지 PE 코드는 통합되지 않았다. 위 산술은 보고서 기반의 독립 재구현이다.

## 6. 누적 상태 수명, spill, fallback

- **기본 경로** [검증]: resident 행이 accumulator 안에 들어가면 모든 갱신이 SRAM에서 끝난다. 보류 54개 A 조건 모두 spill 0건이다. 최대 출력 행은 2,638 gene(patch_2_1)이며 행 크기는 F18 20,461 B, F23 22,110 B(16 + ⌈2,638 × 62 / 8⌉, 16 + ⌈2,638 × 67 / 8⌉와 일치)로 accumulator 47,936 B 안에 들어간다. 한 행의 수용 한계는 약 6,180 gene(F18), 5,720 gene(F23)이며 최대 가능 행(18,085 gene)은 넘는다.
- **외부 dense-row** [검증: 강제 용량 fixture, 실제 데이터에서는 미발생]: 행 크기가 accumulator를 넘으면 cell의 상태를 DRAM의 gene × W B dense 행(W는 외부 상태 폭)으로 옮기고(초기화 쓰기), 갱신마다 RMW, drain 때 전체 스캔. 단일 fragment scratch(I/O)를 재사용한다.
- **Row drain** [검증]: cell-last 소비 후 행을 gene 순서의 canonical CSR로 출력. 순서 보장은 소프트웨어 정렬로 구현돼 있으며 하드웨어 정렬 비용은 A의 장부에 없다. **[미정]**
- **빈 행**: indptr 값이 이전과 같다. 보류 패치별 빈 행 0–302개.
- **q = 0과 0 상태**: 비unity q = 0 기여는 발행하지 않는다. 출력에는 값 0인 상태를 넣지 않고 Host 복원이 0 값을 거절한다.
- **resident 행 검색** (gene → entry): 모델은 dict이며 비용이 없다. **[미정]** 색인 구조(해시, CAM, 정렬 삽입 등)를 정해야 한다.

## 7. 비동기 시스템 (Host ↔ 장치)

[검증: 이벤트 구조와 바이트, 모델: 시간] 흐름은 Host prep → H2D → kernel → D2H → Host post다. EXP-015 엔진: 공유 DMA·PCIe·DRAM 자원 하나, kernel 하나, 풀마다 입력 하나와 출력 하나만 상주하는 유한 1-slot buffer, downstream 우선 비선점 정책. Host worker는 1개다. 같은 입력이면 이벤트 지문이 재현된다(대표 재실행 7건).

## 8. 오류와 overflow 처리

- 입력: packet은 실행 전에 `compressed.decode`로 wire 문법을 검증한다. linked-bin 누락, pointer와 행 길이 불일치는 오류로 중단한다.
- 출력 Host 복원: magic, 정밀도·폭, cells·genes·nnz, 길이, padding 0, CSR 정규성, 값 padding, 0 값을 검사하고 위반 시 거절한다.
- overflow: 상태별 sticky 비트가 상태 word에 실려 Host가 boolean 배열로 복원한다. 보류 162조건에서 overflow 상태는 0이다. 즉 실제 데이터로 overflow 경로를 실행한 적이 없고 합성 입력으로만 시험됐다. 관측 단위 가중치 누적 최대 2,024(42패치, patch_1_4)는 I11 한계 2,048에 가깝다.
- 포화 도달: overflow로 표시하지 않는다.

## 9. 구현 범위 구분

| 구현·검증됨 (Python 기능 모델) | 아직 없음 (RTL/HLS/FPGA) |
|---|---|
| 입력·출력 wire, B3 순서, whole-row LRU, 독립 정수 PE, cell 누적, spill fixture, canonical CSR, 이벤트 모델 | 합성 가능한 PE와 메모리 컨트롤러, 포트·banking·RAW·forwarding, clock·II, DSP/LUT/BRAM, 5B packer, C3 decoder, A의 색인·정렬 구조, 실제 DMA, 전력 |
