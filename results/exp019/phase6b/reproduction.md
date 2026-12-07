# EXP-019 Phase 6-B 재현

새 실행 폴더를 사용한다. 원본 H5의 로컬 상위 디렉터리를 전달한다. 기존 Phase 2-B 독립 정수 checkpoint와 Phase 6-A 봉인, 이전 EXP 결과는 읽기 전용이다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$run = "results/tmp/exp019-phase6b/run-$(Get-Date -Format yyyyMMdd-HHmmss)"
$mods = Get-ChildItem experiments -Directory | ForEach-Object {
  $experiment = $_.Name
  Get-ChildItem $_.FullName -Filter 'test*.py' | ForEach-Object {
    'experiments.'+$experiment+'.'+$_.BaseName
  }
}
& $py -B -m unittest -q @mods
if ($LASTEXITCODE -ne 0) { throw '회귀 실패' }
& $py -B -m experiments.exp019.phase6a --verify --data-root $root --output results/exp019/phase6a
if ($LASTEXITCODE -ne 0) { throw '봉인 검증 실패' }
& $py -B -m experiments.exp019.phase6b --data-root $root --output $run --workers 6
if ($LASTEXITCODE -ne 0) { throw '보류 기능 평가 중단' }
& $py -B -m experiments.exp019.phase6b --data-root $root --output $run --workers 2 --replay
if ($LASTEXITCODE -ne 0) { throw '대표 재실행 중단' }
& $py -B -m experiments.exp019.heldout_evaluation --data-root $root --output $run
if ($LASTEXITCODE -ne 0) { throw '직렬 Host 및 CPU 계측 중단' }
& $py -B -m experiments.exp019.summarize_heldout --run $run --output "$run/report"
if ($LASTEXITCODE -ne 0) { throw '집계 실패' }
& $py -B -m experiments.exp019.plot_heldout "$run/report"
```

기능 평가 worker는 매트릭스 순서로 제출된 독립 작업을 수락한다. 조건 완료 순서는 소프트웨어 계산량 차이로 달라질 수 있다. 직렬 계측과 이벤트 시뮬레이션은 같은 봉인 패치 순서로 진행한다. 실제 사용한 원시 경로는 `results/tmp/exp019-phase6b/frozen`이다.

같은 실행 폴더로 재개할 경우 평가 프로토콜, 소스 manifest, matrix, 파일 입력 및 실행기 SHA를 먼저 대조한다. 원래 매트릭스는 PLANNED를 유지하고, 평가 상태는 새 조건별 JSON 및 결과 CSV에 저장한다. 모델 민감도는 하나의 기능·이동 장부를 사용한다.
