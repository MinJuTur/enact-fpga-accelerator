# Phase 8-B 재현성과 무결성 감사 결과

실행: `experiments.exp019.phase8b_audit --data-root <local>` (Windows, Python 3.11.9, BLAS 1스레드, 약 2분). 원시 결과는 `integrity-audit.json`, 회귀는 `regression-results.json`. 기존 결과 파일과 봉인 소스는 읽기만 했다. 이전 실험은 다시 실행하지 않았다.

## 1. 봉인과 원시 결과

| 항목 | 결과 |
|---|---|
| 평가 프로토콜 SHA-256 | `5e7bef306a06b230caf33d5eaaa397f4b86913888a746169541c2ca78daff79c` 일치 |
| 소스 manifest SHA-256 | `68fea02cb7eeeea1610fb551fc9122018871475fa93b0b173620a1ec917161c0` 일치 |
| Phase 5 프로토콜 SHA-256 | `a1831a4941421558ed438a7c3529f88c57ac9c64df0e4785db4a845da00da83d` 일치 |
| PE 참고 명세 SHA-256 | `9de1cd9b73cca98ac340455a903abd3ba1cf44ff45bead65d189b92dca91af84` 일치 (Git 제외) |
| 봉인 소스 / 동결 artifact | 118 / 6, 불일치 0 (`verify_seal`) |
| 보류 입력 지문 (H5 + 6패치 CSV) | `verify_seal(..., data_root)`로 재해시, 일치 |
| 개발 입력 지문 (4패치 CSV 파일 + H5) | Phase 2-B `input-fingerprints.json`과 일치 (4/4) |
| Phase 6-B 체크포인트 (main 162, replay 7, 기타 1) | 170개 해시가 Kiro 인수 기록과 같음 |
| Phase 7 산출물 | 32개 해시 불변 |
| Phase 7-A 산출물 / 소스 / 프로토콜 | 37개 불변 / 8개 불변 / 전체 SHA-256 `e861ac0d6590cf6f4152fcddebc142ec5c74e2442ebeb958b75383d345d4f97f`가 Phase 7-A manifest와 일치 |
| Phase 8-A 산출물 | manifest의 28개 해시 불변. manifest 자체 SHA-256 `ece1476eef0d2d180ad9a00d447a81030eeddb48dfd75950a37a73fe5ff2f51b` |
| Phase 8-A 프로토콜 | `abc2a49c040bf1c1785eae43cbb6fd4480333054d32b0a6fbe446769f322e2ea`가 소스, 공개 사본, manifest, 원시 실행 manifest에서 같음. 실행 manifest가 참조한 Phase 7-A 프로토콜도 전체 SHA-256으로 일치 |
| Phase 8-A 실행 소스 11개 / 신규 소스 6개 | 실행 이후 불변 |
| Phase 8-A 원시 체크포인트 | 54개 모두 PASS, 실패 파일 0. 해시를 `integrity-audit.json`에 새로 기록 |
| Phase 8-A 재실행 체크포인트 | 4개, 해시 기록 |
| Git | main, HEAD `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`, 추적 파일 차이 없음, staged 없음. untracked: `experiments/exp019/`, `results/exp019/` |

## 2. 재사용과 신규 실행 범위

| 단계 | 신규 실행 | 재사용 |
|---|---|---|
| Phase 8-B | 회귀 173, 봉인·입력 지문, 단위 테스트 복사본 실행, 표·그림 생성 | 모든 기능·비용 결과 |
| Phase 8-A | 유한 A 54조건 + 재실행 4 + fixture 5 | Phase 6-B Host/CPU 측정 (packet·출력·CSR 해시가 54조건 모두 같아 재사용), Phase 6-B B/C 결과 |
| Phase 7-A | 유한 A 36조건 + 재실행 3 + cache 진단 | Phase 5 A 기준 기록 |
| Phase 7 | 없음 (재검산만) | Phase 6-B 162 체크포인트 |
| Phase 6-B | Host/CPU 잔여 5패치 (Kiro) | Codex의 162 + 재실행 7 + patch_1_5 Host |

