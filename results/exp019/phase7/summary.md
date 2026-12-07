# EXP-019 Phase 7 요약: 근거 감사와 통합 아키텍처 선정

## 결론

- **인터페이스 A(cell-level last)** 를 기술적 최종 인터페이스로 선정한다. B/C의 평가한 variant 8개는 같은 정밀도·입력 형식의 A에 4개 지표(peak SRAM, 확장 논리 DRAM, H2D, D2H)에서 엄격히 지배됐고, prepared 모델 시간은 A < C < B 세 층으로 분리됐다(틈 1.07 s, 0.28 s). 범위는 평가한 B/C variant, 동일 조직 보류 6패치, 64 KiB 논리 예산, 봉인된 모델이다.
- A에서 정밀도(F18/F23), 입력 형식(B0/C3), F23 저장폭(8 B/5 B)은 하나로 정해지지 않는다. 4개 A 후보의 prepared 범위가 모두 겹친다. 규칙에 가중치가 없으므로 조건부 권고로 둔다. 기본 구성은 A / F18 / B0 / 4 B, 대체는 `final-design-decision.md`의 표를 따른다.
- 이 결론은 A의 resident 행 gene 색인과 drain 정렬 비용이 장부에 없다는 한계 아래에 있다. 36 KB급 직접 lookup을 A에 더하면 64 KiB를 넘는다.
- 모델의 병목은 432/432행에서 Host다. A의 prepared 시간(1.10–1.18 s)은 CPU FP64 prepared(1.23 s)와 범위가 겹친다. FPGA가 CPU보다 빠르다는 근거는 없다.
- C4는 BLOCKED. 실제 FPGA 구현·합성·전력은 미확인이다.

## Phase 6-B 28개 기준 판정 (`phase6b-acceptance-audit.csv`)

26 PASS, 2 PARTIAL, FAIL/BLOCKED 0. PARTIAL은 23번(개발군과 보류군 비교는 합계 비교뿐이고 "B/C 이득 재현 실패" 서술은 근거 부족이라 정정)과 26번(선정 근거 정리가 불완전했고 Phase 7이 보완)이다. 15번은 추정 범위와 한계를 기록했으므로 PASS이며, Phase 6-A의 물리 접근 검산 PARTIAL(전체 커널 주소·포트 미확인)은 그대로 유지한다.

## 12개 주 후보 (6패치 합, 최대는 max, 정수 바이트)

| 후보 | peak live SRAM | 확장 DRAM | H2D | D2H | prepared(s) | 층 | raw(s) | Host 범위(s) |
|---|---:|---:|---:|---:|---:|---|---:|---|
| A-F18-B0-M0-4B | 36,761 | 319,948,346 | 125,098,920 | 144,734,848 | 1.113 | 1 | 130.07 | 1.032–1.253 |
| A-F18-C3-M1-4B | 36,857 | 273,418,532 | 85,457,340 | 144,734,848 | 1.178 | 1 | 130.13 | 1.094–1.245 |
| A-F23-B0-M0-8B | 38,410 | 392,274,910 | 125,098,920 | 217,008,824 | 1.101 | 1 | 130.06 | 1.024–1.252 |
| A-F23-C3-M1-8B | 38,506 | 345,730,284 | 85,457,340 | 217,008,824 | 1.152 | 1 | 130.11 | 1.065–1.308 |
| C-F18-B0-M0-4B | 65,148 | 1,477,211,559 | 127,750,957 | 144,734,848 | 2.730 | 2 | 131.57 | 2.425–3.091 |
| C-F18-C3-M1-4B | 65,070 | 1,431,711,757 | 88,109,377 | 144,734,848 | 2.599 | 2 | 131.44 | 2.405–2.914 |
| C-F23-B0-M0-8B | 65,148 | 2,706,729,799 | 127,751,809 | 217,008,824 | 2.892 | 2 | 131.72 | 2.632–3.271 |
| C-F23-C3-M1-8B | 65,070 | 2,662,244,973 | 88,110,229 | 217,008,824 | 2.581 | 2 | 131.40 | 2.380–2.981 |
| B-F18-B0-M0-4B | 60,676 | 393,884,607 | 127,750,957 | 216,633,936 | 4.183 | 3 | 133.09 | 3.739–4.738 |
| B-F18-C3-M1-4B | 60,780 | 347,354,793 | 88,109,377 | 216,633,936 | 4.065 | 3 | 132.97 | 3.732–4.574 |
| B-F23-B0-M0-8B | 60,680 | 466,232,927 | 127,751,809 | 288,928,816 | 4.221 | 3 | 133.15 | 3.780–4.726 |
| B-F23-C3-M1-8B | 60,784 | 419,688,301 | 88,110,229 | 288,928,816 | 3.922 | 3 | 132.84 | 3.553–4.449 |

12개 모두 기능 PASS, 용량 PASS, 총 예약 65,536 B, C1~C3 충족(F18/F23 모두), C4 BLOCKED. raw 경계는 12개 모두 한 겹침 군이다. 영역별 최대, DMA 포함 DRAM, lookup·행 SRAM 접근, Host prep·post, first completion, 처리량, 8개 시나리오 순위는 `final-candidate-comparison.csv`에 있다. F23 5B 보조 6쌍은 `storage-sensitivity-comparison.csv`, 동일 분할 대조 9쌍은 `partition-comparison.csv`에 별도로 있다.

## 개발군과 보류군 (`development-heldout-normalized.csv`)

기여당 정규화 prepared 시간을 같은 군의 A와 비교한다. 개발 4패치는 Phase 5의 최적화 B/C(F18/B0/M0)가 있다.

| 구현 (F18/B0/M0/4B) | 개발: B/A, C/A | 보류: B/A, C/A |
|---|---|---|
| prepared 시간 비 | 3.38, 2.11 | 3.76, 2.45 |
| 확장 DRAM 비 | 1.22, 3.45 | 1.23, 4.62 |
| peak SRAM 비 | 1.70, 1.88 | 1.65, 1.77 |

개발군에서도 A가 B/C를 지배했고 보류군이 이를 반복했다(Phase 6-B summary의 "재현 실패" 서술을 정정). B가 개발의 7.8 s에서 보류의 4.2 s로 줄었다는 해석은 구현 차이와 패치 수 차이 때문에 유효하지 않다. 다른 정밀도·형식의 B/C는 개발군에 짝이 되는 최적화 구현이 없어 구현 개선 비교를 하지 않았다.

## Phase 6-B 보고의 정정

C 행 fallback 30,590건, 키 spill 64,538건, lookup 초기화 2.54 GB, lookup SRAM 접근 3.31 GB, slot 값 접근 1.94 GB는 주 후보 4개를 합산한 값이다. 후보 하나의 값은 각각 7,644–7,651셀, 15,425–16,844건, 약 0.636 GB, 약 0.828 GB, 약 0.484 GB다. 상세는 `evidence-audit.md` 4절.

## 파일

`evidence-audit.md`, `phase6b-acceptance-audit.csv`, `recomputed-figures.csv`, `final-candidate-comparison.csv`, `interface-selection.md`, `precision-selection.md`, `input-format-selection.md`, `storage-width-selection.md`, `final-design-decision.md`, `final-architecture-spec.md`, `final-system-architecture.svg`, `final-pe-memory-flow.svg`, `selection-uncertainty.md`, `claims-and-evidence.csv`, `contributions.md`, `hardware-validation-roadmap.md`, `phase7-acceptance.csv`, `handoff.md`, `manifest.json`.
