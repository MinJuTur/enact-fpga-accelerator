# EXP-014 결과

최종 정리·감사 완료; [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). 아래 Phase별 결과는 실행 당시 기록이다. [최종 요약과 그림](final-summary.md) · [논문·발표 문안](paper-and-talk.md) · [EXP-015 입력](handoff.md) · [재현 안내](reproducibility/README.md)

## Phase 1 — B3 기준 재현

`patch_3_2` 64 KiB에서 EXP-013의 **F18 value B3**를 새로 실행했다. EXP-011의 H5 SHA-256과 4개 패치 CSV의 SHA-256 및 크기가 일치했다. 보존 JSON 대비 result 전체 22개 필드와 validation 전체가 일치했다. 입력 identity와 canonical X, edge, permutation 및 last hash, CSR indptr·indices·정수 value·overflow hash를 포함한다. [새 실행 JSON](b3-value-64.json) · [EXP-013 조건 manifest](../exp013/final/condition-manifest.csv)

## 실행 및 검증

기준 HEAD는 `f81caf06482807f934591c0e4f0dad16f98391fd`(EXP-013 PR #7 병합)이며 실행 시작의 `exp/014-serialization` 작업 트리는 clean이었다. GitHub에서 원격 main과 EXP-014 브랜치가 동일한 HEAD임을 확인했다. 시작 시 로컬은 clean main이었다. 기존 EXP-010~013 중간 산출물, 가상환경과 원본 트리는 제자리에 보존했다. 원본은 로컬 ENACT supporting files의 `public_data/human_colorectal`을 사용했다.

Windows build 26200, Intel Core i7-1360P 12 cores/16 logical CPUs, RAM 33,898,283,008 B, 기존 Python 3.11.9 가상환경을 사용했다. NumPy 1.26.4, SciPy 1.13.1, pandas 2.2.2, Shapely 2.0.5, h5py 3.11.0, AnnData 0.10.8, GeoPandas 1.0.1, psutil 7.2.2, threadpoolctl 3.6.0이다. OpenBLAS 두 런타임 모두 1 thread이며 seed는 해당 없음이다. Git blob과 작업 트리 바이트 지문은 JSON에 원래 범위대로 보존했다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
& $python -B -m experiments.exp013.reproducibility verify-blobs --tree HEAD
& $python -B -m experiments.exp013.reproducibility verify-evidence
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp013.run --data-root $dataRoot --patch patch_3_2 --output results/tmp/exp014-phase1/b3-value-64.json --policies cell_cached --budget-kib 64 --arithmetic value --max-group 16 --lookahead 32
```

`$python`과 `$dataRoot`는 기존 환경과 원본을 가리키도록 지정하고 출력에는 새 경로를 사용한다. Blob 검증은 EXP-013 병합 기준에서 81개, evidence는 총 240개(역사 JSON 202개 포함)를 통과했다. 테스트는 52개 통과(1.433초), 기존 AnnData 중복 observation-name 경고 2개가 있었다. B3 실행은 종료 코드 0이었다. 이 단일 실행의 load 25.448초, topology 0.696초, simulate 37.573초는 소프트웨어 관측값이다. 인코더 및 FPGA 시간은 미측정이다.

## F18 value 바이트와 용량

64 KiB는 새 실행과 보존본 일치. 512 KiB는 보존본의 SHA-256을 manifest와 대조하고 동일 입력·스케줄·CSR 검증, partition과 ledger를 확인했다. 기준 형식과 산술이 동일하므로 Phase 1은 64 KiB만 다시 실행했다.

| 지표 (bytes) | 64 KiB 재실행 | 512 KiB 보존본 |
| --- | ---: | ---: |
| PCIe H2D X | 25,512,680 | 25,512,680 |
| PCIe H2D schedule | 2,036,860 | 2,036,860 |
| PCIe H2D 합계 / DMA preload 각각 | 27,549,540 | 27,549,540 |
| PCIe D2H / DMA readback 각각 | 30,787,368 | 30,787,368 |
| Kernel X payload | 26,395,080 | 26,316,426 |
| Kernel X pointer | 2,713,568 | 2,705,392 |
| Kernel schedule/control | 2,036,860 | 2,036,860 |
| Kernel address index | 378,880 | 378,880 |
| Kernel final CSR | 30,787,368 | 30,787,368 |
| Kernel partial read/write 및 output reorder 각각 | 0 | 0 |
| **Kernel DRAM 합계** | **62,311,756** | **62,224,926** |
| Cache / accumulator 분할 | 15,984 / 47,952 | 130,672 / 392,016 |
| Accumulator peak / total live peak | 13,990 / 30,251 | 13,990 / 144,988 |

512 KiB에서 cache hit이 80→591로 증가해 X payload 78,654 B와 pointer 8,176 B를 추가 절감했다. H2D X는 3,946,252개 entry의 23,677,512 B와 linked bin 152,930개의 pointer 1,223,448 B 및 map 611,720 B다. 169,733개 edge의 schedule은 레코드 2,036,796 B와 header 64 B다. CSR은 value 15,346,288 B, indices 15,346,288 B, pointer 94,728 B와 header 64 B다. 전체 kernel 수치는 이 논리 ledger에 따르며 PCIe와 DMA는 독립 경계다.

두 F18 value 조건에서 raw contribution 4,402,740개, 활성 기여 4,401,076개, CSR nnz 3,836,572개가 일치했다. Exact unity edge 136,398개, rounded unity 0개, 원래 weight=0 edge 0개, 양자화로 0이 된 edge 54개였다. CSR 구조·정수값·overflow mismatch와 overflow 출력은 각각 0이었다. 64 KiB에서 용량 검사 18,226,055회와 drain 후 live row 0을 확인했다. EXP-013 64 KiB support의 62,333,446 B와 3,837,945 nnz는 양수 float64 weight의 support를 유지하므로 value와 다르다. F18에서 제외된 기여 1,664개로 nnz가 1,373개 줄고 X/pointer/출력의 합계가 21,690 B 줄었다.

## Phase 2에 전달할 기준

관측된 unity edge만으로 후보 B의 q 생략 상계는 409,194 B(추가 메타데이터 전)다. C의 예로 8 B의 cell ordinal/edge count header를 cell당 1개 쓰면 최대 678,932 B 절약에 94,720 B의 header 비용이 추가되어 584,212 B가 남는다. 두 예시의 합계 993,406 B는 H2D의 약 3.61% 또는 64 KiB kernel DRAM의 약 1.59%다. 압축 schedule을 kernel에서 읽을 경우에만 이 kernel 상계가 적용되며, 실제 직렬화·정렬·블록 메타데이터를 반영하면 값이 달라진다. Phase 2에서는 B/C의 순효과를 먼저 검산하고, X의 주소 조회와 압축 행 복원 비용을 곁들여 D의 잠재량을 확인한다. [후보 및 검증 프로토콜](../../experiments/exp014/README.md)
