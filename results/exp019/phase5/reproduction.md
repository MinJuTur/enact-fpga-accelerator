# EXP-019 Phase 5 재현 명령

저장소 루트에서 기존 Python 3.11.9를 사용한다. 공통 입력 경로를 CLI로 전달하고 결과는 새 디렉터리에 기록한다. 기존 Phase 2-B 정수 지문과 Phase 4 체크포인트를 유지한다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$run = "results/tmp/exp019-phase5/run-$(Get-Date -Format yyyyMMdd-HHmmss)"

$modules = Get-ChildItem experiments -Directory | ForEach-Object {
    $experiment = $_.Name
    Get-ChildItem $_.FullName -Filter 'test*.py' | ForEach-Object {
        'experiments.' + $experiment + '.' + $_.BaseName
    }
}
& $py -B -m unittest -q @modules
if ($LASTEXITCODE -ne 0) { throw '회귀 테스트 실패' }
& $py -B -m experiments.exp019.phase5 --data-root $dataRoot --output "$run/main" --workers 4
if ($LASTEXITCODE -ne 0) { throw '개발군 실행 중단' }
& $py -B -m experiments.exp019.phase5 --data-root $dataRoot --output "$run/replay" --workers 1 --representative
if ($LASTEXITCODE -ne 0) { throw '대표 재실행 중단' }
& $py -B -m experiments.exp019.benchmark_interfaces --data-root $dataRoot --main "$run/main" --output "$run/host"
if ($LASTEXITCODE -ne 0) { throw 'Host·CPU 실측 중단' }
& $py -B -m experiments.exp019.summarize_development --main "$run/main" --replay "$run/replay" --benchmark "$run/host" --output "$run/report"
if ($LASTEXITCODE -ne 0) { throw '집계 실패' }
& $py -B -m experiments.exp019.plot_development "$run/report"
```

동일 소스·프로토콜·입력의 동일 디렉터리로 실행하면 완료된 조건을 사용한다. Python 예외로 중단된 첫 시도는 `main/`으로 보존했다. 첫 시도의 독립 검증기 overflow 배열은 Python list였다. 합계 API를 고쳐 `development-v2/`에서 다시 시작했다. 프로젝트 밖 파일은 읽기만 한다.

실제 실행에서는 `patch_1_2` 및 `patch_5_5`의 C 후반 조건을 동일 체크포인트 실행 계층으로 병렬 보완했다. 아래 보조 명령은 두 패치 각각에 적용한다. Source, 프로토콜, 데이터 SHA를 모체 manifest와 비교하고, 별도 경로에 완료를 기록한 뒤 모체에 원자적으로 연결한다.

```powershell
& $py -B -m experiments.exp019.phase5_shard --data-root $dataRoot --main "$run/main" --output "$run/shard-C-patch_5_5" --patch patch_5_5 --policy C
```

실측은 serial Host 및 CPU 구간이다. Raw 장치 비교는 별도 측정한 원본 준비 중앙값을 prepared 구간에 합성한 모델이다. 검증기의 실제 순차 kernel 시간은 소프트웨어 검증 비용으로 별도 남긴다.
