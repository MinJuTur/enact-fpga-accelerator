# EXP-019 최종 아키텍처 기술 명세 (인터페이스 A + 유한 해시 누적기)

이 문서는 EXP-019 최종 권고 구조의 단일 기술 명세다. 구조와 크기 수치는 이 문서를 기준으로 하고, 다른 문서는 이 문서를 가리킨다. Phase 7 `final-architecture-spec.md`의 데이터 흐름·wire 형식을 이어받고, 그 문서가 [미정]으로 남긴 A의 gene 색인과 drain 정렬을 Phase 7-A 구조로 채웠다. Phase 7 문서는 수정하지 않았다.

근거 코드: `experiments/exp019/bounded_cell_index.py`, `bounded_cell_drain.py`(Phase 7-A, Phase 8-A에서 변경 없이 실행), `integrated_kernel.py`, `integrated_host.py`, `integrated_output.py`, `pe.py`, `cost_model.py`, `experiments/exp012~015/`. 그림: `figures/fig01-system-architecture.svg`, `fig02-pe-hash-accumulator.svg`, `fig03-bitmap-drain.svg`.

## 0. 표기

| 표기 | 뜻 |
|---|---|
| **[V]** | Python 기능 모델에서 실행되고 독립 oracle과 bit-exact로 검증된 동작 |
| **[C]** | 문서화된 논리 설계 계약. 모델이 크기·규칙으로만 사용하거나 일부만 실행 |
| **[M]** | 조건부 성능 모델의 가정 (측정값 아님) |
| **[H]** | HLS/RTL/FPGA에서 정하고 검증해야 하는 항목 |

이 명세는 논리 아키텍처다. HLS, RTL, 합성, 보드 실행은 하지 않았다.

## 1. 구성 매개변수

| 매개변수 | 값 | 상태 |
|---|---|---|
| 인터페이스 | A: cell-level 완료·출력·해제 | 현재 연구 범위의 권고 |
| 정밀도 F / 정수부 I | F18/I11 (기본), F23/I11 (대체) | [V] C1~C3 42/42. C4 BLOCKED |
| 외부 상태 폭 W | F18 4 B, F23 8 B 또는 5 B | [V] 바이트 / [H] 5 B packer |
| 입력 형식 / SRAM 분할 | B0 / M0, C3 / M1 | [V] / [H] C3 decoder |
| 총 논리 SRAM 예약 | 65,536 B | [C] |
| 색인 | 4,096 slot 해시, 활성 entry 한도 3,072 | [V] |

## 2. 데이터 흐름

| 단계 | 내용 | 상태 |
|---|---|---|
| 1. ENACT 입력 | H5 count(관측 최대 439), geometry, 전체 18,085 feature ordinal(중복 symbol 위치 보존) | [V] |
| 2. Host 공간 전처리 | Assignment C, G0-D0. ENACT intersects 규칙. 단일 연결 w=1, 공유 bin은 교차 면적 기반 w. 면적 0 접촉과 다중 연결을 임의 제거하지 않음 | [V] |
| 3. Vectorized Host 준비 | EXP-015 `prepare_edges_vectorized`. q = rint(w·2^F) (ties-to-even). w=1이면 exact, 반올림 결과가 2^F이면 rounded, 두 경우 q=0과 unity 플래그 | [V] 측정 시간 |
| 4. B3 cell 중심 순서 | `schedule(work, mode="cell_cached")`. cell의 마지막 edge에 cell-last | [V] |
| 5. 입력 packet | B0(행 entry 6 B) 또는 C3(4 B) | [V] 바이트 |
| 6. H2D | 공유 1-slot 비동기 DMA. packet 전체를 장치 DRAM에 상주(Route B) | [V] 바이트 / [M] 시간 |
| 7. On-demand decoder | edge의 bin으로 linked-bin map(정렬 u32)을 이분 탐색, X 행 범위를 얻음. C3는 복호화 | [V] 기능 / [H] |
| 8. Whole-row LRU | 복호화 X 행을 15,984 B(M0) / 15,960 B(M1) 캐시에 둠 | [V] |
| 9. 유효 기여 발행 | (gene, x, q, 플래그). 곱이 0이면 발행하지 않음. cell-last 소비는 유지 | [V] |
| 10. PE | 3절 | [V] |
| 11. 유한 해시 누적 | 4절 | [V] |
| 12. Cell 완료와 drain | cell-last 소비 후 bitmap scan drain으로 canonical CSR 행을 인계하고 해제 (5절) | [V] |
| 13. D2H | 공유 1-slot 비동기 DMA. 출력 header 64 B + indptr u64 + indices u32 + 상태 W B | [V] 바이트 / [M] 시간 |
| 14. Host 출력 복원 | magic, 정밀도·폭, 길이, padding, CSR 정규성, 0 값 거절. overflow 비트를 boolean 배열로 복원 | [V] |

