# EXP-015: 전체 시스템 성능 모델

## Phase 1 — Host 경로 분리와 동일성 검증

Full 18,085 feature 기준으로 CPU 집계와 FPGA 패킷 준비를 분리한다. 이 단계의 실제 패치 검증 범위는 개발 패치 `patch_3_2` 한 개다. [실험 계획](../../docs/experiment-plan.md) · [EXP-014 인수인계](../../results/exp014/handoff.md)

- `host.prepare_patch()`는 EXP-012의 geometry CSV 읽기 및 count 정규화, `CountSource.read_patch()`의 H5 barcode 매핑, EXP-010 C의 `spatial_edges_c()`를 사용한다. Canonical count CSR, 원래 bin/cell/feature 위치와 좌표, intersects edge 순서 및 FP64 가중치를 갖는 공통 입력을 반환한다. 동일 gene symbol의 서로 다른 feature는 각각 유지한다.
- `host.aggregate_cpu()`는 `aggregate_c()`로 W CSR을 만들고 `aggregate()`로 FP64 SpMM을 수행한 뒤 canonical CSR을 반환한다. 출력의 빈 세포 행과 전체 feature 차원을 유지한다. 기존 `assign()` 및 `load_assignment_c()` 인터페이스를 유지한다.
- `host.encode_fpga()`는 기존 `schedule()`, `wire.prepare_x()`, `wire.prepare_edges()`, `Packet`, `compressed.encode()`로 B3/C3 입력을 만든다. 공통 준비와 FPGA 분기에는 W, CPU 집계, reference 슬라이스, 해시, oracle 및 round trip이 필요하지 않다.

기본 wire는 little-endian 64 B header, u32 linked-bin map, u32 entry offset, 4 B X entry, 12 B fixed edge다. Gene과 offset 폭의 독립 fallback은 기존 encoder가 처리한다. F18 nearest-even, exact/rounded unity, q=0, `last`를 유지한다. 장치 계약은 경로 B의 compact DRAM과 6 B decoded cache entry, M1 및 canonical ordered direct CSR이다. F18/I11의 포화·sticky overflow는 소프트웨어 oracle로 검증한다. PE 인터페이스, 최종 정밀도 및 장치 처리율은 팀 합의 전이다.

## 측정 경계

`timings`를 전달하면 배타 구간을 ns로 얻는다. 공통 구간은 geometry CSV, H5와 barcode 매핑, count 정규화, WKT, STRtree join, 면적·가중치, Workload 검증이다. `CountSource` 안의 H5 read와 barcode 매핑은 한 구간이다. CPU는 W build, SpMM, 추가 CSR 정규화를 분리한다. `aggregate()` 내부의 명시적 0 제거는 SpMM에 포함된다. FPGA 준비는 B3 schedule, linked X, 양자화, encoder 구간으로 나뉜다. 범위 검사와 폭 선택·section pack은 기존 encoder 구간에 포함된다. 하위 시간을 추정 배분하지 않는다.

`validate.py`는 production API 외부에서 파일 fingerprint, 입력·패킷 해시, wire round trip, 독립 wire audit, FP64 및 F18 oracle, CSR 비교를 실행한다. 검증 시간은 Phase 2의 production 시간 집계에서 제외한다.

## 재현

프로젝트 루트에서 기존 Python 3.11.9 가상환경의 python.exe 경로를 지정한다.

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
& $experimentPython -B -m unittest -v experiments.exp015.test_host

$modules = Get-ChildItem experiments -Directory |
    Where-Object Name -Match '^exp01[0-4]$' |
    ForEach-Object {
        $experiment = $_.Name
        Get-ChildItem $_.FullName -Filter 'test_*.py' |
            ForEach-Object { "experiments.$experiment.$($_.BaseName)" }
    }
