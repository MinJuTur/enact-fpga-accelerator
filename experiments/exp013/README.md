# EXP-013 — Memory-Constrained Adaptive Cell Grouping

Phase 1에서 실험 명세, 평가 패치 선정 및 EXP-012 baseline 재검증을 완료했다. 후보 그룹 스케줄러 구현과 개발·평가 패치 비교는 후속 단계에 수행한다. [연구 계획](../../docs/experiment-plan.md)

## 연구 질문과 통제 조건

같은 총 온칩 메모리와 같은 canonical CSR을 요구할 때, 공유 bin을 같은 그룹에서 처리해 줄인 X 읽기가 추가 spill, 제어, 주소 관리 및 출력 재정렬을 상쇄하는지 검증한다. 주 지표는 패치·예산별 `baseline kernel DRAM bytes − candidate kernel DRAM bytes`이며, 절감률의 분모는 같은 패치·예산·산술 모드의 baseline이다. 예상 절감이 양수이고 메모리 제약을 만족할 때 그룹화를 적용하는 정책을 평가한다.

- EXP-011 Assignment C와 동일한 bin·cell ID, 원본 feature 위치 및 Full 18,085 feature를 사용한다. `intersects` 기반 연결, 단일 연결의 weight 1, 공유 연결의 교차 면적 가중치와 면적 0 경계 연결을 보존한다. 그룹화는 연결의 순서만 변경하며 last 표시는 새 순서에서 다시 계산한다.
- count u16, packed X(u32 feature 위치 + u16 count, 6 B/entry), linked X, early finish를 공통 적용한다. EXP-012의 F18/I11을 후보 산술로 사용한다. 주 예산은 총 64·512 KiB이며, 예산에 따른 손익이나 실행 가능성이 달라지면 128·256 KiB를 추가한다.
- 기준은 **B3 Ordered direct Cell-cached**다. EXP-012의 1,600 B reserve와 usable memory의 25% X 캐시를 기본으로 재현한다. 그룹 후보는 그룹 제어와 동시 resident row에 필요한 공간을 동일 총예산 안에서 할당한다. 캐시/누적 분할 변경 시 분할 자체의 효과를 확인할 수 있도록 같은 분할을 적용한 Cell-cached 대조 결과를 함께 기록한다.
- [EXP-012 설계 근거](../../results/exp012/exp013-design-conditions.md)에서 patch_3_2의 64 KiB 입력 차이는 2,979,490 B(4.78%)였다. 이는 Temp row와 Ordered direct 사이의 X payload·pointer 읽기 차이로, 그룹화가 쓸 수 있는 비용 규모의 참고치다.

## 비교군과 스케줄

| 비교군 | 후보 생성과 실행 순서 |
| --- | --- |
| Row | EXP-012의 공간 row 순서 |
| Tile | EXP-012의 tile16/32/64. 개발 단계에서 주 비교 tile을 고정하고 나머지 결과는 민감도로 기록 |
| Cell-cached | EXP-012의 cell ordinal 순서와 X LRU 캐시. 필수 baseline은 Ordered direct이며 Temp 경로는 출력 비용 대조에 사용 |
| Fixed-size grouping | canonical cell ordinal의 연속 구간을 2/4/8/16개씩 묶고 마지막 잔여 구간도 처리 |
| Spatial-aware | 패치 내 cell 좌표로 가까운 cell을 우선 묶고 동일 점수는 ordinal로 해결 |
| Shared-bin-count | 현재 그룹과 공통인 linked bin 개수를 기준으로 cell 추가 |
| Shared-byte-aware | 공통 bin의 packed payload와 실제 재사용 가능한 pointer read 바이트를 기준으로 cell 추가 |
| Adaptive cost-aware | 실행 전 추정한 전체 kernel 순이득과 총 capacity로 후보 및 B3 fallback을 결정 |