wire 필드 표(packet header, B0/C3 행, edge word의 q bit 0–23 / exact 24 / rounded 25 / cell-last 26, 출력 본문)는 Phase 7 명세 3절과 같다(`results/exp019/phase7/final-architecture-spec.md`). PE 내부 입력 워드의 비트 배치와 F23 64 bit 입력 워드 주소 폭은 확정된 규약이 없다 [H].

## 3. PE 산술 [V]

김예지 보고서 기반 규약의 **독립 재구현**이다(원본 PE 코드는 통합되지 않았다).

- unity(exact 또는 rounded): P = x << F. 곱셈기를 쓰지 않는다.
- 비unity: P = x × q. 곱 폭 F18 34 b, F23 39 b. 비unity q = 0이면 기여를 건너뛴다.
- 누적: S = A + P, A' = min(S, 2^(11+F) − 1), ovf' = ovf OR (S > 상한). 상한 도달만으로는 overflow가 아니다.
- 값 폭 F+11 bit (F18 29 b, F23 34 b), 상태 = 값 + sticky overflow 1 b (F18 30 b, F23 35 b).
- 관측 단위 가중치 누적 최대 2,024 (42패치, patch_1_4) < I11 한계 2,048. 실제 데이터의 overflow는 0이고 overflow 경로는 합성 입력과 강제 fixture로만 실행됐다.

## 4. 유한 해시 누적기 [V]

| 항목 | 값 (코드 기준) |
|---|---|
| slot 수 | 4,096 (`DEFAULT_SLOTS`, 2의 거듭제곱 검사) |
| 해시 | `home = ((gene × 0x9E3779B1) & 0xFFFFFFFF) >> 20`. 32 bit 곱의 상위 12 bit (`shift = 32 − log2(4096)`) |
| 충돌 처리 | 선형 탐사, `slot = (slot + 1) & 4095` (wrap-around) |
| 빈 slot | key = `0xFFFFFFFF` (`EMPTY`). gene ordinal은 18,085 미만이라 충돌 없음. 별도 valid bit 없음 |
| entry | gene 32 b + 상태(값 F+11 b, overflow 1 b) = F18 62 b, F23 67 b |
| 활성 entry 한도 | 3,072 (load factor 0.75). `entries_for(layout, Layout.accumulator(3072))`로 계산되어 3,072 |
| 존재 bitmap | 18,085 bit → 64 bit word 283개 = 2,264 B |
| 색인 control | 32 B 예약 (entry 수, scan 위치, spill 모드 등. 레지스터 배치는 [H]) |

**lookup과 삽입.** 기여마다 home slot에서 key가 gene이거나 EMPTY일 때까지 탐사한다. 탐사 1회 = entry 1개 읽기. EMPTY에 닿으면 key를 쓰고 bitmap 비트를 세우며(word 읽기-수정-쓰기) entry 수를 1 늘린다. 갱신과 삽입은 entry 쓰기 1회다. 값은 3절 규칙으로 포화 누적한다.

**초기화.** 테이블은 kernel 시작 때 전부 EMPTY다 [C] (시작 시 4,096 slot과 283 word의 1회 초기화는 장부에 없다). cell마다 전체 테이블을 지우지 않고 drain에서 사용한 slot과 0이 아니었던 bitmap word만 지운다 [V].

