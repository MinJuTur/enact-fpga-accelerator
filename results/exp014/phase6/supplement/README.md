# EXP-014 Phase 6-B — 최종 감사 보완

기존 [Phase 6 감사](../README.md)의 547행 manifest, 190행 소스 감사, 대표 재현 두 건과 증거 ZIP 62개를 보존했다. 이 보완의 대표 재현은 Phase 4/5의 고유 패킷 94개, 직접 F18 CSR 23개, trace 36개와 경로 B 124행에 합산하지 않는다.

## 추가 대표 재현

| 조건 | C3 실제 패킷 | 경로 B 논리 kernel | 대조 결과 |
| --- | ---: | ---: | --- |
| `patch_2_4`, F18, 64 KiB M0/M1 | 5,416,112 B | 각 13,587,664 B | Phase 5와 packet/직접 CSR 해시, trace, cache events, partition, peak 및 전체 세부 ledger 일치 |
| `patch_1_3`, F18, 512 KiB M1 | 23,792,756 B | 67,756,132 B | 같은 항목 일치. 모델 peak 147,562 B, accumulator peak 16,485 B |
| `patch_2_4`, F23 | 5,416,112 B | 입력 검증 범위 | 기존 bytes·SHA-256, phase packet fields 및 독립 q/flags 대조 통과 |

`patch_2_4`는 저공유율 조건이며 M1에서 M0보다 eviction이 **1회** 늘어났고 kernel 합계는 같았다. `patch_1_3`은 Phase 5의 B0 packed H2D가 가장 큰 평가 패치라 재현 전에 선택했다. 새 실행의 결과 방향을 선택에 이용하지 않았다. 각 조건에서 frozen field 폭으로 복원했고 fallback은 발생하지 않았다. F23에는 kernel 실행을 붙이지 않았다. 두 F18 CSR 모두 원본을 읽지 않는 decoded packet 집계를 독립 oracle과 대조했다. Timing과 RSS의 이전 값 일치는 검증 조건에 포함하지 않았다. [재현 근거와 SHA-256](replay-manifest.json) · [저공유율 재현](patch_2_4-replay.json) · [대형 패치 재현](patch_1_3-replay.json)

## Host timing scope

Phase 4/5 원시 `run.json`의 `Profile.stage`와 표의 세 반복을 대조했다. 합계는 패치별 한 번 관측한 `load_assignment_c + schedule + linked_x + quantization`에 형식별 반복의 `choose + sections + join`을 더한 값이다. 아래 범위는 각 패치의 형식 반복 중앙값을 모은 최소~최대이며 공통 준비를 세 번 측정한 값이 아니다. [원시 stage 재계산](host-stages.csv) · [검산 범위 및 원본 해시](scope-audit.json)

| 구간 | 개발 4패치 | 보류 5패치 | 의미 |
| --- | ---: | ---: | --- |
| 공통 준비 + C3 encode 기록 | 19.89~25.69 s | 16.77~32.45 s | 기존 측정 경계 그대로 |
| `load_assignment_c` 단일 관측 | 19.72~25.10 s | 16.77~31.75 s | 로드·할당·부수 계산이 합쳐진 관측 |
| schedule + linked X + quantization + C3 encode | 0.172~0.587 s | 0.00591~0.704 s | 로더 이후 FPGA 경로의 계측 subtotal |
| C3 `choose + sections + join` | 6.71~35.41 ms | 1.25~37.94 ms | 범위·fallback 검사, 조립 및 bytes 생성 |

- **공통 작업과 로더의 부수 계산.** `load_assignment_c`는 H5 카운트 및 bin/cell CSV와 reference CSV 헤더를 읽고, count를 정규화하며 identity 해시와 reference feature 배열을 만든다. `assign("C", ...)`는 공간 연결·면적 가중치뿐 아니라 weight CSR 생성과 CPU `W @ X`를 실행한다. 로더가 반환하는 것은 counts, bin/cell/weight와 좌표이며 CPU 집계값은 패킷에 사용되지 않는다. 입력 로드와 공간 할당은 CPU와도 공통이지만, 이 스테이지의 값에서 CPU SpMM, reference 준비 및 identity 해시 시간을 정량 분리할 수 없다. [Phase 4/5 스테이지](../../../../experiments/exp014/phase4.py) · [로더](../../../../experiments/exp012/workload.py:77) · [Assignment C](../../../../experiments/exp010/assignment.py:107)
- **추가 host 작업.** B3 순서와 linked X 생성, nearest-even 양자화, 폭 선택 및 C3 인코딩이 합계에 포함된다. 형식별 전처리와 encoding은 `sections`에서 함께 관측된다. 앞 표의 로더 이후 subtotal은 인메모리 작업에 한정한다. 배포 시 필요한 검증이나 전송 준비가 추가될 수 있다.
- **연구용 구간.** 별도 `input_fingerprint`의 H5/CSV SHA, `source_audit`의 입력 서명·EXP-011 검산, 독립 oracle, 공통 구조 validation, source audit와 패킷 SHA, decoded CSR 검증, software decode, 결과 파일 쓰기는 보고 합계에서 제외된다. 로더 내부의 identity 해시는 별도로 차감할 수 없다. `Profile`은 구간 시작 후 RSS 샘플러 스레드를 시작하므로 시작 비용과 실행 중 간섭이 관측시간에 들어갈 수 있다. 종료 시 join과 결과 파일 I/O는 시간 수집 뒤다. Python decode는 FPGA decoder의 latency 입력으로 사용하지 않는다. [타이머 구현](../../../../experiments/exp012/phase4.py)
- **EXP-010 비교 및 다음 측정.** Full Assignment C의 최적화 CPU 기록은 `patch_3_2`에서 CSV 포함 중앙값 89.628 s, 출력 제외 10.896 s, 커널 0.130 s다. EXP-010 worker는 준비된 count 입력에서 load·assignment·SpMM을 측정하고 dense 변환과 CSV 저장을 별도 기록한다. EXP-014의 H5 경로와 출력 경계가 달라 수치를 서로 빼거나 가속률로 해석할 근거가 없다. EXP-015에서는 동일 input·output 조건에서 H5/CSV I/O, counts canonicalization, 공간 연결/면적, 선택적 weight CSR 및 CPU SpMM, 선택적 reference/identity, offload schedule/X/quantization/encode, pinned buffer 및 DMA submit, 출력 복원/저장을 배타적 구간으로 계측해야 한다. 동일 입력에서 warm-up과 반복 전체를 구하고, 감사·프로파일링 유무 및 cache 정책도 명시한다. 현재는 패치별 관측 host 범위와 로더 이후 subtotal, 인코딩 반복을 전달할 수 있다. [EXP-010 기록](../../../exp010/README.md) · [EXP-010 worker](../../../../experiments/exp010/run.py:43)

