# EXP-019 공개 안내: 공개 범위, 제외 자료, 재현성, manifest

이 저장소는 공개(public)다. 이 문서는 EXP-019 파일 중 무엇이 공개되고 무엇이 공개되지 않는지, 그 때문에 어떤 검증이 공개 파일만으로 가능하거나 불가능한지, 두 종류의 배포 manifest가 어떻게 다른지 설명한다. 이전 단계의 문서와 manifest는 해시를 보존하려고 수정하지 않았다. 이 문서는 팀원의 공개 동의를 대신하지 않는다. 연구 기여 서술과 보고서 기반 PE 내용은 두 연구자의 검토 전 상태다(Phase 8-B 통과 기준 13번 PARTIAL).

## 1. 공개하지 않는 자료

| 자료 | 크기 | 사유 |
|---|---:|---|
| `results/exp019/phase2b/error-cases.csv` | 95,677,647 B (744,950행) | 세포 단위 파생 데이터. 대용량이며 어떤 코드·테스트·그림도 읽지 않는다(`summarize_precision.py`가 쓰기만 함). `.gitignore`에 정확한 경로로 등록 |
| `results/exp019/phase5/environment.json`, `phase6b/environment.json` | 824 B, 826 B | CPU·RAM·패키지 버전 기록. 소유자 확인 전. 패키지 버전은 `phase8b/reproducibility-guide.md`에 있다 |
| `results/exp019/phase7/contributions.md`, `phase8b/contributions.md` | 3,626 B, 5,920 B | 연구 기여 서술. 두 연구자의 검토 전 |
| `results/exp019/phase8b/experiment-record-draft.md`, `joint-research-document-draft.md` | 2,558 B, 2,514 B | 공동 기록·공동 연구 문서 초안. 공개 범위 미정 |
| `results/tmp/` 전체 | - | 원시 체크포인트, Host JSON, 임시 산출물. Git 제외 경로 |
| 비공개 PE 참고 명세 | - | 팀원 보고서 기반의 비공개 참고 자료. 원문은 어디에도 복사하지 않았고 문서에는 SHA-256만 있다 |
| 원본 ENACT 데이터 | - | 공개 다운로드가 가능하다는 사실과 재배포 허용은 다르다. `--data-root`로만 받는다 |

위 파일은 작업 환경에는 그대로 있고 삭제하거나 옮기지 않았다.

## 2. 제외한 자료를 가리키는 문서

이전 단계 문서에는 위 파일을 링크하거나 이름으로 언급하는 곳이 남아 있다. 봉인과 manifest 해시 때문에 고치지 않았다.

| 종류 | 문서 | 대상 |
|---|---|---|
| 끊어지는 마크다운 링크 (1건) | `results/exp019/phase2b/summary.md` | `error-cases.csv` |
| 이름 언급 | Phase 7: `summary.md`, `evidence-audit.md`, `phase7-acceptance.csv`, `manifest.json` | `contributions.md`, `environment.json` |
| 이름 언급 | Phase 8-B: `summary.md`, `handoff.md`, `final-research-report.md`(140행), `acceptance.csv`, `reproducibility-*.md`, `public-file-inventory.csv`, `manifest.json` 등 | 제외한 파일 전체 |
| 이름 언급 | Phase 6-B `kiro-takeover.md`, Phase 9-A 문서 | `environment.json`, 제외한 파일 전체 |

공개 저장소에서 이 문서들이 가리키는 파일은 열리지 않는다.

## 3. 제외 자료가 필요한 감사

공개 파일만으로는 다음을 완전히 수행할 수 없다.

- Phase별 연구 manifest의 전체 검증. 공개 파일에서 확인할 수 있는 항목: Phase 7 31/32, Phase 7-A 37/37, Phase 8-A 28/28, Phase 8-B 38/41. Phase 1-A~6-B manifest는 원시 체크포인트 경로와 실행 지문을 함께 담는다.
- Phase 6-B 체크포인트 170개와 Phase 8-A 원시 체크포인트 54개의 해시 대조, `phase8a_report`, `phase8b_audit`, 탐사 히스토그램과 그림 10의 재생성(`phase8b_report`). 모두 `results/tmp/` 원시 결과와 비공개 PE 참고 명세 지문이 필요하다.
- 입력 지문 검증(보류 6패치, 개발 4패치)과 각 단계의 재실행. 원본 데이터가 필요하다.

