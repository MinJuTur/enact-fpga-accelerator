# 최종 설계 결정 (봉인 정책 적용)

적용 규칙: Phase 6-A `selection-policy.md`와 `evaluation-protocol.json`의 `decision`. 새 가중치, 임계값, 사후 동률 해소 기준을 도입하지 않았다. 순서는 정확성, 64 KiB 적격, 응용 정확성, prepared 명목 makespan, raw와 기타 비용, Host 변동성과 처리율 민감도, Pareto다.

## 단계별 적용

| 순서 | 판정 | 결과 |
|---|---|---|
| 1 기능 정확성 | 162/162 전체 CSR bit-exact | 모든 후보 적격 |
| 2 64 KiB 적격 | 예약 65,536 B, 영역별 live 이하 | 모든 후보 적격 (A 여유 ≥ 27 KB, B 4.7 KB, C 388 B) |
| 3 응용 정확성 | C1~C3 충족, 독립 C4 BLOCKED | C4 필수 응용 판정 보류 |
| 4 prepared 명목 makespan | 3개 층 (A < C < B), 층 안 구분 불가 | 인터페이스 A. 정밀도, 형식, 폭은 미결 |
| 5 raw, payload, DRAM, SRAM, Host | raw 구분 불가. A가 SRAM, DRAM(C 대비), D2H(B 대비)에서 낮음 | A 유지. 정밀도·형식·폭은 지표마다 갈림 |
| 6 Host 변동성, 처리율 민감도 | 층 순서 불변, A 내부는 시나리오에 따라 뒤바뀜 | 정밀도·형식·폭은 조건부 |
| 7 Pareto | B/C 8개 후보가 모두 A에 엄격 지배 | A 확정. A 내부 Pareto 전면: F18 {B0, C3}, F23 {B0, C3}, 5B 포함 시 5B가 8B를 지배 |

## 1. 확정 가능한 설계 요소 (범위: 평가한 variant, 동일 조직 6패치, 64 KiB 논리 예산, 봉인된 모델)

1. **인터페이스 A**: cell-level last, cell 완료 후 행 drain과 해제, 누적 영역에는 cell 하나의 행만 상주.
2. **공통 아키텍처 계약 유지**: G0-D0 전체 18,085 feature ordinal, B3 cell 순서 스케줄, whole-row LRU, Route B(장치 DRAM 상주 packet), 독립 정수 PE(ties-to-even 양자화, unity bypass, 정수 곱셈, 포화 누적, sticky overflow), canonical CSR 출력. 이 계약은 이번 단계에서 다시 비교하지 않았고 162개 조건에서 bit-exact다.
3. **논리 SRAM 예산 적격**: A의 최대 live 36.8–38.5 KB(예약 65.5 KB 대비 여유 27 KB 이상).
4. **Host가 병목이라는 모델 결과**: 432/432행에서 `host_worker`가 병목이며 후보 간 시간 차이의 대부분은 Host 단계(복원, key-last 준비)에서 나온다. 따라서 모델이 보여 주는 시간 개선 수단은 장치 설계보다 Host 준비 비용이다.
5. **B/C는 이번 범위에서 주 설계에서 제외**하고 음성 결과와 비교 근거로 보존.

## 2. 조건부 권고 설계

공통 아키텍처의 매개변수로 제안한다. 동적 재구성 하드웨어를 구현했다는 뜻이 아니다.

| 구성 | 정밀도 / 입력 / 저장폭 | 권고 상황 | 근거 |
|---|---|---|---|
| **기본 (D)** | A / F18 / B0(M0) / 4 B | C1~C3로 충분하고 구현·비용 최소화 | 최소 F, 최소 D2H와 DRAM, decoder 없음, 모델 시간 동급 |
| 대역폭·용량 대체 (D-C3) | A / F18 / C3(M1) / 4 B | H2D 전송량 또는 장치 DRAM 용량이 제약, DRAM 대역폭 ≤ 1–2 GB/s | H2D −31.7%, DRAM −14.5%, on-demand decoder 필요 |
| 고정확도 (H) | A / F23 / B0(M0) / 8 B | 수치 정확도 필요. 명목 모델 중앙값 최단(1.101 s) | 오차 44배 작음. D2H +50%, DRAM +23% |
| 고정확도 + 최소 바이트 (H-5B) | A / F23 / C3(M1) / 5 B | 고정확도에 더해 D2H·DRAM 제약 | D2H 162.8 MB, DRAM 291.6 MB (F23 중 최소). packer와 decoder 미확인 |

**기본 구성(D)을 고른 이유**는 규칙의 2차 지표(실제 payload, 확장 DRAM, SRAM, Host, 구현 복잡도)에서 D가 같거나 낮고, 주 지표는 4개 A 후보가 구분되지 않기 때문이다. 이것은 성능 우승 판정이 아니라 동률 안에서 비용이 가장 작은 구성이라는 의미다. 규칙 안에 가중치가 없으므로 정밀도·형식·폭 각각은 위 표처럼 조건부로 남긴다.

## 3. 미확정 설계 요소

| 요소 | 필요한 추가 근거 |
|---|---|
| C4 필수 응용에서의 정밀도 (F18 대 F23) | 역사적 C4 채점 규약(마커, 매핑, 정규화, 점수식, 동점, 대상 세포) 확보와 재현 |
| A의 resident-row gene 색인과 drain 정렬 구조 | 설계와 SRAM, 시간 비용 반영. 36 KB 직접 lookup은 64 KiB 초과 |
| F23 연산기 처리율, F18 대비 상대 속도 | HLS/RTL 합성과 시뮬레이션 |
| 5B packer/unpacker와 물리 접근 비용 | 사이클 수준 시뮬레이션 또는 보드 측정 |
| C3 on-demand decoder 면적과 처리율 | HLS/RTL |
| clock, II, DSP/LUT/BRAM, 전력, RAW/forwarding, backpressure, 포트 banking, DRAM 유효 대역폭 | 합성, 배치배선, 보드 측정 |
| CPU 대비 속도 이득 | 모델은 A prepared(1.10–1.18 s)와 CPU prepared(1.23 s)의 범위가 겹치며 Host 준비 비용이 같은 크기. 실제 FPGA 측정 필요 |
| 인터페이스 선정의 일반성 | 다른 key-level 구조(소형 색인, Host 쪽 sideband 제거), 다른 조직, 다른 예산 |

## 4. 이 결정이 주장하지 않는 것

- 실제 FPGA에서 CPU보다 빠르다.
- 실제 BRAM 사용량이 64 KiB 이하이다. 논리 장부일 뿐이다.
- F23이 독립적으로 C4를 통과했다.
- 독립 환자 데이터에서 검증됐다.
- B/C 계열 전체가 비효율적이다.
