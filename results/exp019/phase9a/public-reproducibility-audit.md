# Phase 9-A 공개 파일 기반 재현성 감사

공개 예정 파일만으로 무엇을 확인할 수 있는지 실제로 실행해 구분했다. 실행 코드는 `experiments/exp019/phase9a_release.py`(`snapshot`, `index-check`, `links`), 원시 결과는 `public-test-results.json`이다. 새 kernel 실험, Host/CPU 벤치마크, 원본 데이터 재해싱은 하지 않았다.

## 1. 검증 방법

1. **릴리스 스냅샷**: 커밋 전 HEAD의 추적 파일 전체와 공개 후보 파일을 새 폴더(`results/tmp/exp019-phase9a/`, Git 제외)로 복사했다. 제외 자료(`results/tmp/`, 비공개 PE 참고 명세, 원본 데이터, `error-cases.csv`, `environment.json` 2건, 기여 서술·팀 초안 4건)는 넣지 않았다.
2. **조건 A**: 스냅샷 그대로. **조건 B**: 스냅샷에 빈 `results/tmp/` 폴더를 추가(이 폴더는 `.gitignore` 대상이라 새 clone에는 없다).
3. 테스트 모듈 37개를 각각 별도 프로세스로 실행(`python -B -m unittest -q <모듈>`, BLAS 스레드 1).
4. 스테이징 후에는 `git checkout-index`로 인덱스 내용을 새 폴더에 내려받아 clone과 같은 줄바꿈 처리 결과를 만들고 해시 일치와 봉인 검증을 다시 확인했다(결과는 최종 보고).

환경: Windows, Python 3.11.9. 연구 실행에 쓴 같은 venv이므로 **깨끗한 새 환경의 검증이 아니다**. 의존성 누락은 이 방식으로 잡히지 않는다.

## 2. 단위 테스트와 합성 fixture (37개 모듈)

| 조건 | 통과 모듈 | 통과 테스트 |
|---|---:|---:|
| 기존 로컬 회귀 (Phase 8-B) | 37/37 | 173 |
| 공개 스냅샷 A | 36/37 | 164 |
| 공개 스냅샷 B (`results/tmp/` 폴더 있음) | 37/37 | 173 |

조건 A에서 통과하지 못한 모듈은 `experiments.exp012.test_phase3b` 하나(테스트 9개)다. 임시 폴더를 `results/tmp/` 아래에 만들려다 폴더가 없어서 `FileNotFoundError`가 난다. 코드를 바꾸지 않았고, 폴더를 만들면 통과한다. README와 재현 가이드에 `results/tmp/` 생성 안내를 넣었다.

Phase 8-B 감사에서 `experiments/`와 `src/`만으로 34/37 모듈, 151개 테스트였던 것이 공개 결과 파일(`results/exp0xx/`)을 포함하면 36/37, 164개로 늘었다. 이는 보존된 소형 결과를 읽는 테스트(`exp015.test_phase5`, `exp019.test_heldout_evaluation` 등)가 공개 결과 파일에 의존하기 때문이다.

분류 (모듈별 값은 `public-test-results.json`의 `classes`, `results_A`, `results_B`):

| 분류 | 모듈 수 | 비고 |
|---|---:|---|
| 공개 파일만으로 실행 가능 | 36 | 합성 fixture와 공개 결과를 읽는 테스트 포함 |
| `results/tmp/` 폴더 생성 후 실행 가능 | 1 | `exp012.test_phase3b` |
| 원본 ENACT 데이터 필요 | 0 | 단위 테스트는 원본 데이터를 읽지 않는다 |
| 공개하지 않는 로컬 자료 필요 | 0 | |

실행하지 않은 테스트를 통과로 세지 않았다. 테스트를 삭제하거나 약화하지 않았다.

## 3. 테스트가 아닌 검증 명령