## 3. 회귀

37개 모듈, 173 tests, 모두 통과 (`regression-results.json`). 이번 단계에서 추가한 테스트는 없다(감사·문서 단계).

## 4. 원본 데이터가 없는 복사본의 단위 테스트

`experiments/`와 `src/`만 `results/tmp/exp019-phase8b/clean-copy-src3/`로 복사해 모듈마다 `unittest`를 실행했다. 같은 로컬 venv를 썼으므로 깨끗한 새 환경 검증은 아니다.

| 결과 | 모듈 | tests |
|---|---:|---:|
| 통과 | 34 | 151 |
| 실패 (결과 파일 필요) | 3 | - |

- `exp012.test_phase3b`: `results/tmp/` 폴더가 있어야 한다. 이 폴더는 `.gitignore` 대상이라 새 clone에는 없다. Phase 9에서 README에 `mkdir results/tmp` 안내를 넣거나 테스트가 임시 폴더를 만들게 해야 한다(코드 수정은 이번 단계에서 하지 않음).
- `exp015.test_phase5`: `results/exp014/phase5/validation.json` (이미 추적되는 공개 결과).
- `exp019.test_heldout_evaluation`: `results/exp019/phase6a/evaluation-matrix.csv` (Phase 9 공개 후보).

첫 복사본 시도(`clean-copy/`)는 `src/`를 빠뜨려 대부분 ImportError였다. 이것은 감사 스크립트의 오류였고 `src/` 포함으로 고친 뒤 다시 실행했다. 두 번째 시도(`clean-copy-src/`, `clean-copy-src2/`)는 Windows 콘솔 인코딩 때문에 감사 스크립트가 중단됐고, UTF-8 디코딩으로 고친 세 번째 결과를 사용한다. 실패한 복사본 폴더는 지우지 않았다.

## 5. 탐사 스트림 동일성 (Phase 8-A 요약 정정)

같은 패치·정밀도 조건(F18 3개, F23 6개)의 apply 탐사 히스토그램과 색인 카운터가 12/12 그룹에서 같았다. Phase 8-A 요약의 pooled lookup 수(F18 63.6 M, F23 127.3 M)는 같은 스트림을 3배, 6배 센 값이다. 고유 기여 수는 F18 21,213,199, F23 21,220,017이다(`probe-histogram-unique-streams.json`, 정정 R09). 평균 1.0993, 분위수, 최대 31은 그대로다.

## 6. CLI 확인

19개 모듈의 `--help`가 반환 코드 0으로 실행됐다(`integrity-audit.json`의 `cli`). 재현 가이드의 명령 인자는 이 출력과 맞췄다. `phase8b_report`는 첫 감사 시점에 f-string 문법 오류가 있었고 수정 후 정상 실행했다(최종 감사 재실행에서 확인).

## 7. 공개 준비 점검 요약

`public-file-inventory.csv`(공개 후보)와 `excluded-file-inventory.csv`(제외). 개인 경로·계정 경로·컴퓨터 이름·데이터 폴더 이름·토큰 형식을 문자열 검사했고 값은 기록하지 않았다. 비공개 PE 참고 명세의 40자 이상 줄이 공개 후보 파일에 그대로 들어간 경우도 검사했다(0건). 검토 필요 3건:

| 파일 | 이유 | 권고 |
|---|---|---|
| `results/exp019/phase2b/error-cases.csv` | 95.7 MB 파생 데이터 (cell 단위 오차 사례 744,950행) | 공개 제외. 필요하면 요약표로 대체 |
| `results/exp019/phase5/environment.json`, `phase6b/environment.json` | CPU, RAM, 패키지 버전 기록 | 개인 식별 정보 없음. 공개 가능하나 사용자 확인 |

연구자 이름(장민주)은 계정 이름과 같지만 문서가 의도적으로 인용하므로 검사 대상에서 뺐다.
