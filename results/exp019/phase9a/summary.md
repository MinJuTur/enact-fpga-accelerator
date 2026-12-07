# EXP-019 Phase 9-A 요약: 공개 파일 감사와 로컬 커밋 준비

Phase 8-B까지의 연구 결과를 저장소에 반영하기 위해 공개 후보를 감사하고, 공개 제외 자료를 보호하고, 저장소 문서를 갱신하고, 로컬 실험 브랜치에 커밋한다. 신규 실험, 아키텍처 변경, 원격 push, main 병합은 하지 않았다. 이 문서는 커밋에 포함되므로 커밋 SHA와 커밋 후 검증 결과는 적지 않는다. 그 값은 Git 로그와 `results/tmp/exp019-phase9a/commit-record.json`(Git 제외)에 있다.

## 1. 연구 근거 보존

시작 전 상태: 브랜치 `main`, HEAD `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`(원격 추적 브랜치와 같음), 추적 파일 변경 없음, staged 없음, 병합·rebase 진행 없음, 미추적은 `experiments/exp019/`와 `results/exp019/`뿐이었다.

| 항목 | 결과 |
|---|---|
| 평가 프로토콜, 소스 manifest, Phase 5 프로토콜, 비공개 PE 참고 명세 | 전체 SHA-256이 지정값과 일치 |
| Phase 7-A, Phase 8-A 프로토콜 | 각각의 manifest와 일치하는 전체 SHA-256 (`e861ac0d…d4f97f`, `abc2a49c…e2ea`의 전체 값) |
| 봉인 소스 / 동결 artifact | 118 / 6, 불일치 0 |
| 이전 산출물 | Phase 6-B 체크포인트 170, Phase 7 산출물 32, Phase 7-A 37, Phase 8-A 28, Phase 8-B 41개 해시 불변 |
| EXP-019 트리 파일 해시 | 작업 전후 비교, 기존 파일 변경 없음 (신규 파일만 추가) |

## 2. 무엇을 공개하는가

- 공개 후보: 신규 소스와 테스트, 프로토콜, 단계별 요약 결과와 그림, 최종 보고서와 명세, 재현 가이드. 약 6.4 MB, 최대 단일 파일 916,708 B. 정확한 목록, 해시, 합계는 `release-file-inventory.csv`, `release-manifest.json`.
- 제외 7개: `error-cases.csv`(95.7 MB), `environment.json` 2건, 연구 기여 서술 2건(Phase 7, 8-B), 공동 기록·공동 연구 문서 초안 2건. 사유는 `release-excluded-files.csv`와 `publication-safety-audit.md`.
- 원래 저장소 밖이거나 ignore 대상: `results/tmp/`, 비공개 PE 참고 명세, 원본 ENACT 데이터, 가상환경. 규칙은 바꾸지 않았고 삭제·이동한 파일은 없다.
- 개인 경로, 이메일, 자격증명, IP, 비공개 명세 원문 구간, 원본 데이터 복제는 후보에서 검출되지 않았다. 계정 이름 없는 가상환경 위치(`C:/dev/venvs/...`)가 이전 단계 파일 15개에 있고 허용 검출로 기록했다.

## 3. 저장소 문서와 설정 변경

| 파일 | 변경 |
|---|---|
| `README.md` | 연구 현황 문장 2곳에 EXP-019 추가, EXP-019 표 항목 1개, 해석 범위 절 1개. 기존 EXP-001~018 서술은 유지 |
| `docs/experiment-plan.md` | EXP-019 표 항목 1개와 계획 대비 실제 종료 상태 단락 1개 |
| `.gitattributes` | `/experiments/exp019/** -text`, `/results/exp019/** -text` 두 줄. 봉인 해시가 작업 트리 바이트 기준이고 파일이 LF/CRLF 혼재이기 때문. 이 설정이 없으면 이 PC의 `core.autocrlf=true`에서 clone의 바이트가 달라진다 |
| `.gitignore` | `error-cases.csv`의 정확한 경로 한 줄 |

## 4. 두 가지 manifest

기존 `results/exp019/phase*/manifest.json`은 전체 로컬 연구 증거(원시 체크포인트, 공개하지 않는 파일 포함)의 해시이며 수정하지 않았다. 새 `release-manifest.json`은 실제 공개 파일만 담는다. 공개 파일만으로 기존 전체 연구의 무결성을 검사할 수 있다고 주장하지 않는다. Phase 8-B manifest의 41개 중 38개, Phase 7의 32개 중 31개를 공개 파일에서 확인할 수 있다. `release-manifest.json`과 `release-file-inventory.csv`는 자기 자신을 목록에 넣지 않는다.

## 5. 공개 파일 기반 재현성

`public-reproducibility-audit.md`, `public-test-results.json`.

- 공개 스냅샷에서 테스트 모듈 36/37(164개 테스트)이 통과하고, 빈 `results/tmp/` 폴더를 두면 37/37(173개)이 통과한다. 실패 하나는 `exp012.test_phase3b`가 그 폴더가 없어서 나는 오류다.
- 봉인 소스·artifact 검증은 공개 파일만으로 통과한다. EXP-019 모듈 55개 import와 CLI 20개 `--help`도 통과한다.
- 원본 데이터가 필요한 것: 단계별 재실행, 입력 지문 검증. 로컬 체크포인트와 비공개 참고 명세가 필요한 것: 체크포인트 해시 대조, 탐사 히스토그램·최종 그림 재생성(`phase8b_report`).
- 같은 로컬 venv를 썼으므로 깨끗한 새 환경 검증은 아니다.

## 6. 결과 수치의 일관성

README와 문서는 Phase 8-B의 최종 수치를 따른다: 고유 유효 기여 F18 21,213,199, F23 21,220,017, 평균 탐사 1.099(p99 3, p99.9 5, 최대 31), 최대 활성 entry 2,638(한도 3,072), 유한 색인 A 90조건(개발 36 + 보류 사후 54), 네 구성 peak 51,320 / 51,392 / 53,880 / 53,952 B, F18/B0 확장 논리 DRAM A 319.9 MB, B 393.9 MB, C 1,477.2 MB(A가 B보다 18.77%, C보다 78.34% 작음), 조건부 nominal prepared A 1.19~1.27 s, C 2.58~2.89 s, B 3.92~4.22 s, CPU FP64 prepared 실측 1.230 s. "약 1.9억 lookup"은 같은 스트림의 반복 집계라는 Phase 8-B 정정(R09)에 따라 고유 기여 수로 쓰지 않았다. C4는 BLOCKED, 실제 FPGA·BRAM·전력은 미측정이라는 한계를 유지했다.

## 7. 판정

`acceptance.csv`. 1~13번과 20번은 커밋 전에 판정했다. 14~19번(스테이징, 브랜치, 커밋, main 보존, push 미수행)은 Git 상태로만 확인할 수 있어 커밋 후 로컬 기록과 최종 보고에 있다. Phase 8-B의 PARTIAL(기여 서술의 공식 검토 기록 없음)은 바꾸지 않았다.

## 8. 파일

`summary.md`, `publication-safety-audit.md`, `public-reproducibility-audit.md`, `public-test-results.json`, `release-file-inventory.csv`, `release-excluded-files.csv`, `release-manifest.json`, `acceptance.csv`, `handoff.md`. 신규 코드는 `experiments/exp019/phase9a_release.py`다. 기존 계산·제어·모델 코드와 이전 단계 결과는 수정하지 않았다.
