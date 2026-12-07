# Phase 6-B Codex → Kiro CLI 인수인계 기록

## 중단과 재개

- Codex 작업 중단 사유: 사용량 한도. 사용자가 Codex 작업을 중지했다. 인수 시 `python` 계열 실험 프로세스는 없었다.
- Kiro CLI가 같은 로컬 저장소(main, HEAD `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`, `experiments/exp019/`와 `results/exp019/`는 untracked)에서 재개했다.
- 사용자 보고(85조건 통과, 6조건 실행 중)는 마지막 진행 보고였다. 인수 시점의 디스크는 162/162 PASS, RUNNING 0, 파싱 불가 0이었다. 보고 이후 Codex가 몇 건을 더 끝냈는지의 시각 순서는 확인하지 않았다(체크포인트 mtime 마지막 5:43 PM 이전).

## 작업 주체별 범위

| 범위 | 수행 | 근거 |
|---|---|---|
| 기능 평가 162조건 | Codex | `frozen/main` 162 JSON, 마지막 mtime 5:43 PM (Kiro 실행 18:16 이전) |
| 대표 재실행 7건 | Codex | `frozen/replay` 7 JSON, `reproducibility.json` 7/7 PASS |
| Host/CPU 계측 patch_1_5 | Codex | `host/patch_1_5*.json` mtime 5:48–5:49 PM, Kiro 실행 후 변경 없음 |
| 봉인 및 입력 지문 재검증 | Kiro | 아래 |
| 전체 회귀 162/162 | Kiro 재실행 | `Ran 162 tests ... OK`(2.645 s). Codex 기록 158+4와 동일 |
| Host/CPU 계측 잔여 5패치 | Kiro | patch_2_2, 6_3, 2_1, 6_1, 5_1. 16분 42.8초, 직렬, worker 1 |
| 집계, 그래프, 요약 | Kiro | `summarize_heldout`, `plot_heldout`, 이 폴더의 문서 |

재사용한 기존 체크포인트는 main 162 + replay 7 + host 2(patch_1_5, patch_1_5-stages) + physical-sample + seal + reproducibility다. 부분 실행 또는 손상 체크포인트는 0개다. Kiro가 기능 평가 조건을 신규 실행한 수는 0개다.

## Kiro가 확인한 것

- 평가 프로토콜 SHA-256 `5e7bef30…daff79c`, 소스 manifest `68fea02c…917161c0`, Phase 5 프로토콜 `a1831a49…da00da83d`, PE 참고 명세 `9de1cd9b…1af84`(Git 제외 확인) 일치.
- manifest 소스 118개, 동결 artifact 6개 불일치 0. holdout 순서와 `new_holdout_kernel_runs=0` 확인.
- 원본 H5와 6패치 CSV 입력 지문: `phase6a --verify --data-root`가 두 번(Host 실행 전, 실행기의 preflight) 통과했다. `--verify`는 `verify_seal`만 호출하며 봉인 파일을 쓰지 않는다.
- 162 체크포인트의 현재 SHA-256과 집계표 `checkpoint_sha256` 불일치 0. 모든 해시는 `kiro-takeover-checkpoint-sha256.csv`에 기록했다(185행, `produced_by` 열로 구분).

## 변경과 추가

- 소스 코드 수정: 없음. 봉인된 `phase6b.py` 등을 수정하지 않았다.
- Git 제외 경로에 추가: `results/tmp/exp019-phase6b/kiro-run-host.ps1`(실행 스크립트, 한글 경로 때문에 BOM 포함 UTF-8), `kiro-host-resume.log`, `codex-partial-phase6b-backup/`(Codex가 남긴 부분 집계 34파일 백업), `frozen/host/patch_{2_2,6_3,2_1,6_1,5_1}{,-stages}.json`, `frozen/report/`.
- `results/exp019/phase6b/`: Codex의 부분 집계 CSV(2바이트 빈 파일 포함 다수)를 `summarize_heldout` 출력으로 갱신했다. Codex가 쓴 `environment.json`, `prior-verification.json`, `regression-results.json`, `reproduction.md`는 그대로다. 갱신 전 상태는 위 백업에 있다. 신규: `summary.md`, `handoff.md`, `kiro-takeover.md`, `kiro-takeover-checkpoint-sha256.csv`, 그래프 SVG.
- 한계: `environment.json`은 Codex 시점의 값이며 Kiro 실행 시점의 값으로 다시 쓰지 않았다. Kiro 실행은 Python 3.11.9, 같은 venv, BLAS 1스레드로 했으며 별도 `environment.json`은 만들지 않았다.

## 실행 명령

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = '<로컬 human_colorectal 경로>'   # 소스와 산출물에 기록하지 않음
$env:OMP_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'
$run = 'results/tmp/exp019-phase6b/frozen'
& $py -B -m experiments.exp019.phase6a --verify --data-root $root --output results/exp019/phase6a
& $py -B -m experiments.exp019.heldout_evaluation --data-root $root --output $run
& $py -B -m experiments.exp019.summarize_heldout --run $run --output "$run/report"
& $py -B -m experiments.exp019.plot_heldout "$run/report"
```

Git add, commit, push, reset, clean은 수행하지 않았다.