& $experimentPython -B -m unittest -v @modules
```

합성 테스트와 회귀가 통과한 후 H5와 패치 CSV를 포함한 로컬 `public_data/human_colorectal` 경로를 입력한다.

```powershell
$experimentDataRoot = Read-Host 'human_colorectal 디렉터리의 전체 경로'
$experimentOutput = 'results/tmp/exp015-phase1-patch_3_2-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $experimentPython -B -m experiments.exp015.validate --data-root $experimentDataRoot --output $experimentOutput
```

새 출력 폴더에 소형 `patch_3_2.json`을 작성한다. 원본 데이터나 패킷·CSR 배열은 저장하지 않는다. 검증 기준은 EXP-011/014 입력 지문·ordinal·edge/B3 서명 일치, Assignment C 대비 canonical FP64 CSR 비트 일치, EXP-010 독립 FP64 oracle의 기존 절대 허용오차 `1e-7`, C3 19,045,312 B 및 기존 SHA-256 일치, round trip과 독립 wire audit 통과, F18 CSR 구조·정수값·overflow의 독립 oracle 및 기존 네 해시 일치다. 해시 배열은 indptr `<u8`, indices `<u4`, values `<u8`, overflow `|u1`을 사용한다. 같은 패킷은 64/512 KiB에 공통으로 적용하며 독립 실행 한 건으로 기록한다.

Phase 2는 위 동일성 기준과 기존 EXP-010~014 회귀가 모두 통과하고 결과를 검토한 뒤 시작한다. 시스템 성능 모델, 비동기 시뮬레이션, held-out 실행은 후속 단계 범위다.

## Phase 2A — 대표 패치 Host 시간 측정

EXP-015 A는 EXP-010 Assignment A의 패치 adapter로, 동일 H5 원본과 geometry에서 준비한 canonical counts를 바로 AnnData에 전달한다. 과거 EXP-010 worker의 사전 생성 NPZ 읽기, upstream 전체 ENACT CLI 및 segmentation은 이 경계와 별개다. B는 같은 원본의 H5·CSV 입력에서 Phase 1의 `prepare_patch()`와 `aggregate_cpu()`를 실행한다. FPGA Host는 `prepare_patch()`와 `encode_fpga()` 입력 준비, 그리고 검증된 F18 출력 fixture의 Host 복원을 각각 측정한다.

| 경계 | 측정 내용 |
| --- | --- |
| 준비된 입력의 집계 | B의 `w_build`, `spmm` 및 후속 `canonical_output`을 분리한다. SpMM stage는 기존 CSR 변환과 0 제거를 포함한다. 장치 커널은 미측정이다. |
| Canonical CSR | A/B는 원본 파일 읽기 직전부터 Host CSR이 완성될 때까지의 wall clock. FPGA는 독립적으로 측정한 입력 준비와 출력 복원의 합이다. |
| Dense 및 DataFrame | CSR 이후 dense array 및 DataFrame 생성을 각각 측정한다. EXP-010의 역사적 `assignment_without_output`은 dense 이전이다. |
| CSV 포함 | 원본부터 각 경로를 다시 실행하고 동일 writer 및 `chunksize=256`으로 저장한다. 원래 cell ID를 행 인덱스로 쓰고 feature 순서와 중복 이름을 그대로 유지한다. CSV 종료는 writer의 close까지이며 디스크 fsync는 포함하지 않는다. FPGA의 합계는 Host 비용만 포함한다. |

각 경계의 stage 합과 미귀속 시간을 보존한다. Geometry CSV stage에는 cell ID 계약 검사가 포함되고 H5 stage에는 barcode 매핑과 feature 메타데이터 계약이 포함된다. Encoder는 ordinary Host bytes materialization·복사를 포함한다. Pinned buffer, DMA submit, H2D/D2H, 장치 DRAM 및 kernel은 미측정이다.

F18 fixture의 논리 크기는 EXP-012 출력 장부의 `64 + 8*(cells+1) + 8*nnz`다. Little-endian u64 row pointer, u32 gene, 별도 u32 값 배열을 사용한다. 값 word의 bit 0–28은 정수값, bit 29는 sticky overflow, bit 30–31은 0이다. 64 B 헤더의 필드와 magic은 **Phase 2A 로컬 fixture 규격**이다. 이 바이트 배치 및 시리얼화 시간은 합의된 FPGA 인터페이스나 실측 장치 시간이 아니다. 복원은 `q / 2^18` FP64 expression과 별도 overflow 배열을 생성한다.

사전 검증은 입력 fingerprint, 기존 Assignment C 및 CPU 독립 oracle, C3·F18 oracle과 네 CSR 해시, codec fixture 생성·검증까지 포함한다. 반복 후 CSR/C3 해시와 ordinal을 확인하며 그 시간은 production 구간 밖이다. A/B FP64 비교에는 기존 `ATOL=1e-7`을 적용한다. F18의 FP64 대비 support 및 원소 오차는 별도로 기록한다.

### 실행과 결과

다음은 똑같은 Python과 스레드 설정에서 실행한다. `--csv-repeats 1`은 경계 확인용 관측이다. CSV 성능 비교에는 `--csv-repeats 3` 이상을 사용한다. 기본값 `0`은 canonical CSR만 측정한다. 다른 개발 패치는 `--patch`로 선택할 수 있다.

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$experimentDataRoot = Read-Host 'human_colorectal 디렉터리의 전체 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$experimentOutput = 'results/tmp/exp015-phase2a-patch_3_2-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $experimentPython -B -m unittest -v experiments.exp015.test_host experiments.exp015.test_benchmark
& $experimentPython -B -m experiments.exp015.benchmark --data-root $experimentDataRoot --patch patch_3_2 --repeats 3 --csv-repeats 1 --output $experimentOutput
```