공개 파일만으로 가능한 것은 단위 테스트(아래 4절), 봉인 소스 118개와 동결 artifact 6개의 해시 검증(`verify_seal`), 모듈 import, CLI `--help`, 공개한 결과 파일의 열람과 해시 대조다.

## 4. 재현성

- `results/tmp/`는 Git 제외 경로라 clone에 없다. 테스트 전에 빈 폴더를 만든다(README의 명령). 없으면 `exp012.test_phase3b`가 실패한다.
- 공개 후보 스냅샷(원본 데이터 없음)에서 폴더 없이 36/37 모듈(164개), 폴더를 만든 뒤 37/37 모듈(173개)이 통과했다(`results/exp019/phase9a/public-test-results.json`).
- 이 검사는 연구에 쓴 같은 로컬 환경(Windows, Python 3.11.9 venv)에서 했다. 새 환경이나 Linux·macOS의 검증이 아니다.

## 5. manifest의 종류와 해시 기준

| manifest | 범위 | 해시 기준 | 상태 |
|---|---|---|---|
| `results/exp019/phase*/manifest.json` | 전체 로컬 연구 증거 (제외한 파일과 원시 결과 포함) | 연구 당시 작업 트리 바이트 | 수정하지 않음 |
| `results/exp019/phase9a/release-manifest.json` (v1) | 커밋 `1f038f8e6b8666527251d0c5eeabdd10596c1fe8`의 공개 파일 | Windows 작업 트리 바이트 | 수정하지 않음. 이후 바뀐 파일(README.md 등)은 v1과 해시가 다르다 |
| `results/exp019/phase9b/release-manifest-v2.json` | 이 manifest를 담은 커밋의 EXP-019 공개 파일 (자기 자신 제외) | **Git에 저장된 blob 바이트** | 이번 보완에서 추가 |

줄바꿈 때문에 같은 파일이 플랫폼마다 다른 해시를 가질 수 있다. 이 PC는 `core.autocrlf=true`다.

- `experiments/exp019/**`와 `results/exp019/**`는 `.gitattributes`에서 `-text`이므로 blob이 작업 파일과 같고 어느 플랫폼의 체크아웃에서도 같은 바이트다. 봉인 소스와 해시는 그대로다.
- `README.md`, `docs/experiment-plan.md`, `.gitignore`, `.gitattributes` 4개는 blob이 LF다. v1의 해시는 Windows 작업 트리의 CRLF 바이트이므로 Windows 체크아웃에서는 일치하지만 LF로 체크아웃하는 환경(예: README.md의 Linux·macOS 기본)에서는 일치하지 않는다. v2는 이 4개에 blob 해시와 함께 LF·CRLF 두 체크아웃 해시를 모두 허용 값으로 기록한다.

확인 명령 (Git이 필요한 첫 번째가 기준이다):

```powershell
python -B -m experiments.exp019.phase9b_verify verify --git-rev HEAD
python -B -m experiments.exp019.phase9b_verify verify --worktree <체크아웃 폴더>
```

실제로 실행한 범위: Windows에서 Git 리비전 검증, Windows 체크아웃 폴더 검증, 그리고 4개 문서를 LF로 바꾼 복사본에 대한 검증(LF 체크아웃의 모의 실험). Linux나 macOS에서 직접 실행하지는 않았다.

## 6. Phase 9-A 문서의 정정

| 위치 | 서술 | 정정 |
|---|---|---|
| `phase9a/public-reproducibility-audit.md` 2절 | "README와 재현 가이드에 `results/tmp/` 생성 안내를 넣었다" | 커밋 `1f038f8`에서는 README에 없고 Phase 8-B 재현 가이드에만 있었다. 이번 보완에서 README에 추가했다 |
| `README.md` 마지막 문단 | "연구용 비공개 저장소" | 저장소는 공개다. 정정했다 |
| `phase9a/release-manifest.json` | 4개 문서의 해시 | CRLF 작업 트리 바이트 기준임을 위 5절에 명시. v1은 바꾸지 않음 |