**용량 초과 (spill/fallback).** `n + 행 길이 > 3,072`일 때만 행의 새 gene 수를 세는 사전 검사 탐사를 한다. `n + 새 gene 수 > 3,072`이면 색인을 flush(drain과 같은 scan·탐사·정리 비용을 `flush_*`로 계상)하고, 기존 참조 커널의 외부 dense-row spill이 cell을 DRAM의 gene × W B 행으로 옮긴다. flush된 내용은 같은 cell의 참조 행과 일치해야 하며, 일치하지 않으면 실행을 중단한다. 외부 dense-row의 초기화 쓰기, 갱신 RMW, drain scan은 기존 DRAM 장부가 계상한다. **실제 데이터 90조건에서는 이 경로가 한 번도 실행되지 않았다.** 강제 fixture에서만 검증했다(Phase 7-A 단위 테스트, Phase 8-A 5구성).

**Overflow 저장과 복원.** sticky overflow는 entry 상태에 저장되고, drain 때 상태 word `value | ovf << (F+11)`로 출력된다. spill 시에는 외부 dense-row의 W B 상태에 같은 비트로 유지된다(Phase 3 fixture와 Phase 8-A fixture에서 overflow key 2개 유지 확인). Host가 overflow 비트를 boolean 배열로 복원한다.

## 5. Bitmap scan canonical CSR drain [V]

1. cell-last 소비 후 entry 수가 0이면 scan하지 않는다.
2. bitmap 283 word를 순서대로 읽는다. 켜진 비트가 gene 오름차순 목록이다.
3. 목록의 gene마다 테이블을 탐사해 값과 overflow를 읽는다. 탐사 사슬을 지키기 위해 이 구간에는 slot을 지우지 않는다.
4. 읽은 slot을 모두 EMPTY로 쓰고(gene당 1회), 0이 아니었던 bitmap word를 0으로 쓴다.
5. 결과 행은 기존 `emit_direct`/`final_write` 경로(FIFO 256 B, I/O 128 B)로 출력된다. DRAM 쓰기, fragment, indptr 갱신은 기존 장부가 계상한다.
6. drain 결과가 같은 cell의 참조 행과 다르면 중단한다. drain 후 테이블과 bitmap이 비어 있는지 모든 cell에서 확인한다(`assert_empty`, stale 검사). 그 뒤에 다음 cell이 시작한다.

비교 정렬은 쓰지 않는다. 출력 계약(cell 순서, gene 오름차순, 중복 없음, 값 0 제거, overflow 보존, 모든 cell의 행 포인터)은 기존과 같다.

## 6. 메모리: 논리 저장량, 접근 폭, 물리 조직

| 항목 | F18 | F23 | 성격 |
|---|---:|---:|---|
| 논리 entry | 62 bit | 67 bit | [V] 실행 표현 |
| bit-packed table (4,096 × entry) | 31,744 B | 34,304 B | [V] 용량 장부 |
| 모델 접근 폭 (탐사·쓰기 1회) | 8 B | 9 B | [V] 접근 장부 (⌈bit/8⌉) |
| byte-aligned table (4,096 × 8/9 B) | 32,768 B | 36,864 B | 민감도 검산만. 실행 표현 아님 |
| aligned 예약 비트 / entry | 2 | 5 | 민감도 |
| bitmap + control | 2,264 + 32 B | 2,264 + 32 B | [V]/[C] |
| 고정 색인 구조 (packed) | 34,040 B | 36,600 B | [V] |
| 고정 색인 구조 (aligned) | 35,064 B | 39,160 B | 민감도 |
| 3,072 entry live 한도 (16 B descriptor + packed) | 23,824 B | 25,744 B | [V] |
| 물리 BRAM/URAM 배치, 포트, banking | 미정 | 미정 | [H] |

검산: 4,096 × 62 / 8 = 31,744, 4,096 × 67 / 8 = 34,304, 4,096 × 8 = 32,768, 4,096 × 9 = 36,864, ⌈18,085 / 64⌉ = 283, 283 × 8 = 2,264, 31,744 + 2,264 + 32 = 34,040, 34,304 + 2,264 + 32 = 36,600.

**분할 (총 65,536 B 예약, [C]).** cache 15,984 (M0) / 15,960 (M1), accumulator 영역 47,936 / 47,864, staging 1,024, FIFO 256, I/O 128, 기본 control 144 / 240 (M1은 decoder 96 B 포함), PE 64. 색인 구조는 기존 accumulator 영역 안에 들어가며 다른 영역의 크기는 바뀌지 않았다. accumulator 영역의 미사용분은 F18 13,824–13,896 B, F23 11,264–11,336 B다.

