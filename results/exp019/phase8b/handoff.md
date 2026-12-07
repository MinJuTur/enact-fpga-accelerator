# Phase 8-B → Phase 9 인수인계

Phase 8-B는 여기서 멈춘다. Phase 9는 시작하지 않았다. Git add/commit/push/merge/reset/clean/PR, Google Sheets/Docs 수정은 하지 않았다. `experiments/exp019/`와 `results/exp019/`는 untracked 상태이며 staged 파일은 없다.

## Phase 9 작업 목록

### GitHub (사용자 승인 후)

1. 브랜치: AGENTS.md 규칙대로 실험 브랜치(예: `exp/019-integration`)를 만든다. main 병합은 별도 승인.
2. 파일 목록 검토: `public-file-inventory.csv`(공개 후보, 경로·종류·크기·SHA-256·추적 여부·ignore 여부·검토 사유), `excluded-file-inventory.csv`(제외).
3. 반드시 제외: `results/exp019/phase2b/error-cases.csv`(95.7 MB 파생 데이터), `results/tmp/`(원시 체크포인트, 이미 `.gitignore`), `references/exp019_yeji_pe_reference.md`(비공개, `.git/info/exclude`), 원본 ENACT 데이터, venv, `__pycache__`.
4. 확인 후 결정: `results/exp019/phase5/environment.json`, `phase6b/environment.json`(CPU·RAM·패키지, 개인 식별 정보 없음).
5. `.gitignore` 또는 `.git/info/exclude`에 `error-cases.csv` 제외 규칙 추가 여부 결정. `.gitignore`에만 의존하지 말고 `git add`에 경로를 명시한다(`git add .` 금지).
6. staging 후 `git diff --cached --stat`과 실제 staged 목록을 확인하고, 개인 경로 검사를 다시 실행한다(`phase8b_audit`).
7. README 갱신: `github-readme-draft.md`. 새 clone에서 `results/tmp/`가 없으면 `exp012.test_phase3b`가 실패하므로 README에 `results/tmp/` 생성 안내를 넣는다.
8. 커밋 메시지 제안: `EXP-019: integrated precision/interface study, bounded-index A, final audit (software model only)`.
9. 공개 전 사용자 검토: 연구자 이름 표기, 김예지 기여 서술, B/C 음성 결과 표현, "사후 검증" 표기, 공개 범위.

### 공동 실험 기록

- `experiment-record-draft.md`를 사용자·ChatGPT가 검토한 뒤 공동 기록에 옮긴다. 상태 표현은 "소프트웨어 기능 모델 검증 완료, 하드웨어 구현 미수행".

### 연구 문서

- `joint-research-document-draft.md`, `contributions.md`를 두 연구자가 검토한다(Phase 8-B #13 PARTIAL의 해소 조건).
- 논문: `abstract-en.md`, `final-research-report.md`, 그림 `figures/`. 금지 표현은 `final-claims-and-evidence.csv`의 `avoid_wording` 열.

## 팀 결정이 필요한 항목

| 항목 | 선택지 |
|---|---|
| C4 채점 규약 | 김예지가 제공 → 재채점 / BLOCKED로 논문에 서술 |
| B/C 결과 서술 | "평가한 B/C 구현 대비"로 한정 (현재 권고) |
| `error-cases.csv` | 공개 제외 (권고) / 요약표 생성 후 공개 |
| 후속 HLS/RTL | `hardware-validation-roadmap.md`의 순서와 담당 |

## 재현

`reproducibility-guide.md`. Phase 8-B 산출물 재생성:

```powershell
& $py -B -m experiments.exp019.phase8b_report
& $py -B -m experiments.exp019.phase8b_audit --data-root $root --scratch results/tmp/exp019-phase8b/<새 폴더>
```

`phase8b_audit`은 기존 scratch 폴더를 덮어쓰지 않는다. 문서(`*.md`), `experiment-history.csv`, `acceptance-traceability.csv`, `final-claims-and-evidence.csv`, `acceptance.csv`는 손으로 작성했고 위 명령이 덮어쓰지 않는다. `manifest.json`은 `results/tmp/exp019-phase8b/make_manifest.py`로 만든다.

## 로컬 전용 자료 (Git 제외)

`results/tmp/exp019-phase8b/`: 감사 스크립트 `audit.ps1`(BOM 포함 UTF-8, 데이터 경로를 환경 변수로 조합), 그림 렌더링 PNG(`render/`), 단위 테스트 복사본 5개(`clean-copy/`, `clean-copy-src/`, `clean-copy-src2/`, `clean-copy-src3/`, `clean-copy-final/`), `make_manifest.py`.
