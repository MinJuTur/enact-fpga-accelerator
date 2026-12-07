# EXP-019 정정 이력 (revision history)

기존 문서는 수정하지 않았다. 각 정정은 처음 보고된 위치, 정정한 단계와 근거 파일을 연결한다. 최종 보고서의 수치는 아래 "현재 사용하는 값"을 따른다.

| ID | 처음 보고 (위치) | 정정 단계와 근거 | 현재 사용하는 값과 해석 |
|---|---|---|---|
| R01 | C 행 fallback 30,590건, 키 spill 64,538건, 더티 lookup 초기화 2.54 GB, lookup SRAM 접근 3.31 GB, slot 값 접근 1.94 GB, 해제/FIFO 144.4 M, 정렬 351.6 M를 "주 조건 합"으로 서술 (Phase 6-B `summary.md`) | Phase 7 `evidence-audit.md` 4절, `recomputed-figures.csv` | 주 후보 4개를 합산한 값이다. 후보 하나는 행 fallback cell 7,644(F18)/7,651(F23), 키 spill 15,425(B0/M0)/16,844(C3/M1), 초기화 약 0.636 GB, lookup 접근 약 0.828 GB, slot 값 약 0.484 GB, 해제/FIFO 약 36.1 M, 정렬 약 87.9 M (6패치 합). 후보 비교는 단일 후보 값으로 한다 |
| R02 | "B/C가 개발군에서 기대한 이득을 보류군에서 재현하지 못했다" (Phase 6-B `summary.md`) | Phase 7 `evidence-audit.md` 4절, `development-heldout-normalized.csv` | 근거 부족. Phase 5 개발군에서도 A가 B/C를 지배했다. 보류군은 같은 관계를 반복했다. 개발 4패치와 보류 6패치는 패치 수가 달라 합계를 직접 비교하지 않고 기여당 정규화로 비교한다 |
| R03 | "B의 prepared 모델이 개발 7.8 s에서 보류 4.2 s로 줄었다" (Phase 6-B `summary.md`) | Phase 7 `evidence-audit.md` 4절 | 직접 성능 개선이 아니다. 개발 7.8 s(Phase 5 기준 B, 직접 lookup, 4패치)와 보류 4.2 s(더티 lookup + packed Host 복원, 6패치)는 구현도 패치 수도 다르다 |
| R04 | A의 SRAM 36.8–38.5 KB와 "A가 B/C를 지배" (Phase 6-B, Phase 7) | Phase 7 `evidence-audit.md` 5절에서 발견, Phase 7-A `missing-cost-inventory.csv`(15항목)와 `evidence-audit.md` 2절 | 기존 A는 resident 행을 Python dict로 찾고 `sorted(row)`로 정렬했으며 이 비용이 장부에 없었다(A에만 누락 5항목: 검색·삽입, 상태 SRAM 접근, 색인 공간, 초기화, drain 정렬). 기존 A 수치는 "색인·정렬 미계상 A"로만 인용한다 |
| R05 | "36 KB급 직접 lookup을 A에 더하면 F18 73,011 B, F23/8B 74,660 B로 64 KiB를 넘는다" (Phase 7 `evidence-audit.md` 5절) | Phase 7-A `evidence-audit.md` 3절, `phase7-peak-estimate-check.csv` | 계산식은 보류군 A 최대 live peak(36,761 / 38,410 B) + 직접 lookup 36,170 B + bitmap 80 B. 가정: entry의 gene 32 bit 필드 유지, accumulator live 점유 불변, B의 lookup 구조를 그대로 사용. gene 필드를 없애고 존재 bitmap과 control을 더하면 F18 64,675 B, F23 66,324 B다. "64 KiB를 넘는다"는 이 가정 안에서만 맞다 |
| R06 | A SRAM peak 36.8–38.5 KB (보류, Phase 6-B/7), 34.6–36.2 KB (개발) | Phase 7-A `updated-design-recommendation.md`, Phase 8-A `memory-occupancy.csv` | 유한 색인 A의 고정 구조 포함 peak: 개발 51,320–53,952 B (그룹 최대), 보류 51,176–53,952 B (조건 범위). 이전 live 대비 보류 조건별 +14,535~+28,784 B(평균 +18,567 B). 여유는 11,584–14,360 B. Phase 7의 "여유 27 KB 이상"은 더 이상 쓰지 않는다 |
| R07 | A의 색인 서비스 수요 0 (Phase 6-B/7 장부) | Phase 7-A `lookup-operation-counts.csv`, `drain-operation-counts.csv`; Phase 8-A `lookup-probe-statistics.csv`, `drain-costs.csv` | 실행 측정: 기여당 탐사 평균 1.0993 (보류), 1.029–1.104 (개발 조건별). drain 탐사 gene당 1.1057. bitmap scan은 비어 있지 않은 cell마다 283 word. 기여당 색인 연산 6.3–7.5 (개발). nominal kernel 모델 시간 F18/B0 76.9 → 213.3 ms (보류 6패치) |
| R08 | 보류군 신규 A 성능은 Phase 7-A 사후 추정(+90.3 ms, 가정 탐사 1.0777) | Phase 8-A `posthoc-estimate-vs-execution.csv` | 직접 실행: +92.0 ms. 추정 − 실행 = −1.75 ms (0.15%). 정확히 셀 수 있는 필드(기여, insert, drain cell, scan word)는 같고, 가정한 평균 탐사(1.0777)와 0이 아닌 word/cell(162.7)이 실제(1.0993, 178.5)보다 낮았다. 이 실행은 사후 검증이다 |
| R09 | Phase 8-A 요약의 probe "lookup 수" F18 63,639,597, F23 127,320,102 (보고 시 "약 1.9억 건") | Phase 8-B `integrity-audit.json` `probe_stream_identity`, `probe-histogram-unique-streams.json` | 같은 패치·정밀도의 조건(F18 3개, F23 6개)은 같은 기여 스트림과 같은 탐사 분포를 가진다(12/12 그룹에서 히스토그램과 색인 카운터 동일). pooled 수는 같은 스트림을 3배(F18), 6배(F23) 센 값이다. 고유 lookup 수는 F18 21,213,199, F23 21,220,017. 평균·분위수·비율·최대는 반복이 균일하므로 바뀌지 않는다 |
| R10 | 모델 시간과 CPU 시간 비교 (Phase 6-B 요약에서 A 1.10–1.18 s와 CPU 1.230 s를 함께 제시) | Phase 7 `cpu-vs-model.csv`, Phase 8-B `final-research-report.md` 12절 | 경계가 다르다. CPU는 FP64 SciPy W@X 단독 실측(6패치 중앙값 합), 모델은 Host 준비·전송·kernel·복원을 잇는 이벤트 makespan이다. CPU 패치별 중앙값의 합은 배치 makespan이 아니다. 가속 배수를 만들지 않는다 |
| R11 | Host 구간 범위를 순위 근거로 사용 | Phase 6-B `host-tie-comparison.csv`, Phase 7 `host-interval-overlap.csv`, Phase 8-A `uncertainty-analysis.csv` | 범위는 반복 측정의 min–max 합이며 신뢰구간이 아니다. 단일 PC, warm cache. prepared 경계에서 A, C, B 층은 겹치지 않고 raw 경계(약 130 s)는 12후보 모두 겹친다. 장치 처리율은 측정하지 않은 가정이다 |
| R12 | Whole-row LRU 캐시를 재사용 구조로 서술 (EXP-015 이후 설계) | Phase 7 명세 4절(보류 hit 165/514,307 = 0.03%), Phase 7-A `cache-hit-audit.csv`, `cache-ablation.csv` | hit 비율은 보류 패치별 0.016–0.23%, 개발 0.029–0.047%. 캐시를 없애면 확장 DRAM이 +0.017–0.022% (개발 2패치 측정). 실제로는 행 버퍼처럼 동작한다. cache tag 검색과 LRU 관리 비용은 A/B/C 모두 장부에 없다. 정책 변경은 하지 않았다 |
| R13 | Phase 7 인터페이스 선정 기준 #6 PARTIAL | Phase 7-A, Phase 8-A | 판정은 PARTIAL 그대로다. A 쪽 색인·정렬 비용(개발·보류)과 보류군 기능 확인(사후)은 해소됐고, B/C compact index 대안과 독립 검증은 남았다 |

## 수치 출처 표기 규칙

최종 문서는 수치마다 출처 단계를 붙인다: [P2B] 정밀도, [P6B] 봉인 보류 평가(기존 A, B, C), [P7A] 유한 색인 A 개발군, [P8A] 유한 색인 A 보류군 사후 실행, [P8B] 이번 단계의 재집계. 기존 A 수치와 유한 색인 A 수치를 한 표에 둘 때는 열 이름으로 구분한다(`final-candidate-comparison.csv`의 `candidate`가 `A_old` 또는 `A_new`).
