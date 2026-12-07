# Phase 6-B 착수 조건과 재현

조건부 모델 및 전수 정수 정확성의 보류 평가를 시작할 수 있다. Phase 6-B 실행 전에 두 seal, 원본 파일 지문, matrix SHA를 검증한다. C4 필수 응용 선정과 물리 FPGA 성능 확정은 별도 증거가 필요하다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$root = Read-Host '로컬 human_colorectal 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
& $py -B -m experiments.exp019.phase6a --verify --data-root $root --output results/exp019/phase6a
if ($LASTEXITCODE -ne 0) { throw '평가 설정 또는 입력 지문 불일치' }
```

위 명령은 seal 및 파일 해시만 검증한다. 실행기는 matrix의 role과 execution_group을 분리하고, evaluation_protocol.runtime_case로 기존 Phase 5 실행 계층에 전달한다. Host 벤치마크는 Phase 5 CLI의 개발 패치 고정 루프 대신 봉인된 patch 순서에서 기존 반복 함수를 호출하고 B/C 최종 wire SHA를 실제 보류 체크포인트와 대조한다. 각 B/C 결과, 64 KiB gate 및 정확성을 통과한 후 공통 ledger로 8개 시나리오를 실행한다. 실제 포트 기반 패널티를 임의로 넣지 않는다.

Phase 6-A 개발 검증을 별도 경로에서 다시 만들려면 다음 명령을 실행한다. 새 결과 폴더를 사용해 기존 봉인 파일을 보존한다.

```powershell
$run = "results/tmp/exp019-phase6a/recheck-$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m experiments.exp019.phase6a_validation --data-root $root --output "$run/variants" --workers 4
if ($LASTEXITCODE -ne 0) { throw '개발군 검증 실패' }
& $py -B -m experiments.exp019.phase6a_trace --data-root $root --output "$run/trace"
if ($LASTEXITCODE -ne 0) { throw '개발군 주소 검산 실패' }
& $py -B -m experiments.exp019.phase6a --data-root $root --evidence $run --output "$run/report"
```

보류 조건표 잠금 이후 수정을 적용할 때는 기존 protocol과 결과를 보존하고 영향을 받는 짝 전체를 새 지문으로 재실행한다. 용량 및 정확성 실패를 성능 순위와 별도로 표기한다. Phase 6-B의 가장 작은 필수 범위는 주 72조건이며 저장폭 및 분할 조건의 실패·미실행을 각각 기록한다.

[평가 매트릭스](evaluation-matrix.csv) · [선정 규칙](selection-policy.md) · [비용 검산 한계](cost-audit-limitations.md)
