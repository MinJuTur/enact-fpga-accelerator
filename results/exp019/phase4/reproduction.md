# EXP-019 Phase 4 재현

저장소 루트에서 기존 Python 3.11.9와 세 스레드 환경변수 1을 사용한다. 이전 Phase 3 원시 조건과 Phase 2-B 원시 정수 CSR 지문을 유지한다. 각 경로는 원본을 읽기 전용으로 연다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$run = "results/tmp/exp019-phase4/$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m unittest experiments.exp019.test_interfaces experiments.exp019.test_interface_diagnostics
if ($LASTEXITCODE -ne 0) { throw '단위 검증 실패' }
& $py -B -m experiments.exp019.phase4 --data-root $dataRoot --output "$run/main" --workers 4
if ($LASTEXITCODE -ne 0) { throw '전체 기능 검증 실패' }
& $py -B -m experiments.exp019.phase4 --data-root $dataRoot --output "$run/replay" --representative
if ($LASTEXITCODE -ne 0) { throw '대표 재실행 실패' }
& $py -B -m experiments.exp019.summarize_interfaces --main "$run/main" --replay "$run/replay" --output "$run/summary"
```

기존 A 6조건은 각 범위의 Phase 3 증거를 재사용한다. A/B/C 실제 대표 조건은 별도 프로세스로 실행하며, 시간 필드를 제외하고 고정 Host 비용 이벤트를 대조한다. 본 실행과 대표 실행에서 강제 spill fixture를 별도로 검증한다.
