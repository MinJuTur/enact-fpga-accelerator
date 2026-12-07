# Phase 7 근거 감사

`experiments/exp019/phase7.py`가 보존된 Phase 6-B 증거를 읽기 전용으로 재검산했다. 보류 커널은 다시 실행하지 않았고 봉인 소스는 수정하지 않았다. 결과 파일: `integrity-audit.json`, `checkpoint-audit.csv`, `recomputed-figures.csv`, `phase6b-acceptance-audit.csv`.

## 1. 봉인과 입력

| 항목 | 값 | 결과 |
|---|---|---|
| 평가 프로토콜 SHA-256 | `5e7bef30…daff79c` | 일치 |
| 소스 manifest SHA-256 | `68fea02c…917161c0` | 일치 |
| Phase 5 프로토콜 SHA-256 | `a1831a49…da00da83d` | 일치 |
| 봉인 소스(보존 근거 포함) | 118개 | 불일치 0 |
| 동결 artifact | 6개 | 불일치 0 |
| PE 참고 명세 SHA-256 | `9de1cd9b…1af84` | 일치, Git 제외 |
| 원본 H5와 패치별 CSV 4종 | 6패치 | `verify_seal --data-root`로 재대조, 일치 |
| 보류 순서 | patch_1_5, 2_2, 6_3, 2_1, 6_1, 5_1 | 최초 시작 시각이 이 순서 |

## 2. 체크포인트와 재유도

- 162개 원시 체크포인트: 전부 `PASS`, 행이 봉인 매트릭스와 일치, 현재 SHA-256이 집계표와 Kiro 인수 기록 둘 다와 일치(불일치 0).
- 조건별 CSR 지문(indptr, indices, values)이 Phase 2-B의 독립 기준 파일(`results/tmp/exp019-phase2b/main/<patch>/f18|f23.json`)과 162/162 일치. 같은 패치와 정밀도 안에서는 A/B/C, B0/C3, 4/5/8 B가 모두 같은 CSR 지문을 갖는다.
- 원시 체크포인트와 Host JSON에서 Phase 6-B 집계 함수를 다시 돌린 결과가 게시된 CSV와 같다: 시스템 모델 432행 일치, 27개 후보 합계 일치.
- 동결 분할(`frozen-memory-partitions.csv`)과 체크포인트 분할이 162/162 일치. 영역별 peak는 전부 분할 이하(총 여유 최소 388 B).
- 모델 불변식: `first ≤ makespan`, `patches/s × makespan = 6`, 이용률 ≤ 0.9996. 432행 전부 병목이 `host_worker`다.
- 대표 재실행 7건: 봉인 선택 규칙(첫 두 패치의 A/F18/B0, B/F23/C3/8B, C/F23/C3/5B와 첫 관측 spill)을 코드로 다시 도출한 집합과 같고, 고정 Host 이벤트 지문이 원본과 재실행에서 같다.
- 회귀: 34개 모듈에서 162 tests OK (Phase 7에서 재실행).

## 3. 작업 주체와 실행 환경

- Codex: 기능 162건, 대표 재실행 7건, patch_1_5 Host/CPU 계측(마지막 기능 조건 종료 08:43:01 UTC 이후 08:48–08:49 UTC).
- Kiro(Phase 6-B 인수): 봉인과 지문 재검증, 회귀, 나머지 5패치 Host/CPU 계측(09:19–09:33 UTC), 집계와 그래프.
- Kiro(Phase 7): 이 감사와 선정 표. 기능 조건 신규 실행 0건.
- 현재 확인 가능한 환경(감사 시점): Python 3.11.9, BLAS 스레드 1, Windows. 이는 과거 실행 환경을 소급해 단정한 값이 아니다. 과거 값은 Codex가 기록한 `results/exp019/phase6b/environment.json`(Python 3.11.9, numpy 1.26.4, scipy 1.13.1, 16 logical cores, RAM 33.9 GB)을 따른다. Kiro 실행 구간용 별도 환경 파일은 없다.
- Codex 부분 집계 34파일은 `results/tmp/exp019-phase6b/codex-partial-phase6b-backup/`에 보존돼 있다. `results/exp019/phase6b/`의 집계 CSV는 최종 집계로 갱신됐고 최종 집계와 백업을 섞어 쓰지 않았다.
- Git: HEAD `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`, 브랜치 main, staged 없음, `experiments/exp019/`와 `results/exp019/`는 untracked.

## 4. Phase 6-B 보고의 수치 정정

원본 기록 파일은 수정하지 않았고 정정은 이 문서와 `recomputed-figures.csv`에만 둔다.

