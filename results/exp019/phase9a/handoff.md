# Phase 9-A → Phase 9-B / 9-C 인수인계

Phase 9-A에서 한 Git 작업은 상태 확인, 로컬 브랜치 생성, 경로를 명시한 스테이징, 로컬 커밋뿐이다. push, merge, reset, clean, PR, Google Sheets/Docs 수정은 하지 않았다. 커밋 SHA와 사후 검증 결과는 이 문서에 넣지 않았다(자기 참조 방지). `git rev-parse experiment/exp019-integration`으로 확인하고, 사후 기록은 Git 제외 경로 `results/tmp/exp019-phase9a/commit-record.json`에 있다.

## Phase 9-B: 원격 반영 (사용자 승인 후 실행)

기준: 로컬 `main`은 `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`이고 마지막으로 알려진 `origin/main`과 같다. Phase 9-A에서는 fetch하지 않았으므로 원격이 그 사이에 바뀌었는지는 확인하지 못했다. 실험 브랜치는 이 main 위에 커밋 하나를 얹은 구조다.

```powershell
cd <저장소 루트>
git status --short --branch                      # 브랜치 experiment/exp019-integration, 작업 트리에 제외 자료만 남았는지
git fetch origin                                 # 원격 main이 4fe6f40 그대로인지 확인 (읽기 전용)
git log --oneline origin/main..experiment/exp019-integration
git diff --stat origin/main...experiment/exp019-integration
git push -u origin experiment/exp019-integration # 새 브랜치만 push, main은 건드리지 않음
```

`git fetch`에서 `origin/main`이 앞서 있으면 push하기 전에 중단하고 보고한다(rebase나 merge를 임의로 하지 않는다). push 후 PR은 GitHub 웹에서 만들거나 사용자가 승인한 경우에만 `gh pr create --base main --head experiment/exp019-integration`로 만든다. main 병합은 별도 승인이며 병합 방식(merge commit 또는 squash)도 사용자가 정한다. 기존 실험 브랜치는 `exp/NNN-...` 이름을 썼으나 이번 브랜치는 지시에 따라 `experiment/exp019-integration`이다. 이름을 맞추려면 push 전에 로컬에서만 바꿔야 한다(`git branch -m`, 승인 필요).

## push 전 사용자 검토 항목

1. **연구 기여 서술**: `final-research-report.md`의 2절과 15절, `final-claims-and-evidence.csv`, README의 EXP-019 항목은 비공개 보고서에 근거한 서술이다. 두 연구자의 공식 검토 기록이 없다(Phase 8-B 통과 기준 13번 PARTIAL). 기여 서술 문서 두 개(Phase 7, 8-B)와 팀 초안 두 개는 커밋하지 않았다.
2. **`C:/dev/venvs/...` 경로**: 이전 단계 파일 15개(문서 13개, `phase2b/manifest.json`, `phase8b/excluded-file-inventory.csv`)에 가상환경 위치가 있다(계정 이름 없음, 기존 EXP-010 README와 같은 위치). 봉인·manifest 해시 때문에 수정하지 않았다. 공개해도 되는지 확인한다.
3. **PE 계약 문서**(`experiments/exp019/pe_contract.md`, `results/exp019/phase1b/`): 비공개 보고서를 요약한 문서다. 원문과 겹치는 구간은 검출되지 않았다. 요약 수준이 공개 가능한지 김예지의 확인이 필요하다.
4. **`environment.json` 두 건**(`phase5`, `phase6b`)은 소유자 확인 전까지 커밋하지 않았다. 공개하려면 별도 커밋으로 추가한다.
5. **`.gitattributes`** 두 줄(`/experiments/exp019/** -text`, `/results/exp019/** -text`)과 **`.gitignore`** 한 줄(`error-cases.csv`)을 추가했다. 첫 번째는 봉인 해시가 clone에서도 같도록 하는 변경이며 되돌리면 Windows clone에서 LF 파일이 CRLF로 바뀌어 봉인 소스 해시가 깨진다.
6. 이전 단계 문서 일부는 제외한 파일을 링크한다(`publication-safety-audit.md` 5절).

## Phase 9-C: 공동 기록과 연구 문서 (로컬 자료)

Google Sheets/Docs는 열지도 수정하지도 않았다. 아래 초안은 로컬에 있고 앞의 네 개는 공개하지 않았다.

| 초안 | 경로 | SHA-256 | 크기 (B) | 공개 |
|---|---|---|---:|---|
| 공동 실험 기록 초안 | `results/exp019/phase8b/experiment-record-draft.md` | `f42f43a3c6b2c714c51c374b1166f66c972875a2bff5acec4496381c69eb0b1a` | 2,558 | 아니오, 로컬 검토 |
| 공동 연구 문서 초안 | `results/exp019/phase8b/joint-research-document-draft.md` | `a2b6d35a918a26f531f7c492e93326b9ba400b0cdb2cf2e37dff79c52bfd3ff7` | 2,514 | 아니오, 로컬 검토 |
| 연구 기여 (Phase 8-B) | `results/exp019/phase8b/contributions.md` | `03ad742325107e2e8cae0bb325353be07f54eff05b09fb00375a1b54547cfdfc` | 5,920 | 아니오, 로컬 검토 |
| 연구 기여 (Phase 7) | `results/exp019/phase7/contributions.md` | `4487981cd52de03d2431523b71acd892da48e9aeb21a6a8ccb9d299a6298121a` | 3,626 | 아니오, 로컬 검토 |
| 한국어 연구 요약 | `results/exp019/phase8b/executive-summary-ko.md` | `7b680a98fcc0e93f0e5f0adc1702b081f5ce7d2b9dfc739d4269844d3428f3ad` | 2,302 | 예 |
| 최종 연구 보고서 | `results/exp019/phase8b/final-research-report.md` | `9d925cf6481656d9a7837862ced4c3d9885c486cb3fc174cf28967cc5217b99b` | 16,794 | 예 (위 1번 검토 항목) |

공동 기록에 옮길 때 상태 표현은 "소프트웨어 기능 모델 검증 완료, 하드웨어 구현 미수행"이다. 독립 C4는 BLOCKED, 유한 색인 A의 보류 54조건은 사후 검증이라고 함께 적는다. 두 연구자의 확인 후에 `contributions.md`와 공동 연구 문서를 확정한다.

## 재생성과 확인

```powershell
$py = '<검증된 Python 3.11.9 venv>\Scripts\python.exe'
& $py -B -m experiments.exp019.phase9a_release scan --data-root <로컬 데이터 루트>   # 공개 안전성 검사
& $py -B -m experiments.exp019.phase9a_release snapshot --name <새 이름>              # 공개 스냅샷 테스트
& $py -B -m experiments.exp019.phase9a_release inventory                              # 목록과 manifest 재생성
```

`inventory`는 `release-file-inventory.csv`와 `release-manifest.json`을 덮어쓴다. 문서(`*.md`)와 `acceptance.csv`는 손으로 작성했고 이 명령이 덮어쓰지 않는다.
