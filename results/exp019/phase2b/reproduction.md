# EXP-019 Phase 2-B 재현

저장소 루트에서 실행한다. 원본 human_colorectal 루트는 로컬에서 지정한다. 기존 결과를 보존하려면 새 경로를 사용한다. 중단한 실행의 체크포인트는 동일 입력·소스·프로토콜에서 재사용한다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$run = "results/tmp/exp019-phase2b/$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m unittest experiments.exp019.test_precision_eval
& $py -B -m experiments.exp019.phase2b --data-root $dataRoot --output "$run/main" --workers 4
& $py -B -m experiments.exp019.phase2b --data-root $dataRoot --output "$run/replay" --workers 2 --patch patch_3_2 --patch patch_1_4 --patch patch_1_1 --fraction 18 --fraction 23
& $py -B -m experiments.exp019.phase2b --data-root $dataRoot --output "$run/boundary" --workers 1 --patch patch_0_5 --patch patch_0_1 --fraction 10 --fraction 11 --fraction 16 --fraction 18
& $py -B -m experiments.exp019.summarize_precision --run "$run/main" --replay "$run/replay" "$run/boundary" --output "$run/summary"
```

FP32는 sorted CSR의 FP32 희소곱이다. 정밀도 스윕의 지표는 FP64로 계산한다. 평균 절대 오차의 분모는 전체 행렬 위치이고, 상대 L1의 분모는 FP64 reference 절대 합이다. C2 0/0은 0이고 분모만 0이면 실패다. C3는 소실된 FP64 값의 최대 크기다. 순차 PE 실행 결과는 이전 Phase 2-A에 있으며 이번 단계에서는 정밀도 집계에 희소곱을 사용한다.
