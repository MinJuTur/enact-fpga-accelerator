# EXP-014 Phase 5 — 보류 평가 실행

[Phase 4 커밋의 고정 프로토콜](evaluation-protocol.json)을 원문 그대로 사용한다. 다섯 패치는 EXP-013에 사용됐고 EXP-014 형식 선정·튜닝에서 보류했다. 동일 인간 대장암 조직의 패치다.

실행 전 보완 범위는 Phase 4 러너의 입력 목록과 검증 경계를 보류 평가에 연결하는 것이다. 다섯 패치 F18의 B0/C3/C7 각각에서 복원 입력으로 CSR을 직접 계산한다. 개발에서 C3를 canonical 동일성으로 검증했던 방식도 이번 평가에는 직접 실행으로 강화한다. 형식, fallback, 예산, 주소 규약, timing과 선정 기준을 변경하지 않는다. 입력 로드와 Assignment C는 기존 프로토콜대로 H5/CSV I/O를 포함한 단일 스테이지다. 인메모리 encode/decode와 결과 I/O는 분리한다. F18의 세 형식은 1회 warm-up 및 3회 측정, F23은 입력 검증 1회다.

정확한 EXP-013 value 보존본은 SHA-256, EXP-013 Phase 6 patch fingerprint와 case 지문, 원래 설정, 실제 입력·스케줄·독립 CSR, 새 접근 trace를 대조한다. 누락 예산은 기존 F18 value 모델을 실행한다. M1은 매 패치·예산에서 전체 value 모델을 새로 실행하며 B0/M1을 동일 분할 대조군으로 사용한다. 정확성이 입증된 canonical 입력에서 실제 packet과 관측 trace를 재계상한다. M1의 독립 96 B state, 100 B 단일 beat I/O bound, I/O/총예산의 보수적 peak를 Phase 4와 같이 확인한다.

주 비교는 B0/M0, C3/M1, C7/M1의 경로 B다. A1/A2와 B0/M1은 별도다. Map probe, packet/section 정렬, 4 KiB block, 별도 16/64 B 랜덤 row overfetch를 같은 가정으로 민감도에 표시한다. Schedule은 단일 순차 범위로 계산하며 record별 padding을 가정하지 않는다. F23 kernel, FPGA timing 및 EXP-015 모델은 범위 밖이다.

패킷·모델·접근 실패는 기록하고 가능한 독립 조건을 계속한다. 분모는 고정 matrix 전체다. 실패한 비교의 바이트 혜택은 집계하지 않는다. Raw 근거는 패치별 `results/tmp/exp014-phase5/<patch>/`에 있으며 요약은 [Phase 5 결과](../../results/exp014/phase5/README.md)에 있다. 기존 결과를 덮어쓰지 않는다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$raw = 'results/tmp/exp014-phase5-new'
& $python -B -m experiments.exp014.phase5 --verify-only
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_wire experiments.exp014.test_compressed experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase5 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp014.phase5_report $raw results/tmp/exp014-phase5-review
```

Windows의 기존 Python 3.11.9 환경과 원본 루트를 `$python`, `$dataRoot`로 지정한다. 검증한 setup으로 재실행하며 Phase 5 output에서 Phase 4 파일을 수정하지 않는다.