| 항목 | Phase 6-B 보고 | 정정 |
|---|---|---|
| C 행 fallback 30,590건 | "주 조건 합" | 주 C 후보 4개의 합. 후보 하나는 7,644(F18) 또는 7,651(F23). 6패치 합 |
| C 키 spill 64,538건 | 같음 | 4개 합. 후보 하나는 15,425(B0/M0) 또는 16,844(C3/M1) |
| 더티 lookup 초기화 2.54 GB | "B와 C 각각" | B 4개 후보 합이며 C도 같은 값. 후보 하나는 약 0.636 GB |
| Lookup SRAM 접근 3.31 GB | 같음 | 4개 합. 후보 하나는 0.828 GB(`primary-results.csv`의 `lookup_sram`과 같음) |
| Slot 값 접근 1.94 GB | 같음 | 4개 합. 후보 하나는 약 0.484 GB |
| 해제/FIFO 144.4 M, 정렬 351.6 M | 같음 | 각각 4개 합. 후보 하나는 약 36.1 M, 약 87.9 M |
| 조기 해제 88.7–92.6% | B/C 조기 해제 비율 | 패치×F 단위 범위. 키 수 가중 6패치 값은 0.919. B/C와 B0/C3에서 같은 Host 벤치마크 값이며 SRAM 이득이 아님 |
| 최대 논리 SRAM 65,148 B | 확인 | 162조건 최댓값(patch_6_3 C/F18/B0). 84 B ingress 한계를 포함. 영역 합계 65,064 B는 이를 제외 |
| Host 복원, CPU, A makespan | 확인 | 일치. A makespan 1.10–1.18 s는 6패치 이벤트 시퀀스이며 CPU W@X 단독 시간과 같은 경계가 아님 |

추가로 두 서술이 근거 부족으로 판정됐다.

1. Phase 6-B `summary.md`의 "B/C가 개발군에서 기대한 이득을 보류군에서 재현하지 못했다"는 근거가 없다. Phase 5 개발군에서도 A가 B/C를 지배했다(`results/exp019/phase5/summary.md`, `pareto-comparison.csv`). 보류군은 그 결과를 반복했다. 정규화 비교는 `development-heldout-normalized.csv`.
2. 같은 문서의 "B의 prepared 모델은 개발 7.8 s보다 보류 4.2 s로 줄었다"는 서로 다른 구현(직접 lookup 대 더티 lookup + packed Host)과 다른 패치 수(4 대 6)를 비교한 값이라 구현 개선의 증거가 아니다.

## 5. 비용 계상의 비대칭 (선정 해석에 필요한 한계)

모델은 B/C의 키 슬롯 조회 구조(18,085개 u16 직접 lookup 36,170 B와 bitmap)와 C의 행 정렬(`sort_work`)을 SRAM과 시간 장부에 올렸다. A는 현재 cell의 resident 행을 소프트웨어 dict로 찾고 drain 때 `sorted(row)`로 정렬하며(`experiments/exp012/whole_cell.py`), 이 두 동작의 하드웨어 비용은 장부에 없다.

- 정렬: C 후보 하나의 `sort_work`는 약 8.8천만 비교(n⌈log2 n⌉ 규칙, 6패치 합)다. A의 출력 행에 같은 규칙을 직접 적용해 계산하지는 않았지만 같은 출력 행 집합이므로 비슷한 크기로 추정된다. C와 같은 1 ns/비교 프록시로 약 0.09 s이며, A의 6패치 커널 시간 합 0.077–0.093 s와 비슷한 크기다. 모델은 Host 병목(Host 이용률 0.94–0.95, 커널 0.07–0.08)이라 prepared makespan에 거의 영향이 없을 것으로 추정하지만 재계산은 실행하지 않았다.
- 검색 구조: A의 SRAM 점유 22 KB 안에는 gene→entry 색인이 없다. B와 같은 36,250 B 직접 lookup을 A에 더하면 peak가 F18 73,011 B, F23/8B 74,660 B로 65,536 B를 넘는다(단순 합산 추정이며 캐시 예산 조정은 반영하지 않음). 해시형 같은 소형 색인은 설계하지 않았고 비용을 알 수 없다.

따라서 "A가 B/C를 지배한다"는 결론은 봉인된 비용 경계 안에서 성립하며, A의 하드웨어 실현 비용(색인, 정렬)이 포함된 결론이 아니다. 봉인된 평가를 바꾸지 않았고 이 한계를 모든 선정 문서에 연결했다.
