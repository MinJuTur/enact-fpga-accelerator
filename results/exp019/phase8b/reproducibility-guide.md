# EXP-019 재현 가이드

모든 명령의 인자는 Phase 8-B에서 각 모듈의 `--help`로 확인했다(`integrity-audit.json`의 `cli`). 단계별 정확한 출력 경로와 세부 옵션은 각 단계의 `reproduction.md` 또는 `handoff.md`가 원본이다. 이번 단계에서 다시 실행한 것은 회귀 173개, 봉인·입력 지문 검증, 원본 데이터 없는 복사본의 단위 테스트, 최종 표·그림 생성뿐이다(`reproducibility-audit.md`).

## 1. 환경

| 항목 | 값 |
|---|---|
| OS | Windows 10 계열 (기록: `phase6b/environment.json`) |
| Python | 3.11.9 (EXP-010 이후 검증된 별도 venv. 기존 `.venv` 3.14.3은 EXP-001~005용) |
| 패키지 (기록된 버전) | numpy 1.26.4, scipy 1.13.1, pandas 2.2.2, shapely 2.0.5, geopandas 1.0.1, anndata 0.10.8, h5py 3.11.0, psutil 7.2.2, threadpoolctl 3.6.0 |
| C++ (Phase 2-A 재실행 계층만) | MSYS2 GCC 14.2.0, C++17, 정적 링크 |
| BLAS 스레드 | `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1` |

`requirements.txt`는 버전을 고정하지 않는다. 위 버전은 실행 기록이며 lock 파일이 아니다.

```powershell
$py = '<검증된 Python 3.11.9 venv>\Scripts\python.exe'
$env:OMP_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'; $env:PYTHONIOENCODING='utf-8'
$root = '<로컬 ENACT_supporting_files\public_data\human_colorectal 경로>'   # 소스·산출물에 기록하지 않는다
```

한글이 들어간 경로를 PowerShell 스크립트 파일로 넘길 때는 BOM 포함 UTF-8로 저장해야 경로가 깨지지 않았다(Phase 6-B, 8-A 경험).

## 2. 데이터 준비

ENACT 논문(doi:10.1093/bioinformatics/btaf094)과 upstream(Sanofi-Public/enact-pipeline)이 제공하는 supporting files의 `public_data/human_colorectal`을 로컬에 둔다. 필요한 파일은 `input_files/filtered_feature_bc_matrix.h5`와 패치별 bins, cells, lookup, reference CSV다. 원본은 읽기 전용으로 쓰고, 경로는 항상 `--data-root`로 넘긴다. 기대 지문: `results/exp019/phase2b/input-fingerprints.json`(42패치), `results/exp019/phase6a/evaluation-protocol.json`의 `input_fingerprints`(보류 6패치). 공개 다운로드가 가능하다는 것과 재배포 권한은 다르다. 원본을 저장소에 넣지 않는다.

## 3. 재현 수준

| 수준 | 필요 자료 | 가능한 것 |
|---|---|---|
| L1 | 공개 코드 `experiments/` + `src/`만 | 단위 테스트 151개(37 모듈 중 34). 합성 fixture(PE, 직렬화, 유한 색인, 강제 spill 경계 등) |
| L1+ | L1 + 공개 요약 결과 `results/exp010~015`, `results/exp019` + 빈 `results/tmp/` 폴더 | 회귀 173개 전체, 봉인 검증(입력 지문 제외), Phase 8-B 표·그림 일부 |
| L2 | L1+ + 승인된 원본 데이터 (`--data-root`) | 각 단계 기능·비용 검증 재실행, 입력 지문 검증 |
| L3 | L2 + `results/tmp/` 원시 체크포인트, 비공개 PE 참고 명세 | 체크포인트 해시 대조, 기존 결과 재사용 감사, 탐사 히스토그램 재집계, PE 참고 명세 지문 확인 |

L1+의 3개 모듈은 결과 파일이 필요하다: `exp012.test_phase3b`(`results/tmp/` 폴더 존재), `exp015.test_phase5`(`results/exp014/phase5/validation.json`), `exp019.test_heldout_evaluation`(`results/exp019/phase6a/evaluation-matrix.csv`). 비공개 PE 참고 명세가 없으면 봉인 검증의 PE 참고 지문 항목(`phase8a_report.integrity`, `phase8b_audit`)이 실패한다. 이 명세는 공개하지 않으므로 공개 자료만으로는 L3 감사를 할 수 없다.

## 4. 단위 테스트와 회귀

```powershell
# 전체 회귀 (37 모듈, 173 tests). phase8a_report와 phase8b_audit가 같은 방식으로 실행한다
& $py -B -m unittest -q (Get-ChildItem experiments -Recurse -Filter 'test*.py' | ForEach-Object { 'experiments.' + $_.Directory.Name + '.' + $_.BaseName })
```

## 5. 단계별 실행 명령

출력 경로는 예시이며 각 단계 문서의 경로를 따른다. 원시 출력은 Git 제외 경로 `results/tmp/`에 둔다.

