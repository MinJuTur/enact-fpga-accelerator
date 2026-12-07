# EXP-019 Phase 2-A 재현

저장소 루트에서 Python 3.11.9 및 PATH의 MSYS2 g++를 사용한다. 로컬 참고 명세를 유지한다. 원본 경로는 로컬 입력으로만 제공한다. 같은 실행 디렉터리를 사용하면 input/source 및 순열/last 지문이 같은 완료 조건을 재사용한다. 별도 프로세스 재실행에는 새 경로를 지정한다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$run = "results/tmp/exp019-phase2a/$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m unittest experiments.exp019.test_stream
if ($LASTEXITCODE -ne 0) { throw '스트림 단위 검증 실패' }
& $py -B -m experiments.exp019.phase2a --data-root $dataRoot --group f18 --output "$run/main"
if ($LASTEXITCODE -ne 0) { throw 'F18 실행 실패' }
& $py -B -m experiments.exp019.phase2a --data-root $dataRoot --group extensions --output "$run/main"
if ($LASTEXITCODE -ne 0) { throw '추가 진단 실패' }
& $py -B -m experiments.exp019.phase2a --data-root $dataRoot --group replay --output "$run/replay" --replay-from "$run/main"
if ($LASTEXITCODE -ne 0) { throw '대표 재실행 실패' }
```

각 조건 JSON은 파일명에 patch, F, order, I, capacity가 들어간다. CSV는 이 JSON의 동일 이름 필드를 집계한다. capacity 0은 무제한이다. 순서와 last 준비 및 입력 준비는 여러 조건이 공유하므로 조건별 CSV의 이 값들을 합산하면 중복 집계된다. PE 제어와 전수 결과 검증은 각 조건에서 별도로 실행된다.