B0/C3 인코딩만 비교할 때는 아래 별도 실행으로 동일한 prepared F18 packet을 사용한다. 인코딩마다 시간 밖에서 기존 패킷 해시를 검증한다.

```powershell
& $experimentPython -B -m experiments.exp015.encode_ablation --data-root $experimentDataRoot --patch patch_3_2 --output "$experimentOutput-encoder"
```

경로마다 warmup 1회 후 세 경로의 순서를 블록별로 회전한다. 같은 프로세스를 재사용하고 H5는 호출마다 다시 연다. 사전 검증 및 warmup으로 OS 캐시는 이미 사용된 상태이며 강제로 초기화하지 않는다. 실제 threadpool 정보와 프로세스 누적 peak working set, 각 실행 전후 RSS를 기록한다. 누적 peak는 경로별 독립 peak로 해석하지 않는다.

- `manifest.json`은 입력 조건, 환경, 소스 지문, 실행 인수와 모델에 넘길 미측정 변수를 기록한다.
- `timings.csv`, `stages.csv`, `summary.csv`는 각각 warmup 포함 경계별 원시값, 배타 stage, warmup을 제외한 중앙값·범위·모표준편차다. 시간 단위는 ns다. 대표 CSV의 파일 크기는 보존하며 대형 CSV 파일은 각 반복 뒤 삭제한다.
- `validation.json`은 Phase 1 근거 및 codec 검증과 반복별 확인 시간을 기록한다. `break-even.json`은 블록별 차이 및 독립 경로 중앙값의 차이를 따로 보존한다. 장치 비용 허용량은 B canonical wall에서 FPGA Host 준비와 후처리 wall을 차감해 계산한다.

대표 `patch_3_2`의 검증된 로컬 실행은 `results/tmp/exp015-phase2a-patch_3_2/`에 있다. Canonical CSR 기준 핵심 3회 중앙값은 A 48.833초, B 24.542초, FPGA Host 준비 24.406초 및 출력 처리 0.04184초다. B에서 FPGA Host 두 비용을 뺀 중앙값 기준 허용량은 0.09423초이며, 블록별 차이는 +0.48934초, −0.44086초, +2.52102초였다. 같은 패치에서 양방향 차이가 관측되어 동기 오프로딩의 속도 이득은 확인되지 않았다. CSV는 경로별 1회 경계를 확인했다. 다른 개발 패치와 장치 모델은 후속 단계에서 다룬다.

## Phase 2B — 개발 패치 비교 및 Phase 3 입력

사전 고정 개발 패치 네 개를 단일 스레드에서 순차 실행한다. 전체 경로는 A/B 및 FPGA Host를 블록별로 회전하며 경로별 warmup 1회와 핵심 3회를 수행한다. 공통 prepared input 시나리오는 패치마다 한 번 준비한 동일 객체를 두 경로에 전달하고 warmup 뒤 5개 블록을 측정한다. 블록별 순서는 CPU→FPGA 준비→FPGA 출력 처리와 FPGA 준비→FPGA 출력 처리→CPU를 번갈아 사용한다. W, 스케줄, linked X, 패킷 및 출력 CSR은 매 반복 새로 만들고, 동일한 F18 출력 fixture 바이트를 복원한다. stage와 wall을 별도로 기록하며, 반복 사이 입력·출력 해시 검사는 타이머 밖이다. 이 검사는 다음 구간의 메모리 캐시에 영향을 줄 수 있다. 입력 준비 한 번의 시간도 별도 기록하며 전체 경로 손익분기 계산에는 자체 실측 준비 비용이 포함된다.

