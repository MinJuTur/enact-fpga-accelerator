# Phase 8 인수인계

## Phase 8 착수 가능 여부

착수할 수 있다. 다만 아래 열린 항목은 Phase 8 전에 팀 결정이 필요하다. Phase 7은 Phase 8과 9를 시작하지 않았다.

## Phase 8에 넘기는 확정 사항

1. 인터페이스 A와 공통 계약(G0-D0, B3 cell 순서, whole-row LRU, Route B, 독립 정수 PE, canonical CSR). 범위는 `interface-selection.md`의 한정 조건을 따른다.
2. 조건부 구성 4개(`final-design-decision.md` 2절)와 선택 규칙.
3. 근거 파일의 해시: `manifest.json`.
4. Phase 6-B 보고의 정정 목록(`evidence-audit.md` 4절). 논문과 보고서에는 정정 값을 쓴다.
5. 주장별 허용·금지 표현(`claims-and-evidence.csv`).

## 팀 결정이 필요한 항목

| 항목 | 선택지 | 필요한 근거 |
|---|---|---|
| 기본 정밀도 | F18(기본 권고) 또는 F23 | C4 필수 여부, 역사적 채점 규약 |
| 기본 입력 형식 | B0(기본 권고) 또는 C3 | 대상 장치의 H2D·DRAM 제약 |
| F23 저장폭 | 8 B(기본 권고) 또는 5 B | packer 처리율과 장치 DRAM 대역폭 |
| A의 resident 행 색인과 drain 정렬 | 구조 선택 후 비용을 장부에 반영 | 설계. 이 항목이 A 선정의 하드웨어 일반성을 좌우한다 |
| Host 쪽 최적화를 별도 실험으로 할지 | 모델에서 Host가 병목 | 새 평가 계약 (봉인 평가의 사후 변경 금지) |

## 재현 명령

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = '<로컬 human_colorectal 경로>'   # 소스와 산출물에 기록하지 않음
$env:OMP_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'
& $py -B -m experiments.exp019.phase7 --output results/exp019/phase7 --data-root $root
```

`--skip-regression`으로 회귀를 건너뛸 수 있고 `--data-root`를 생략하면 원본 입력 지문 대조가 빠진다. 이 명령은 `results/exp019/phase7/`의 CSV와 `integrity-audit.json`을 다시 쓴다. 문서(`*.md`), 그림(SVG), `claims-and-evidence.csv`, `phase7-acceptance.csv`는 손으로 작성했으며 스크립트가 만들지 않는다. SVG 생성기와 임시 점검 스크립트는 `results/tmp/exp019-phase7/`(Git 제외)에 있다.

## 주의

- `results/tmp/`의 원시 체크포인트, 원본 데이터, PE 참고 명세, 개인 경로는 공개 저장소에 올리지 않는다.
- Git add, commit, push는 하지 않았다. `experiments/exp019/`와 `results/exp019/`는 untracked 상태다.
- 공동 실험 기록과 Google Docs는 수정하지 않았다.
