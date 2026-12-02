# EXP-013 GitHub 재현 안내

저장소 루트에서 검증된 Windows Python 3.11.9 환경을 `$python`으로 지정한다. [의존성](../../../experiments/exp010/requirements.txt)과 실험 환경·버전은 [최종 감사](../final/final-audit.json)의 원본 manifest 참조에 있다.

## 증거 보존 범위

[증거 manifest](evidence-manifest.json)는 원래 저장소 상대 경로, ZIP 내부 보존 위치, 바이트 수, SHA-256과 용도를 기록한다. `evidence.zip`은 감사된 Phase 1~6 JSON **202개 전부**, 원본 참조에 필요한 EXP-012 worker provenance, Phase 7 대표 replay·요약·프로파일 및 실패·재개 로그를 포함한다. 기존 원본 바이트와 기록 해시를 그대로 보존한다. 일부 로그에는 사용자명 없는 Windows 작업 경로가 남아 있다. 원본 H5·패치 CSV·NPZ·CSR 배열·가상환경·일반 임시 산출물은 묶음 밖에 있다.

복원 도구는 ZIP과 각 항목의 해시, 202개 전체의 포함 여부를 확인한다. 기존 증거의 바이트가 다르면 실패하며, 누락 파일만 원래 `results/tmp/` 상대 위치에 쓴다. 네 레거시 소스의 과거 혼합 줄바꿈은 일반 Git 체크아웃으로 재현할 수 없어, 기록된 LF 정규화 해시를 먼저 확인한 뒤 파일별 CRLF 한 줄을 복원해 과거 작업 트리 SHA-256을 재검증한다. Git blob과 소스 텍스트 내용은 보존된다. Phase 3 검증 필드 복원과 Phase 4/7 실패·재개는 같은 증거로 검증한다.

## A. ENACT 데이터 없이 감사·테스트·그림 재생성

실제 커밋의 새 체크아웃에서 다음 명령을 실행한다. 감사 결과는 새 경로에 쓴다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
& $python -B -m experiments.exp013.reproducibility verify-blobs --tree HEAD
& $python -B -m experiments.exp013.reproducibility verify-evidence
& $python -B -m experiments.exp013.reproducibility restore
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v
$new = 'results/tmp/exp013-no-data-audit'
& $python -B -m experiments.exp013.phase7_report --replay results/tmp/exp013-phase7/replays-resumed --output $new
& $python -B -m experiments.exp013.phase7_figures --final $new
```

`condition-manifest.csv`, `context-summary.csv`, `prediction-audit.csv`와 SVG 3개를 [보관본](../final/)과 비교한다. 새 감사 JSON에는 실행 시점의 소스 inventory가 추가될 수 있다. 검증 수치·조건별 결과·역사적 해시는 그대로 대조한다.

## B. ENACT 데이터가 필요한 실제 재실행

A의 복원을 먼저 완료한다. EXP-011에서 검증한 로컬 `human_colorectal` H5와 패치 입력 디렉터리를 `$dataRoot`에 지정한다. 실제 로더가 EXP-011 manifest의 입력 지문과 대조한다. 모델 재실행은 별도 경로를 사용한다.

```powershell
& $python -B -m experiments.exp013.phase6 --data-root $dataRoot --output results/tmp/exp013-phase6-new
& $python -B -m experiments.exp013.phase6_report --raw results/tmp/exp013-phase6-new --output results/tmp/exp013-phase6-report-new
& $python -B -m experiments.exp013.phase7 --data-root $dataRoot --output results/tmp/exp013-phase7/replays-new
& $python -B -m experiments.exp013.phase7_report --replay results/tmp/exp013-phase7/replays-new --output results/tmp/exp013-phase7-audit-new
```

고정 평가 설정과 기존 결과는 그대로 읽는다. 실행 시간과 RSS는 새 관측값이다. Phase 7의 결정적 항목과 제외 사유를 이전 기록과 비교한다.

## Git blob SHA-256

[GIT-BLOB-SHA256SUMS.txt](GIT-BLOB-SHA256SUMS.txt)는 기준 HEAD `21545031ba896d3aba25edb445950bf12387db37` 대비 후보 트리에서 추가·변경된 파일의 **blob 내용 bytes**를 SHA-256으로 해싱한다. 자기 자신만 제외하며 Git object ID를 기록값으로 사용하지 않는다. 원래의 [로컬 SHA 목록](../final/SHA256SUMS.txt)은 Phase 7 시점의 작업 트리 스냅숏으로 보존했다. 이후 상태 문서 편집 및 Git 필터가 반영된 후보는 새 목록으로 확인한다.

생성과 검증에 `--tree index`를 전달하면 현재 환경이 가리키는 index를 읽는다. 임시 Git 디렉터리 또는 index에 기준 트리를 읽고 후보만 올린 상태에서 `write-blobs --tree index`를 실행한 뒤, 생성된 목록을 그 임시 index에 추가하고 `verify-blobs --tree index`로 확인한다. 생성기는 기존 목록을 덮어쓰지 않는다. 커밋 후에는 `verify-blobs --tree HEAD`로 실제 커밋 내용을 검증한다.

EXP-013 원본은 `-text`로 보존했다. 과거 작업 트리 해시를 전제로 하는 의존성의 체크아웃 줄바꿈은 경로별로 명시했다. 기존 EXP-010~012의 Git blob 내용은 보존된다. 루트 상태 문서는 Git 필터를 적용한 실제 blob을 별도로 해싱한다.
