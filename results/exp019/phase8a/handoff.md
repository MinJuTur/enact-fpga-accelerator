# Phase 8-A 인수인계

Phase 8-A는 여기서 멈췄다. Phase 8-B/9, git add/commit/push, 봉인 소스 수정은 하지 않았다. `experiments/exp019/`와 `results/exp019/`는 untracked 상태이다.

## 재현 명령

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = '<로컬 human_colorectal 경로>'   # 소스와 산출물에 기록하지 않음
$env:OMP_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'
# 1) 봉인과 Phase 7-A 전체 프로토콜 SHA 검증은 phase8a_report가 수행한다
# 2) 보류군 54조건 (workers 6에서 30분 이상. 도구 시간 한도가 짧으면 체크포인트로 재개 가능)
& $py -B -m experiments.exp019.phase8a --data-root $root --output results/tmp/exp019-phase8a/main --workers 6
# 3) 대표 4조건 별도 프로세스 재실행
& $py -B -m experiments.exp019.phase8a --data-root $root --output results/tmp/exp019-phase8a/replay --replay --workers 4
# 4) 분석표와 전체 regression (데이터 경로 불필요)
& $py -B -m experiments.exp019.phase8a_report --run results/tmp/exp019-phase8a/main --replay results/tmp/exp019-phase8a/replay --output results/exp019/phase8a
```

`--skip-regression`을 주면 regression을 건너뛰며 `regression-results.json`이 null이 된다. 최종 산출물은 건너뛰지 않은 실행이다.

`phase8a_report`는 CSV, JSON, `gate-evaluation.csv`를 다시 쓴다. `summary.md`, `final-design-recommendation.md`, `selection-limitations.md`, `acceptance.csv`, `handoff.md`, `protocol.json`, `protocol.sha256`, `run-manifest.json`, `manifest.json`은 손으로 작성하거나 복사한 파일이므로 보고서를 다시 돌려도 덮어쓰지 않는다.

임시 체크포인트(`results/tmp/exp019-phase8a/`)는 Git 대상이 아니다. 54조건 체크포인트는 원자적 쓰기이며 manifest 일치 시 재개된다.

## 신규 파일 (`experiments/exp019/`)

`phase8a.py`, `phase8a_protocol.json`, `phase8a_report.py`, `phase8a_fixtures.py`, `test_bounded_limit.py`, `test_phase8a.py`. 기존 소스는 수정하지 않았다. probe 분포는 `ProbeHistogramIndex`(`bounded_cell_index.py`의 복사 하위 클래스)로 얻었고, 원본과의 동치를 `test_phase8a.py`가 검증한다.

## Phase 8-B 입력

- 고정 구성: A/F18/B0/M0/4B(기본), A/F18/C3/M1/4B, A/F23/B0/M0/8B, A/F23/C3/M1/5B.
- 검증된 값: peak entry 2,638/3,072, load factor 0.644, 평균 탐사 1.0993, 최대 31, 고정 구조 포함 peak 51,176–53,952 B.
- 비용: 기존 A 대비 +92 ms(nominal), +420 ms(lookup 4x 지연). 손익분기 색인 연산 배율 12.2x(C), 23.4x(B).
- 열린 항목: B/C compact index, 실데이터 spill, 입력 cache tag/LRU 비용, 최악 탐사 상한, 독립 검증.

## 팀 결정이 필요한 항목

| 항목 | 선택지 | 영향 |
|---|---|---|
| B/C compact index를 구현할지 | 구현 (별도 실험) / 구현하지 않고 "평가한 B/C 구현 대비 A"로 서술 | SRAM 지배 주장 가능 범위. 구현하면 B/C peak 하한이 A보다 낮아질 수 있음 |
| 독립 검증 | 새 holdout 패치 사용 가능 여부 확인 / 사후 검증으로만 서술 | 논문에서 "검증" 표현의 강도 |
| entry 한도 3,072 | 유지 / 변경(새 사전 등록 필요) | 관측 최대 2,638 대비 여유 14.1%. 변경은 SRAM 구성과 spill 빈도에 영향 |
| 최악 탐사 상한과 사이클당 탐사 수 | 정책 결정 | 관측 최대 31이 평균 1.10과 크게 다름 |
| 입력 cache tag/LRU 비용 | A/B/C 공통으로 계상 / 제외 유지 | 비용 모델의 완전성 |
| 정밀도·입력 형식·저장폭 기본값 | Phase 7 handoff와 같음 | 값이 바뀌는 것은 SRAM 수치만 |

## 주의

- 개인 경로, 원본 데이터, PE 참고 명세, `results/tmp`는 공개 저장소에 올리지 않는다.
- 공동 실험 기록(Google 문서)은 수정하지 않았다.
- 논문 결론, FPGA 성능, 에너지, C4 판정은 확정하지 않았다. 시간 값은 모델 값이다.