## 통합 통계, 선택 및 용량

| H2D 합계 | B0 | C3 | C7 | C3 절감 B |
| --- | ---: | ---: | ---: | ---: |
| 개발 | 87,292,506 | 60,032,892 | 57,350,774 | 27,259,614 |
| 보류 | 78,846,156 | 53,998,752 | 51,921,087 | 24,847,404 |
| 전체 | 166,138,662 | 114,031,644 | 109,271,861 | 52,107,018 |

보류 C3 패치 평균/바이트 가중 절감은 **31.24% / 31.51%**, 전체는 **31.13% / 31.36%**다. 전체 C3 kernel 절감은 64 KiB에서 **16.06~16.69%**, 512 KiB에서 **15.96~16.62%**다. 전체 평균/가중은 각각 16.31%/16.21%, 16.22%/16.18%다. 동일 9패치에서 miss-only map 비용 적용 시 C3의 두 예산 통합 범위는 **13.18~15.62%**, 독립 64 B section 요청 민감도는 **10.48~13.81%**다. B0·C3·C7의 패치별 수치, 최소/최대, 평균 및 가중치는 각각 별도 열로 제공한다. H2D는 F18/F23 크기를 대조한 후 패치당 한 번 집계했다. 값은 소프트웨어 모델과 실제 packet sizes이며 DRAM controller의 측정 접근량은 아니다. [집계](aggregate.csv) · [패치/예산/주소별 값](per-condition.csv)

C7의 C3 대비 추가 절감은 **5,176~993,406 B**, 8/16 GB/s의 H2D·preload·kernel 직렬 상한은 **0.001294~0.248352 ms**다. `patch_5_5`의 개발 중앙값은 C7 encode가 C3보다 **0.20 ms 짧았다**. `patch_6_0`과 `patch_4_5`의 보류 반복별 차이는 직렬 상한을 넘나들었다. X2는 `patch_5_5`에서 X1+X3 대비 1,132,813 B의 추가 H2D 절감이 예측됐으며 구현 범위 밖이다. C3는 폭만 좁힌 고정폭 schedule을 유지한다. C7은 run 상태와 가변폭 파싱의 부담이 추가된다. 실제 decoder/중첩 비용을 측정하기 전에는 모든 workload에서 C3가 시간상 우위라고 결론 내릴 수 없다. [C3/C7 조건부 비교](trade-off.csv)

M1은 1,696 B reserve와 64/512 KiB의 cache/accumulator 15,960/47,880 B 및 130,648/391,944 B를 유지한다. 보류 peak **57,482 B / 172,528 B**는 관측 총 peak인 **57,398 B / 172,444 B에 84 B를 더한 보수적 상한**이다. 기존 모델 peak에 포함된 transfer I/O와 별도로 단일 ingress beat, 부분 필드 및 decoded latch의 추가 bound를 적용한다. 합산값은 FPGA에서 관측한 동시 점유가 아니다. [partition 및 peak](capacity.csv)

## 깨끗한 환경의 최종 검증

`experiments.exp012.test_phase3b`의 `test_patch_fingerprints`는 repo 안에서 `TemporaryDirectory(dir=results/tmp)`를 사용한다. 이 디렉터리는 Git 제외 대상이라 새 checkout에 없다. 독립 임시 디렉터리로 변경하면 Phase 5의 무결성 검사가 감사 대상 EXP-012 소스 변경으로 감지한다. 따라서 역사적 테스트와 동결된 검사 코드를 유지하고, 아래와 같이 비어 있는 디렉터리를 생성한 뒤 전체 테스트를 수행한다. 이 준비는 실험 입력 및 serializer에 영향을 주지 않는다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
New-Item -ItemType Directory -Force -Path results/tmp | Out-Null
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_wire experiments.exp014.test_compressed experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase6 --archive results/exp014/phase6/evidence.zip --output results/tmp/exp014-phase6-audit-new
& $python -B -m experiments.exp014.phase6b --output results/tmp/exp014-phase6b-rollup-new
& $python -B -m experiments.exp014.phase6b_replay --data-root $dataRoot --output results/tmp/exp014-phase6b-replay-new
```

$python은 기존 Python 3.11.9 환경, $dataRoot는 원본 ENACT 루트다. 마지막 명령만 원본이 필요하다. 원래 감사 ZIP의 62개 member를 현 커밋에 포함하며 Phase 6-B의 재현 JSON과 원본 SHA-256은 별도 보존한다. 기존 547행 manifest에는 이 조건을 추가하지 않는다. [기존 재현 범위](../README.md) · [원본 증거 manifest](../evidence-manifest.json)