그룹 안에서 bin별 linked X를 읽고 해당 그룹의 연결에 배분한다. 그룹 밖에서도 연결되는 bin은 다음 그룹의 실제 cache hit/miss에 따라 계상한다. bin과 cell 동률은 각각 canonical bin 순서와 cell ordinal로 결정한다. 후보 탐색 폭, 그룹 상한, 공간 거리 방식과 메모리 분할 후보는 개발 패치에서만 정하고 평가 전에 고정한다.

## 온칩 예산과 출력

- cache의 데이터·태그·교체 상태, active accumulator와 row descriptor, bin staging, output FIFO, reserve, group descriptor/address map/last 상태 및 출력 재정렬 버퍼를 포함한다. 항목의 최대값과 동시 합계 peak를 기록한다. 예산을 넘는 그룹은 더 작게 나누거나 명시적 spill/reload가 있는 배치를 사용하고, 실행할 수 없는 조건은 infeasible로 남긴다. 단일 bin·cell 초과의 기존 streaming/infeasible 조건도 유지한다.
- Ordered direct는 EXP-012의 비감소 cell ordinal 및 last 조건을 그대로 적용한다. 연속 ordinal 그룹도 bin 중심의 interleave 때문에 해당 조건을 위반할 수 있다. 내부 그룹 스케줄은 기본적으로 temp row + canonical CSR 조립으로 비교한다. 별도 reorder buffer를 갖춘 스트리밍 출력을 검토할 때는 새 출력 경로로 비용을 검증한다.
- Temp 경로는 완료 row를 ordinal·길이·주소 정보와 함께 임시 기록하고 canonical ordinal 순서로 다시 읽는다. 디렉터리 읽기·쓰기, 임시 row의 읽기·쓰기, row pointer 구성, 최종 index/value 쓰기, 정렬·주소 상태와 추가 버퍼를 센다. 빈 셀 row의 pointer와 feature index 정렬도 검증한다. 순서가 다른 결과를 CPU에서 재정렬하는 대안은 CPU 비용과 전송되는 레이아웃을 별도 시나리오로 명시한다.

## 트래픽과 선택 규칙

| 경계 | 계상 항목 |
| --- | --- |
| Kernel DRAM | X payload/pointer, edge·group schedule/control read, 주소 및 인덱스 read/write, partial spill/reload payload·metadata, 임시 및 최종 CSR I/O |
| PCIe | H2D X·스케줄·디렉터리·헤더, D2H 결과와 동반 metadata |
| DMA DRAM | 입력 preload write 및 결과 readback을 별도 집계 |
| Host | 준비, 후보 생성, 비용 예측, 검증 시간과 RSS |

후보별 레코드 폭, 배치 위치, lifetime, 정렬 및 접근 횟수를 명세하고 payload와 metadata를 분리한다. 결과는 논리 바이트 모델이며 물리 DRAM transaction, FPGA 실행 시간·전력을 추정하려면 추가 검증이 필요하다.

실용 정책은 실행 전에 알 수 있는 cell–bin incidence, X row 길이·포인터, cache 분할, row support 크기 상계(각 입력 row nnz 합을 feature 수로 제한), 예상 live row 수와 포맷별 비용을 사용한다. B3의 X 재읽기는 기존 cell 순서와 row 크기로 추정하고, 후보 X는 그룹 중복과 cache 분할을 반영한다. 예상 partial 비용은 live row 상계와 할당량을 비교해 spill/reload 횟수와 row 폭으로 환산한다. 출력은 예상 row 크기 상계와 선택한 출력 경로로 비용을 계산한다. Support 상계를 구성하는 데 필요한 CPU 시간·메모리도 기록한다.

`predicted_gain = estimated_B3_kernel_bytes − estimated_candidate_kernel_bytes`가 양수이며 메모리 할당으로 실행 가능성이 보장되는 후보 중 가장 큰 이득을 선택한다. 비용 추정이나 예산 충족을 확인할 수 없거나 이득이 0 이하이면 해당 패치·예산에서 B3를 선택한다. 동률은 출력 비용이 더 작은 후보, 작은 그룹 상한, 고정 후보 등록 순으로 해결한다. 개발 단계에서 근사 오차를 비교해 추정 및 보수 마진을 정하고 평가 전에 고정한다.