| 검증 | 공개 파일만 | 근거 |
|---|---|---|
| 봉인 검증 `verify_seal(results/exp019/phase6a)` (소스 118개, 동결 artifact 6개 해시) | **가능**, 통과 | 스냅샷에서 `seal ok 6` |
| 같은 검증에 입력 지문(`--data-root`) 포함 | 원본 데이터 필요 | 보류 6패치 H5·CSV 재해시 |
| EXP-019 모듈 55개 import | **가능**, 55/55 | `public-test-results.json` |
| 주요 CLI 20개 `--help` | **가능**, 반환 코드 모두 0 | 같음 |
| 단계별 실행 (`phase1b`~`phase8a`) | 원본 데이터 필요 | `--data-root` |
| Phase 6-B 체크포인트 170개·Phase 8-A 원시 54개 해시 대조, `phase8a_report`, `phase8b_audit` | 로컬 체크포인트와 비공개 참고 명세 필요 | `results/tmp/` 원시 결과, `references/` |
| `phase8b_report` (최종 표·그림 재생성) | 공개 파일만으로 실패 | 탐사 히스토그램(그림 10, `probe-histogram-unique-streams.json`)이 Phase 8-A 원시 체크포인트를 읽는다. 공개한 CSV, JSON, SVG가 그 결과다 (`ValueError: max() arg is an empty sequence`) |
| `phase7a_report`, `phase7` 감사 | 로컬 체크포인트 필요 | 위와 같음 |

## 4. 역사적 manifest와 공개 파일의 관계

`results/exp019/phase*/manifest.json`은 전체 로컬 연구 증거의 해시다. 공개하지 않는 파일이 목록에 있고 원시 체크포인트(`results/tmp/`)를 가리키는 항목이 있다. 공개 파일만으로 전체 연구 무결성을 검사할 수 있다고 주장하지 않는다.

| manifest | 목록 | 로컬에서 해시 일치 | 공개 파일에서 확인 가능 |
|---|---:|---:|---:|
| Phase 7 | 32 | 32 | 31 (`contributions.md` 제외) |
| Phase 7-A | 37 | 37 | 37 |
| Phase 8-A | 28 | 28 | 28 |
| Phase 8-B | 41 | 41 | 38 (팀 초안 3건 제외) |

Phase 1-A~6-B manifest는 파일 해시 외에 원시 체크포인트 경로와 실행 지문을 담고 있어 위 방식으로 세지 않았다. 새 배포용 manifest `release-manifest.json`은 실제 공개 파일만 담고 이 manifest들을 수정하지 않는다.

## 5. 제외 파일이 필요한 범위

- `error-cases.csv`: 어떤 코드, 테스트, 그림도 읽지 않는다(`summarize_precision.py`가 쓰기만 함). 정밀도 집계와 그림은 공개한 `precision-sweep.csv`, `precision-summary.csv`로 재현 가능하다.
- `environment.json` 2건: 어떤 코드도 읽지 않는다. 버전은 `results/exp019/phase8b/reproducibility-guide.md`에 있다.
- 팀 초안과 `contributions.md`: 코드와 테스트가 읽지 않는다.
- 비공개 PE 참고 명세: 봉인 검증의 `pe_reference` 지문 항목과 `phase8a_report`/`phase8b_audit`가 읽는다. 공개 환경에서는 이 지문 항목을 검증할 수 없다. 봉인 소스·artifact 검증(`verify_seal`)에는 필요 없다.

## 6. README와 문서 링크

`README.md`, `docs/experiment-plan.md`, `experiments/exp019/README.md`, `results/exp019/phase8b/summary.md`의 상대 링크를 공개 파일 집합에 대해 검사했다(`links` 하위 명령, 제외 파일을 가리키면 끊어진 것으로 센다). 결과:

| 문서 | 끊어진 링크 |
|---|---|
| `README.md` | 0 |
| `docs/experiment-plan.md` | 0 |
| `results/exp019/phase9a/*.md` | 0 |
| `experiments/exp019/README.md` | 0 |
| `results/exp019/phase8b/summary.md`, `final-research-report.md`, `reproducibility-guide.md`, `results/exp019/phase7/summary.md` | 0 |
| `results/exp019/phase2b/summary.md` | 1 (`error-cases.csv`, 제외한 파일) |

이전 단계 문서가 제외한 파일을 가리키는 항목은 `publication-safety-audit.md` 5절에 있다. 그 문서들은 manifest 해시 때문에 수정하지 않았다.

## 7. 최종 요약

공개 파일만으로 **재현 가능한 것**: 단위 테스트와 합성 fixture(173/173, `results/tmp/` 폴더 생성 후), 봉인 소스 해시 검증, 모듈 import, CLI 도움말, 공개한 결과 표·그림의 열람과 해시 대조. **원본 데이터가 필요한 것**: 단계별 실험 재실행, 입력 지문 검증. **로컬 자료가 필요한 것**: 체크포인트 해시 대조, 탐사 히스토그램 재집계, 비공개 참고 명세 지문 확인. 공개 자료만으로 모든 역사적 실험이 즉시 재현된다고 주장하지 않는다.