CSR 진단은 기존 집계의 반환 플래그 및 정리 단계 전후 nnz·명시적 0을 관찰한다. 양자화 cProfile은 별도 호출이며 프로파일 시간이 production 기준에 포함되지 않는다. B0/C3는 하나의 prepared F18 packet에서 경로별 warmup 1회 뒤 6쌍으로 비교한다. C3의 추가 인코딩 시간이 양수일 때 H2D만의 손익분기 대역폭은 절감 바이트를 추가 시간(ns)으로 나눈 decimal GB/s다. 전송이 이 상한보다 느리면 해당 단순 가정에서 인코딩 추가 비용을 상쇄할 수 있다. 논리 kernel DRAM 절감은 별도 장부이며 여기에는 포함하지 않는다.

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$experimentDataRoot = Read-Host 'human_colorectal 디렉터리의 전체 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$runRoot = 'results/tmp/exp015-phase2b-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$patches = 'patch_3_2', 'patch_3_5', 'patch_5_5', 'patch_1_2'

foreach ($patch in $patches) {
    & $experimentPython -B -m experiments.exp015.benchmark --data-root $experimentDataRoot --patch $patch --repeats 3 --csv-repeats 0 --output "$runRoot/full/$patch"
    if ($LASTEXITCODE -ne 0) { throw "Full benchmark failed for $patch" }
}
foreach ($patch in $patches) {
    & $experimentPython -B -m experiments.exp015.prepared_benchmark --data-root $experimentDataRoot --patch $patch --full "$runRoot/full/$patch" --repeats 5 --output "$runRoot/prepared/$patch"
    if ($LASTEXITCODE -ne 0) { throw "Prepared benchmark failed for $patch" }
    & $experimentPython -B -m experiments.exp015.encode_ablation --data-root $experimentDataRoot --patch $patch --output "$runRoot/encoder/$patch"
    if ($LASTEXITCODE -ne 0) { throw "Encoder benchmark failed for $patch" }
}
& $experimentPython -B -m experiments.exp015.phase2b_handoff --root $runRoot
```

Phase 3은 `host-summary.csv`, `host-repeats.csv`, `host-stage-summary.csv`, `host-handoff.json`을 사용한다. `device-join.csv`의 64/512 KiB 두 행은 패치별 같은 `host_observation_id`를 가리킨다. 8개 장치 조건에 독립 Host 패치는 4개다. 입력 지문 및 보존된 파일별 SHA-256, 원시 반복과 변동성, full 경로의 블록별 차이와 실제 shared-input paired 차이, 두 대조 분할의 논리 DRAM 바이트를 보존한다. 이미 인코딩된 입력을 가정하는 시나리오는 재사용 조건과 인코딩 비용의 amortization을 별도로 명시해야 한다.

검증된 실행 루트는 `results/tmp/exp015-phase2b/`다. 개발 4패치의 전체 경로는 패치마다 양수와 음수의 장치 시간 허용량이 모두 관측됐다. 공통 준비를 고정한 paired 비교는 20/20쌍에서 음수였고, 패치별 중앙값은 `patch_3_2` −332.66 ms, `patch_3_5` −122.30 ms, `patch_5_5` −129.97 ms, `patch_1_2` −223.44 ms였다. 초기 양자화 및 CSR 진단은 각 패치의 `prepared/<patch>/diagnostics.json`에 있다. Phase 2A의 세 변경 파일은 당시 바이트와 SHA-256을 재구성해 검증했으며 `phase2a-source-audit.json`에 그 비교를 남겼다. 두 측정 세트의 반복값은 별도로 유지한다.

## Phase 2C — 후보 채택 기준

성능 측정 전에 다음 기준을 고정한다.

- 모든 회귀 및 합성 경계 테스트, 개발 4패치의 scalar 바이트/FP64 결과, 기존 B0/C3 지문과 F18 독립 CSR oracle이 일치해야 한다. production 유효성 검사와 배열 생성은 각 시간 경계 안에서 수행한다.
- FPGA 후보는 양자화 microbenchmark와 FPGA 전용 전체 처리 모두에서, CPU 후보는 CPU 전용 전체 처리에서 **개발 패치마다** 기존 대비 paired 절감 시간의 중앙값이 양수이고 과반수 쌍에서 절감되어야 한다. 어느 패치라도 이 조건을 충족하지 않으면 해당 구현은 비교 후보로 남긴다. 최적화 채택은 FPGA 오프로딩 손익과 별개다.
- RSS/누적 working set과 별도의 할당 추적을 기록한다. 허용 범위는 양자화용 일시 배열의 소규모 추가 할당이다. 전체 H5/CSR의 추가 복사나 개발 패치 실행에 영향을 주는 메모리 압박이 관측되면 먼저 비용을 재검토한다. 할당 추적 오버헤드는 성능 시간에 포함하지 않는다.
- 후보를 먼저 `patch_3_2`에서 검증한 뒤 나머지 개발 패치에 적용한다. 선택 후 네 개발 패치의 원본 파일 경계를 다시 측정하며 원본 ENACT adapter A는 Phase 2B 기록을 별도로 참조한다.

### Phase 2C 범위와 재현

`host.aggregate_cpu()`와 `host.encode_fpga()`는 기존 구현을 기본 호출로 보존한다. `optimized_host.py`의 후보는 검증된 집계 반환 CSR에 정렬과 canonical 검사, 필요한 경우 중복 병합을 수행하고, F18/F23 packed edge 준비에서는 FP64 벡터의 finite/range 확인, nearest-even 및 flag 생성, little-endian EDGE 쓰기를 수행한다. Phase 3 baseline 선택은 Phase 2C `selection.json`을 사용한다.

Edge-only는 같은 B3 순서에서 각각 새 EDGE를 만들어 10쌍을 비교한다. 전용 처리 6블록마다 CPU 기존/후보, FPGA scalar/vector를 회전해 실행하고, 같은 블록에서 F18 출력 처리를 한 번 측정해 네 조합에 공유한다. B0/C3는 동일 vector-prepared packet의 인코더만 6쌍, vector 경로에서 스케줄·linked X·양자화까지 다시 수행한 Host 준비도 6쌍 비교한다. 할당 추적은 모든 production 타이머 밖의 별도 호출이다.

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$experimentDataRoot = Read-Host 'human_colorectal 디렉터리의 전체 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$history = 'results/tmp/exp015-phase2b'
$runRoot = 'results/tmp/exp015-phase2c-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$patches = 'patch_3_2', 'patch_3_5', 'patch_5_5', 'patch_1_2'

& $experimentPython -B -m unittest -v experiments.exp015.test_optimized_host
if ($LASTEXITCODE -ne 0) { throw 'Phase 2C synthetic tests failed' }
foreach ($patch in $patches) {
    & $experimentPython -B -m experiments.exp015.phase2c --data-root $experimentDataRoot --patch $patch --history $history --output "$runRoot/compare/$patch"
    if ($LASTEXITCODE -ne 0) { throw "Phase 2C compare failed for $patch" }
}
& $experimentPython -B -m experiments.exp015.phase2c_finalize select --root $runRoot --history $history
if ($LASTEXITCODE -ne 0) { throw 'Phase 2C baseline selection failed' }
foreach ($patch in $patches) {
    & $experimentPython -B -m experiments.exp015.phase2c_finalize full --root $runRoot --history $history --data-root $experimentDataRoot --patch $patch
    if ($LASTEXITCODE -ne 0) { throw "Phase 2C full path failed for $patch" }
}
& $experimentPython -B -m experiments.exp015.phase2c_finalize handoff --root $runRoot --history $history
```