Oracle은 실행 후 기록된 실제 모델 ledger를 사용해 실행 가능하고 검증 통과한 비교군 중 최소 kernel DRAM 후보를 고르는 참고값이다. 실용 정책은 같은 패치의 후보 실행 결과나 CSR oracle을 읽기 전에 결정을 기록한다. 평가에서는 결정, fallback 사유, 예상·관측 순이득 차이, B3보다 나빠진 조건과 oracle 대비 차이를 보고한다.

## 패치 선정

- 개발은 `patch_3_2`, `patch_3_5`, `patch_5_5`, `patch_1_2`다.
- 평가는 `patch_6_0`, `patch_4_5`, `patch_5_0`, `patch_1_3` 및 추가 저공유율 패치 `patch_2_4`다. `patch_6_0`은 60-cell 소형 사례다.
- EXP-011 CSV에서 42개 고유 Full 행을 `shared_bin_fraction_linked`, patch ID 오름차순으로 정렬했다. 하위 14개 순서가 EXP-011 selection의 low 구간과 일치했다. 개발·평가·known 패치를 제외하고 `cells >= 5000`, `contributions >= 1000000`을 모두 만족하는 첫 행은 `patch_2_4`다. 세포 5,332개, full contribution 1,079,132개, 공유율 5.80797%다. 근거와 입력 해시는 [EXP-013 selection.json](selection.json)에 고정했다.

## 검증 및 Phase 2 구현 계획

1. `workload.py`의 Assignment C loader와 `Schedule`, `formats.py`의 `Layout`·`Capacity`, `ledger.py`의 `Ledger`를 재사용한다. `whole_cell.py`는 기준 순서, LRU·spill·출력 동작의 참조로 쓰고 `phase4.py`의 profile 및 `phase7.py`의 결과 대조를 활용한다. 기존 모델의 단일 edge 발행을 그룹 공유 읽기처럼 해석하지 않는다.
2. EXP-013에서 그룹 후보 생성, 그룹별 bin fan-out 실행, 추가 descriptor/address/capacity 계상, 출력 경로 I/O 및 비용 예측 모듈을 추가한다. 각 입력 edge가 한 번만 발행되는지, 빈 row, zero weight와 q=0, 경계 접촉, early finish, exact fit, 초과·spill, 순서 위반에서 결과와 ledger가 보존되는지 소형 fixture로 검증한다.
3. Support에서 canonical CSR 구조 및 EXP-011 float64 support를 대조한다. 이후 최종 채택 후보와 대응 baseline을 실제 F18 값으로 실행한다. EXP-012 Layout의 양자화·unity bypass·포화와 sticky overflow 규칙을 후보 계약으로 사용한다. `validation.py`의 독립 기준을 재사용하되 그룹 스케줄 누락까지 감지하도록 원래 geometry edge 집합과 독립 canonical 순서를 기준으로 만든 결과와 CSR indptr, indices, 정수 value, overflow flag를 전부 비교한다. Support 해시는 행 포인터와 feature 인덱스만 검증한다.
4. 개발 패치 검증 후 예측 규칙을 고정하고 평가 패치를 한 번도 튜닝에 사용하지 않은 상태에서 평가한다. 입력 fingerprint, Git SHA/working tree, 실행 명령, 버전과 스레드 설정, 시간·RSS, ledger, capacity 및 검증 결과를 저장한다. 차이가 나면 실패 조건과 비용 항목을 분석한다.

## Phase 1 재현 명령

