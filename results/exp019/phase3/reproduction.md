# EXP-019 Phase 3 재현

저장소 루트에서 Python 3.11.9와 Phase 2-B의 원시 정수 CSR 지문 체크포인트를 사용한다. 원본 자료와 참고 명세는 로컬 경로에서만 사용한다. 과거 장치 서비스 대조는 로컬 EXP-015 Phase 3 보존 CSV를 사용한다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$run = "results/tmp/exp019-phase3/$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m unittest experiments.exp019.test_integration experiments.exp019.test_integrated_wire
if ($LASTEXITCODE -ne 0) { throw '단위 검증 실패' }
& $py -B -m experiments.exp019.phase3 --data-root $dataRoot --output "$run/main"
if ($LASTEXITCODE -ne 0) { throw '통합 검증 실패' }
& $py -B -m experiments.exp019.phase3 --data-root $dataRoot --output "$run/replay" --representative
if ($LASTEXITCODE -ne 0) { throw '대표 재실행 실패' }
& $py -B -m experiments.exp019.summarize_integration --main "$run/main" --replay "$run/replay" --output "$run/summary"
```

실제 Host 준비·post 시간은 개별 실행에 남긴다. 결정적 비교에는 고정 Host 시간으로 기존 이벤트 엔진을 실행하여 wall time 변동의 영향을 제거한다. 대표 범위는 F18/B0/M0, F18/C3/M1, F23/C3/M1 5 B다.