패치별 `compare/` 및 `full/` 아래에 환경·소스 지문, 타이머 밖 검증, 원시 반복 및 배타 stage를 보존한다. `compare/<patch>/comparison.json`에 네 조합의 paired 시간, 준비와 postprocessing 및 별도 인코더 비교가 있다. Phase 3에는 루트의 `host-handoff.json`, `host-summary.csv`, `host-repeats.csv`, `host-stage-summary.csv`, `device-join.csv`를 전달한다. 64/512 KiB는 패치별 하나의 Host 관측 ID를 공유한다. F23은 패킷 및 독립 wire 검증 범위로 제한한다.

검증된 실행 루트는 `results/tmp/exp015-phase2c-final/`이다. 최종 선택은 `cpu_legacy / fpga_vector`다. 벡터 경로는 네 패치 각각 edge-only 10/10쌍과 전용 Host 준비 6/6쌍에서 기존보다 짧았다. CPU 후보는 `patch_5_5`에서 3/6쌍만 절감되어 과반 기준에 미달했다. 네 패치 순서의 최종 전용 paired 장치 시간 허용량 중앙값은 −22.98, −7.74, +102.82, +18.45 ms이며, 원본 파일 경계의 paired 중앙값은 −1.206, −2.326, +0.598, −0.196초였다. 두 경계 모두 장치 실행과 전송을 추정하기 전의 Host 관측이다. Phase 2B handoff와 단계별 원시 반복값은 별도 경로에 보존한다.

