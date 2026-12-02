# EXP-014 최종 재현 안내

EXP-014의 감사 기준 커밋은 `be7c3e177c2af7a7d1ee5024eac1f50f5647e6e1`이다. [고정 프로토콜](../../../experiments/exp014/evaluation-protocol.json), [Phase 6 감사](../phase6/README.md), [Phase 6-B 보완](../phase6/supplement/README.md)을 사용한다. 보존한 62개 원본 근거는 [증거 ZIP](../phase6/evidence.zip)과 [SHA-256 manifest](../phase6/evidence-manifest.json)에 있다. ENACT 원본, packet binary, 대형 중간 산출물은 로컬에 유지한다.

기존 Windows Python 3.11.9 가상환경을 `$python`으로 지정한다. 소스 checkout 뒤 비어 있는 `results/tmp`를 만들어 기존 fixture가 자체 임시 디렉터리를 열 수 있게 한다. 모든 출력 디렉터리는 새 이름이다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
New-Item -ItemType Directory -Force -Path results/tmp | Out-Null
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_wire experiments.exp014.test_compressed experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase6 --archive results/exp014/phase6/evidence.zip --output results/tmp/exp014-final-audit-new
& $python -B -m experiments.exp014.phase6b --output results/tmp/exp014-final-rollups-new
& $python -B -m experiments.exp014.phase7 --output results/tmp/exp014-phase7-new
```

Phase 6의 547행 manifest, 보완 집계 및 최종 [CSV·JSON·SVG](../final/)의 내용을 대조한다. 감사 JSON의 작업 트리 SHA와 source inventory는 checkout 및 실행 범위에 따라 달라질 수 있다. Phase 2 전체 로컬 histogram이 없는 checkout은 compact 요약을 사용한다. Phase 7은 보존 결과에서 문서용 데이터만 생성한다.

ENACT 원본이 필요한 대표 재실행은 `$dataRoot`와 새 경로로 수행한다. Phase 7 자체는 이 데이터가 필요 없다.

```powershell
& $python -B -m experiments.exp014.phase6_replay --data-root $dataRoot --output results/tmp/exp014-dev-replay-new
& $python -B -m experiments.exp014.phase6b_replay --data-root $dataRoot --output results/tmp/exp014-extra-replay-new
& $python -B -m experiments.exp014.phase5 --data-root $dataRoot --output results/tmp/exp014-small-replay-new --patch patch_6_0
```

기존 [대표 재현 해시](../phase6/supplement/replay-manifest.json)와 원래 CSR·packet·ledger에 대조한다. 시간과 RSS는 새 관측으로 기록한다.
