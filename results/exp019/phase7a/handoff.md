# Phase 7-A 인수인계 (Phase 8 입력)

## Phase 8 착수 가능 여부

착수할 수 있다. 다만 아래 팀 결정 중 첫 두 항목은 Phase 8 문서에 쓸 주장의 범위를 바꾼다. Phase 8과 9는 시작하지 않았다.

## 팀 결정이 필요한 항목

| 항목 | 선택지 | 영향 |
|---|---|---|
| B/C 소형 색인 대안을 평가할지 | 평가하지 않음(현재 결론: A는 평가한 B/C variant 대비 우위) / 별도 실험으로 구현 | SRAM 지배 주장을 쓸 수 있는지가 달라진다. 구현하지 않으면 논문에서 "A의 SRAM 우위는 B/C의 현재 직접 lookup 구현 한정"이라고 써야 한다 |
| 보류군에서 신규 A 구조를 실행할지 | 하지 않음(정확·가정 구분으로 보고) / 54조건 실행(사후 확인, 독립 평가 아님) | 보류군 기능 정확성 주장 가능 여부 |
| A 구조의 entry 한도(3,072)와 해시 | 유지 / 다른 조직 대비 여유 확대(예: 테이블 크기 변경) | 보류 최대 행 2,638개 대비 여유 14% |
| 입력 cache(15,984 B) 용도 | 현재 유지 / 별도 설계로 재검토 | LRU 효과 0.02%. 정책 변경은 이번 단계에서 하지 않았다 |
| 정밀도·입력 형식·저장폭 기본값 | Phase 7 handoff와 같음 | 값이 바뀌는 항목은 SRAM 수치뿐 |

## Phase 8에 넘기는 자료

- 갱신된 SRAM 수치: A 고정 구조 포함 peak 51,320–53,952 B(`updated-design-recommendation.md`). Phase 7 문서의 36.8–38.5 KB는 이 값으로 대체한다.
- Phase 7 정정 목록에 추가: `evidence-audit.md` 3절(73,011 B 추정의 가정).
- 허용·금지 표현 추가:
  - 허용: "A의 gene 색인과 drain 정렬 비용을 유한 구조로 계상한 뒤에도 평가한 B/C variant에 대해 비용 우위가 유지됐다(개발군)".
  - 금지: "A가 SRAM에서 인터페이스적으로 우월하다", "B/C가 구조적으로 SRAM을 더 쓴다", "보류군에서 신규 구조를 검증했다".

## 재현 명령

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = '<로컬 human_colorectal 경로>'   # 소스와 산출물에 기록하지 않음
$env:OMP_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'
# 1) 개발군 36조건 (약 10분, 4 workers). 프로토콜 SHA-256은 raw manifest에 기록됨
& $py -B -m experiments.exp019.phase7a --data-root $root --output results/tmp/exp019-phase7a/dev --workers 4
# 2) 별도 프로세스 재실행(대표 3조건)
& $py -B -m experiments.exp019.phase7a --data-root $root --output results/tmp/exp019-phase7a/replay --replay --workers 3
# 3) cache 제거 진단 (측정만)
& $py -B -m experiments.exp019.phase7a_cache_audit --data-root $root --output results/tmp/exp019-phase7a/cache-ablation
# 4) 분석과 회귀 (데이터 경로 불필요)
& $py -B -m experiments.exp019.phase7a_report --run results/tmp/exp019-phase7a/dev --replay results/tmp/exp019-phase7a/replay --output results/exp019/phase7a
```

`phase7a_report`는 CSV와 `regression-results.json`, `reproducibility.json`, `gate-evaluation.csv`를 다시 쓴다. 문서(`*.md`), `acceptance.csv`, `protocol.json`은 손으로 작성하거나 복사했다. 원시 개발 체크포인트는 Git 제외 경로 `results/tmp/exp019-phase7a/`에 있다.

## 주의

- 개인 경로, 원본 데이터, PE 참고 명세, `results/tmp`는 공개 저장소에 올리지 않는다.
- Git add, commit, push는 하지 않았다. 신규 파일은 untracked다.
- 공동 실험 기록과 Google Docs는 수정하지 않았다.
- `cache-ablation` 진단은 프로토콜을 고정한 뒤 추가한 측정이며 어떤 판정에도 쓰이지 않았다.