## Phase 3 — 동기 시스템 모델

[평가 경계와 서비스 모델](phase3-model.md) · [고정 장치 가정](phase3_assumptions.json)

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$runRoot = 'results/tmp/exp015-phase3-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $experimentPython -B -m unittest -v experiments.exp015.test_model
if ($LASTEXITCODE -ne 0) { throw 'Phase 3 model tests failed' }
& $experimentPython -B -m experiments.exp015.phase3 --host results/tmp/exp015-phase2c-final --history results/tmp/exp015-phase2b --config experiments/exp015/phase3_assumptions.json --output $runRoot
```

`verified-join.csv`에 검증한 개발 조건 24개, `device-services.csv`에 대표 가정별 device-resident kernel 및 ingress/egress 서비스, `system-summary.csv`에 Host 경계별 예상 성능을 기록한다. `host-projections.csv`의 C3 행은 실제 paired Host 블록에 장치 비용을 더하고, B0 행은 독립 형식 실험에서 구한 고정 보정을 표시한다. `conditional-thresholds.csv`, `design-effects.csv`, `traffic-and-rate-sensitivity.csv`는 각각 한 축 손익분기, 분할/형식/예산 비교 및 제한된 민감도다. `phase4-handoff.json`은 자원 서비스, 버퍼 생존 기간, 동시 사용 미확인 사항과 단일 패치 순차 모델을 연결한다.

검증된 실행 루트는 `results/tmp/exp015-phase3-final/`이다. Nominal C3/64 KiB에서 기본 CPU 대비 prepared-input 가속률의 블록 중앙값은 `patch_3_2` 0.888배, `patch_3_5` 0.817배, `patch_5_5` 1.344배, `patch_1_2` 1.005배였다. 같은 조건의 원본 파일 경계 중앙값은 0.960, 0.900, 1.023, 0.990배였다. C3의 B0/M1 대비 독립 Host 준비 차이를 포함한 전체 조건부 비교에서는 평가한 24개 형식 비교 모두 C3 비용이 더 컸다. 모델의 장치 비용은 조건부 서비스 추정이며 Phase 2B/2C Host 실측은 원래 경로에 보존한다.


## Phase 4 — 패치 스트리밍과 CPU 배치

[이벤트 및 버퍼 계약](phase4-model.md) · [고정 평가 설정](phase4_policy.json)

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$experimentDataRoot = Read-Host '원본 H5 및 geometry 데이터 루트'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$cpuRun = "results/tmp/exp015-phase4-cpu-$stamp"
$modelRun = "results/tmp/exp015-phase4-model-$stamp"
$hostRun = 'results/tmp/exp015-phase2c-final'
$phase3Run = 'results/tmp/exp015-phase3-final'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'

$tests = Get-ChildItem experiments -Directory |
    Where-Object Name -In @('exp010','exp011','exp012','exp013','exp014','exp015') |
    ForEach-Object {
        Get-ChildItem $_.FullName -File -Filter 'test*.py' |
            ForEach-Object { 'experiments.' + $_.Directory.Name + '.' + $_.BaseName }
    }
& $experimentPython -B -m unittest $tests
if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed' }
& $experimentPython -B -m experiments.exp015.cpu_batch_benchmark --data-root $experimentDataRoot --host $hostRun --workers 1 2 4 --repeats 3 --output $cpuRun
if ($LASTEXITCODE -ne 0) { throw 'CPU batch measurement failed' }
& $experimentPython -B -m experiments.exp015.phase4 --phase3 $phase3Run --host $hostRun --cpu $cpuRun --config experiments/exp015/phase4_policy.json --output $modelRun
if ($LASTEXITCODE -ne 0) { throw 'Phase 4 model replay failed' }
```