저장소 루트에서 검증된 Python 3.11.9의 실행 파일을 `$python`에, 원본 루트를 `$dataRoot`에, 새 로컬 출력 경로를 `$out`에 지정한다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest $modules experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp012.phase7 --data-root $dataRoot --previous-root results/tmp --output $out --batch direct-32
```

Phase 7은 보존된 Phase 4 case 015와 배치 input audit를 읽는다. 해당 로컬 디렉터리가 없는 경우 `results/exp012/evidence/phase4`의 저장 기록을 별도 replay 루트 아래 `exp012-phase4-38ef0939`로 복사하고 그 상위 경로를 `--previous-root`에 전달한다. 비교 범위는 설정, 입력과 스케줄 해시, 입력 감사, ledger 전체, capacity 및 CSR support다.

## Phase 1 결과

실행 당시 `exp/013-adaptive-grouping`의 clean HEAD는 원격 main `21545031ba896d3aba25edb445950bf12387db37`이었다. 원격 main ref를 fetch하고 해당 커밋에서 실험 브랜치를 만들었다. 기존 Python 3.11.9 x64 환경을 사용했다. OS 빌드는 10.0.26200, CPU는 Intel Family 6 Model 186(12 cores, 16 logical CPUs), RAM은 33,898,283,008 B다. OMP·OpenBLAS·MKL의 스레드 환경 변수와 Phase 7 threadpool limit는 1이었다. NumPy 1.26.4, SciPy 1.13.1, pandas 2.2.2, Shapely 2.0.5, GeoPandas 1.0.1, h5py 3.11.0, AnnData 0.10.8, psutil 7.2.2, threadpoolctl 3.6.0을 확인했다.

- EXP-012 32개와 EXP-010/011 회귀 9개, 총 41개 테스트가 모두 통과했다. 최종 재확인은 1.479초였다. Assignment fixture에서 AnnData의 중복 observation 이름 경고가 있었다. 초기 unittest discovery는 namespace package 구조에서 시작 디렉터리를 import하지 못해, 파일 이름에서 테스트 모듈 경로를 만들어 명시적으로 실행했다.
- `patch_3_2` Full B3 Ordered direct Cell-cached, 64 KiB, F18 support에서 `direct-32 PASS 1`을 확인했다. Phase 4 case 015와 저장소의 Phase 7 direct-32 양쪽에서 설정, 입력 감사·해시, 스케줄 permutation/last 해시, 전체 ledger, capacity, 최종 CSR indptr·indices 해시가 일치했다. Support nnz는 3,837,945, 구조 불일치는 0이다.
- Kernel DRAM은 **62,333,446 B**다. X payload 26,404,938 B, X pointer 2,714,416 B, schedule 및 header 2,036,860 B, index init/read 378,880 B, 최종 CSR 30,798,352 B이며 partial spill/reload는 0건이다. PCIe H2D는 27,549,540 B, D2H는 30,798,352 B다. DMA DRAM preload와 readback은 각각 같은 바이트로 독립 계상했다.
- 65,536 B 중 캐시 15,984 B, 누적 47,952 B, reserve 1,600 B를 할당했다. 실제 모델의 동시 점유 peak는 30,247 B였다. 캐시 및 누적 항목의 개별 peak는 각각 15,984 B, 13,990 B였다. 이 기준은 partial 트래픽이 0이므로 그룹화는 추가 partial 또는 출력 비용을 X 읽기 절감으로 상쇄해야 한다.
- Host wall time은 51.174초, 그중 simulation은 18.187초였다. 50 ms 간격으로 샘플링한 최대 RSS는 입력 로딩 단계의 1,692,336,128 B(약 1.58 GiB)였으며 simulation 단계 peak는 344,391,680 B였다.

새 기록은 로컬 `results/tmp/exp013-phase1-5b563175/`에 있다. `comparison.json`과 `case-direct-32.json`에 비교 결과와 상세 ledger·해시, `input-audit.json`에 입력 감사, `execution-profile.json`에 단계별 시간·RSS, `metadata.json`에 실행 환경과 소스 해시가 있다.