| 단계 | 명령 | 원본 문서 |
|---|---|---|
| 1-A | `-m experiments.exp019.input_audit --data-root $root --patch {patch_3_2,patch_1_4,patch_1_1} --output <dir>` | `phase1a/handoff.md` |
| 1-B | `-m experiments.exp019.phase1b --data-root $root --output <dir> [--replay-of <dir>] [--publish <dir>]` | `phase1b/handoff.md` |
| 2-A | `-m experiments.exp019.phase2a --data-root $root --output <dir> --group {f18,extensions,replay} [--compiler <g++>] [--replay-from <dir>]` | `phase2a/reproduction.md` |
| 2-B | `-m experiments.exp019.phase2b --data-root $root --output <dir> [--workers N] [--patch P] [--fraction F]` | `phase2b/reproduction.md` |
| 3 | `-m experiments.exp019.phase3 --data-root $root --output <dir> [--representative]` | `phase3/reproduction.md` |
| 4 | `-m experiments.exp019.phase4 --data-root $root --output <dir> [--workers N] [--representative]` | `phase4/reproduction.md` |
| 5 | `-m experiments.exp019.phase5 --data-root $root --output <dir> [--workers N] [--representative]` | `phase5/handoff.md` |
| 6-A 봉인 검증 | `-m experiments.exp019.phase6a --data-root $root --output results/exp019/phase6a --verify` (봉인 파일을 쓰지 않음) | `phase6a/handoff.md` |
| 6-B 보류 평가 | `-m experiments.exp019.heldout_evaluation --data-root $root --output results/tmp/exp019-phase6b/frozen` | `phase6b/reproduction.md`, `kiro-takeover.md` |
| 6-B 집계 | `-m experiments.exp019.summarize_heldout --run results/tmp/exp019-phase6b/frozen --output results/exp019/phase6b`; `-m experiments.exp019.plot_heldout results/exp019/phase6b` | `phase6b/handoff.md` |
| 7 감사 | `-m experiments.exp019.phase7 --output results/exp019/phase7 [--data-root $root] [--skip-regression]` | `phase7/handoff.md` |
| 7-A 개발 | `-m experiments.exp019.phase7a --data-root $root --output results/tmp/exp019-phase7a/dev --workers 4`; 재실행 `--output results/tmp/exp019-phase7a/replay --replay --workers 3` | `phase7a/handoff.md` |
| 7-A cache | `-m experiments.exp019.phase7a_cache_audit --data-root $root --output results/tmp/exp019-phase7a/cache-ablation` | 같음 |
| 7-A 집계 | `-m experiments.exp019.phase7a_report --run results/tmp/exp019-phase7a/dev --replay results/tmp/exp019-phase7a/replay --output results/exp019/phase7a` | 같음 |
| 8-A 보류 | `-m experiments.exp019.phase8a --data-root $root --output results/tmp/exp019-phase8a/main --workers 6`; 재실행 `--output results/tmp/exp019-phase8a/replay --replay --workers 4` | `phase8a/handoff.md` |
| 8-A 집계 | `-m experiments.exp019.phase8a_report --run results/tmp/exp019-phase8a/main --replay results/tmp/exp019-phase8a/replay --output results/exp019/phase8a` | 같음 |
| 8-B 감사 | `-m experiments.exp019.phase8b_audit --data-root $root [--scratch <새 폴더>] [--skip-regression] [--skip-clean-copy]` | 이 폴더 |
| 8-B 표·그림 | `-m experiments.exp019.phase8b_report` | 이 폴더 |

모든 명령 앞에 `& $py -B`를 붙인다.

## 6. 체크포인트 재개와 기존 결과 재사용

- Phase 8-A 실행기는 조건별 체크포인트를 원자적으로 쓰고, 같은 명령을 다시 실행하면 manifest(프로토콜·소스 지문)가 같을 때 완료된 조건을 건너뛴다. 실제로 53/54에서 중단 후 1조건만 재개했다.
- Phase 6-B 실행기는 기존 `frozen/` 체크포인트 162개를 재사용하고 남은 Host/CPU 계측만 수행했다(`kiro-takeover.md`).
- Phase 7-A 실행기의 재개 동작은 이번 단계에서 확인하지 않았다.
- 이미 완료된 실험을 재사용할 때는 결과를 다시 만들지 말고 해시를 대조한다: `phase6b/kiro-takeover-checkpoint-sha256.csv`(170), `phase7/manifest.json`(32), `phase7a/manifest.json`(37), `phase8a/manifest.json`(28), `phase8b/integrity-audit.json`(Phase 8-A 원시 체크포인트 54와 재실행 4).
- 결과 캐시 재사용으로 실행 시간이 왜곡되지 않도록, 시간 비교에는 각 단계의 원래 측정값만 쓴다.

## 7. 대표 재실행과 봉인 검증

- 봉인: `phase6a --verify` 또는 `phase8b_audit --data-root`(봉인 소스 118, artifact 6, 보류 입력 지문 6패치, 개발 4패치 파일 지문).
- 대표 재실행: Phase 6-B 7건, Phase 7-A 3건, Phase 8-A 4건을 별도 프로세스로 실행하고 결정적 필드와 고정 Host timeline 해시를 비교했다(각 단계 `reproducibility.json`). 벽시계 시간은 비교에서 제외한다.

## 8. 예상 출력

| 단계 | 주요 출력 |
|---|---|
| 6-B | `results/exp019/phase6b/primary-results.csv`, `evaluation-matrix-results.csv`, `system-model-results.csv` |
| 7-A | `results/exp019/phase7a/functional-validation.csv`, `gate-evaluation.csv` (G1–G4) |
| 8-A | `results/exp019/phase8a/functional-validation.csv` (54행), `gate-evaluation.csv` (H1–H5), `regression-results.json` |
| 8-B | `integrity-audit.json`, `regression-results.json`, `final-candidate-comparison.csv`, `final-precision-comparison.csv`, `probe-histogram-unique-streams.json`, `figures/fig01~fig14.svg`, 파일 목록 2개 |

문서(`*.md`), `acceptance.csv`, `manifest.json`은 손으로 작성하거나 별도 스크립트로 만들며 집계 모듈이 덮어쓰지 않는다.