실측은 `results/tmp/exp015-phase4-cpu/`의 `batch.csv`, `tasks.csv`, `stages.csv`, `manifest.json`에 있다. 모델 결과는 `results/tmp/exp015-phase4-replay/`의 `sequence-summary.csv`, `sequence-repeats.csv`, `event-trace.csv`, `resource-utilization.csv`, `buffer-lifetimes.csv`, `patch-latency.csv`, `design-comparisons.csv`, `pe-interface-demands.csv` 및 SVG 세 장에 있다. `phase5-handoff.json`의 해시는 입력 근거와 산출물을 연결한다.

Nominal C3/M1, 64 KiB의 공유 자원·2슬롯 모델에서 4패치 중앙 makespan은 원본 파일 경계 96.922초, prepared-input 0.867초였다. 동기 모델의 96.986초와 0.931초에 대해 각각 1.00066배와 1.074배였다. 원본 파일 CPU 실측 중앙값은 1/2/4 worker에서 105.368/42.370/23.546초였다. 준비된 입력의 병렬 CPU는 미측정이며, 해당 경계의 CPU 비교는 Phase 2C 직렬 관측을 연결한 투영이다.

Phase 5에서는 보류 평가 전에 자원·버퍼 설정과 형식 비교 규칙을 고정한다. 같은 prepared-input 경계에서 B0/M0, B0/M1, C3/M1을 모두 유지하고, 원본 파일 경계의 CPU 1/2/4 worker 결과를 CPU 경쟁 기준으로 사용한다.


## Phase 5 — 보류 평가 및 최종 설계

[고정 평가 계약](phase5-protocol.md)

```powershell
$experimentPython = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$experimentDataRoot = Read-Host '원본 H5 및 geometry 데이터 루트'
$runRoot = 'results/tmp/exp015-phase5-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'

& $experimentPython -B -m experiments.exp015.phase5 freeze --root $runRoot
if ($LASTEXITCODE -ne 0) { throw 'Development replay or freeze failed' }
foreach ($patch in @('patch_6_0','patch_4_5','patch_5_0','patch_1_3','patch_2_4')) {
    & $experimentPython -B -m experiments.exp015.phase5 host --root $runRoot --patch $patch --data-root $experimentDataRoot
    if ($LASTEXITCODE -ne 0) { throw "Held-out Host failed for $patch" }
}
& $experimentPython -B -m experiments.exp015.phase5 cpu --root $runRoot --data-root $experimentDataRoot
if ($LASTEXITCODE -ne 0) { throw 'Held-out CPU batch failed' }
& $experimentPython -B -m experiments.exp015.phase5 evaluate --root $runRoot
if ($LASTEXITCODE -ne 0) { throw 'Held-out model evaluation failed' }
```

`frozen.json`과 `development-policy.csv`는 원본 데이터를 열기 전에 생성한다. `host/<patch>/`에 정확성·원시 wall·stage·환경, `cpu/`에 배치 실측을 저장한다. `evaluation/`의 장치 장부, `paired-sync.csv`, `sequence-summary.csv`, `design-effects.csv`, `sensitivity.csv`, `break-even.csv`와 함께 `host-handoff.json`, `phase6-handoff.json`을 사용한다. 모든 시간 단위는 ns이고, GB/s는 십진 단위다.


## Phase 6 — 최종 감사와 보존

[최종 요약](../../results/exp015/final/summary.md) · [아키텍처](../../results/exp015/final/design-decision.md) · [보존 근거 재현](../../results/exp015/final/handoff.md)

기본은 B3/B0/B/M0, 64 KiB, vectorized Host, 1슬롯이다. C3/B/M1은 메모리 절감 대안이며 2슬롯은 조건부로 적용한다. 보존 아카이브를 사용하는 Phase 6 재현에는 ENACT 원본이 필요하지 않다. Host 및 CPU 실측 원시값과 조건부 FPGA 모델 산출물의 재집계를 구분한다.