**SRAM 수치의 세 종류.**

| 정의 | 계산 | 보류군 54조건 범위 (Phase 8-A) |
|---|---|---|
| 고정 예약 | 분할 합 | 65,536 B (모든 조건) |
| live peak | 측정 영역 peak 합 + ingress 한계 84 B (누적은 실제 entry 수) | 34,621–49,362 B |
| 고정 구조 포함 peak | cache·staging·FIFO·I/O·PE 측정 peak + 기본 control + 고정 색인 구조 + 84 B | 51,176–53,952 B (aligned 가정 52,344–56,512 B) |

영역별 live peak는 54조건 모두 해당 영역 한도 이하다(`results/exp019/phase8a/memory-occupancy.csv`).

## 7. 기본 및 대체 구성

| 목적 | 구성 | 고정 구조 포함 peak (B) | 집계 범위 |
|---|---|---:|---|
| 기본 | A / F18 / B0 / M0 / 4 B | 51,320 | 보류 6패치 최대 (개발 4패치 최대와 같음) |
| 대역폭 절감 | A / F18 / C3 / M1 / 4 B | 51,392 | 같음 |
| 높은 수치 정확성 | A / F23 / B0 / M0 / 8 B | 53,880 | 같음 (5 B도 같은 값) |
| 정확성과 이동량 절감 | A / F23 / C3 / M1 / 5 B | 53,952 | 같음 (8 B도 같은 값) |

기본 구성의 선택 이유는 C1~C3를 만족하는 최소 정밀도와 가장 단순한 입력 경로다. 다른 구성보다 모든 지표에서 낫다는 뜻이 아니다. 예를 들어 F18/C3는 H2D를 31.7% 줄이고, F23/B0/8B는 nominal 모델 시간이 12 ms 짧으며 오차가 약 44배 작다. 구성 간 모델 시간 차이는 Host 측정 envelope 안에 있다. 선택 규칙은 `final-design-decision.md`.

## 8. 비동기 시스템 [M]

EXP-015 엔진: 공유 DMA·PCIe·DRAM 자원 하나, kernel 하나, 풀마다 입력·출력 각 하나만 상주하는 1-slot buffer, downstream 우선 비선점. Host worker 1개. Host 단계 시간은 측정값(Phase 6-B Host 벤치마크)을 쓰고, 장치 시간은 nominal 가정(200 MHz, II=1, 4 lane, PCIe 8 GB/s, DRAM 16 GB/s)과 Phase 5의 가산 규칙으로 계산한다.

색인 비용은 kernel 시간에 직렬로 더한다: `(탐사 읽기 + entry 쓰기) × 1 ns + bitmap 바이트 / 8 B × 1 ns`, 전체를 lookup 율 배수로 나눈다(nominal 1, `lookup_slow` 0.25). 이것은 B/C의 lookup 비용과 같은 규칙의 **대리 비용**이며 200 MHz 단일 lane의 사이클 수가 아니다. 사이클당 탐사 수와 PE 갱신과의 중첩은 정하지 않았다 [H].

## 9. 오류 처리

- 입력 wire 문법 위반, linked-bin 누락, 포인터·행 길이 불일치: 실행 전 중단.
- 색인: entry 한도 초과(사전 검사 이후), bitmap과 entry 수 불일치, bitmap에 있는 gene이 테이블에 없음, drain과 참조 행 불일치, stale 상태: AssertionError로 중단 (기능 모델의 검증 장치. 하드웨어 오류 처리 방식은 [H]).
- 출력 복원: 형식·길이·정규성 위반과 0 값 거절.

## 10. 구현 범위

| Python 기능 모델에서 구현·검증 | 아직 없음 |
|---|---|
| 입력·출력 wire, B3 순서, decoder 기능, whole-row LRU, 독립 정수 PE, 유한 해시 누적, bitmap drain, spill fixture, canonical CSR, 비동기 이벤트 모델 | HLS/RTL, 합성 가능한 PE·메모리 컨트롤러, clock·II, 포트·banking, RAW hazard·forwarding, pipeline stall, ready/valid·backpressure, DSP/LUT/BRAM, C3 decoder 처리율, F23 5 B packer, 실제 DMA, cache tag·LRU 관리 비용, 전력 |
