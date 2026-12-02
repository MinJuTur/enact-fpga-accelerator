# EXP-014 Phase 4 — 개발 비교와 비용 경계

[Phase 3 wire 명세](phase3.md)의 B0·C1~C7을 사용한다. 개발은 `patch_3_2`, `patch_3_5`, `patch_5_5`, `patch_1_2` 네 패치다. Assignment C, Full 18,085 feature, u16 count, B3 order 및 early finish, decoded 6 B X cache의 whole-row LRU, canonical ordered direct CSR, 포화 및 sticky overflow를 고정한다. F18/I11을 value 기준, F23/I11을 입력 민감도로 평가한다. 두 산술은 팀 최종 합의 전 후보다. X2, ID remapping, 4 B cache, 출력 압축, HLS/FPGA 측정은 범위 밖이다.

## 검증 체계

- Phase 2 지문·통계·packed 예상과 실제 wire bytes를 대조한다. Phase 3에서 생성한 32개 패킷의 SHA-256과 활성 기여 수도 재생성 후 비교한다. B0의 v1와 C1~C7의 v2는 Phase 3에서 정의된 layout을 그대로 사용한다. 런타임 헤더가 실제 폭과 fallback을 식별한다.
- 개발 4패치의 F18/F23 × 8형식 총 64개를 실제 encode/decode한다. 독립 integer-ratio quantization과 X, q/flag, B3 order/cell last 및 raw/active 기여를 대조한다. 원래 FP64 weight는 source audit에만 사용한다.
- 네 패치에서 F18 B0/C7의 출력은 실제 복원 패킷만으로 계산하고 패치별 독립 oracle을 재사용한다. 나머지 F18 후보는 canonical 복원 데이터 일치로 CSR 동일성을 확인한다. F23에는 F18 kernel/D2H ledger를 대입하지 않는다.
- M0의 8개 기존 value 기준 중 EXP-013 보존본 5개는 SHA-256, configuration, 입력·스케줄, 새 독립 CSR 검증과 ledger를 대조한다. 원래 보존 경로가 없으면 증거 ZIP에서 해당 member를 읽는다. B3 입력 접근은 새로 trace를 만든다. `patch_1_2/512`, `patch_3_5/512`, `patch_5_5/64`는 완전한 기존 B3 value 모델로 실행한다. M1에서는 패치·예산 8개 모두 완전한 value 모델을 실행한다. 모델이 만든 CSR도 독립 oracle에 대조한다.
- B0·C1·C3·C7의 실제 packet X section과 동일 decoded LRU trace를 조합해 B 경로 바이트를 재계상한다. 면적 가중치·active edge, decoded row footprint, staging, 포화, 주소 index 및 CSR 출력은 동일하다. trace는 bin별 miss multiplicity와 edge별 action/크기/cache 점유의 해시를 생성한다. 원래 value ledger의 hit/miss/eviction, staging peak, oversized, pointer 및 payload를 대조한다. Phase 3의 B0/C7 packet-backed 재생은 대표 `patch_3_2`의 보완 근거다.

## 주소 및 정렬

EXP-012 B3 ledger는 miss에서 두 pointer(16 B)와 input row를 읽고 u32 map lookup을 별도 부과하지 않는다. 이 기준을 주 비교에 유지한다. 주소 보완 모델은 original ordinal로 staging 또는 cache tag를 먼저 검사하고 miss에서 sorted linked→original map을 반복 binary search한다. 실제 연결 map과 bin별 lookup 수를 사용해 비교당 4 B를 B0와 모든 후보에 동일 부과한다. Miss의 map 탐색은 3개의 u32 경계/중간값 상태로 수행한다고 가정한다. Cache가 hit이면 새 map 조회가 없다. 기존 모델의 row size 제어 정보가 하드웨어에서 어떻게 제공되는지는 미확정이다. Map 재배치 및 map cache는 이번 단계의 비교에서 제외한다.

Pointer는 entry offset이며 `entry_base + stride*offset`을 u64 범위에서 계산한다. `(2³²−1)*6`은 32비트를 넘으므로 확장 후 곱하고 base와 합을 검사한다. Map·pointer·X·schedule section offset을 실제 packed packet에서 얻는다. 16/64 B 패딩은 패킷 말단과 section별을 분리한다. 4 KiB DMA block은 contiguous packed input을 기준으로 block 수와 마지막 64 B beat 반올림을 기록한다. 고정 길이 descriptor가 모든 block을 4 KiB로 채운다고 가정할 경우 padded size는 block count × 4,096이다. 독립 랜덤 요청은 miss마다 payload와 인접 pointer 2개를 각각 floor/ceil한 양을 계상하고, aligned section으로 이동했을 때도 다시 계산한다. 인접 요청 간 병합과 cacheline reuse는 가정하지 않는다. 이 수치는 요청 단위 민감도이며 실측 memory transaction이 아니다.

## 전송과 동일 총예산

- **A1**은 PCIe의 압축 바이트를 streaming 복원하며 원래 B0 byte만 DRAM preload에 기록하는 조건부 모델이다. Kernel은 지정된 메모리 분할의 B0 ledger다.
- **A2**는 추가 DRAM write/read에 compressed bytes를 각각 더한다. 입력 영역 peak는 compressed와 expanded 합이다. D2H/readback은 두 경로에서 기존 F18 canonical CSR이다.
- **B**는 실제 packet H2D와 preload를 유지한다. Kernel에서 schedule/header 전체를 순차로 읽고 miss마다 좁은 pointer 및 row payload를 읽어 canonical entry로 확장한다. 기존 spill/reload, output 및 address index를 유지한다.
- **M0**는 reserve 1,600 B, 15,984/47,952 B 또는 130,672/392,016 B cache/accumulator다. 기존 control과 decoder의 안전한 공유가 확정되지 않았으므로 후보에 대해 조건부다.
- **M1**은 독립 state 96 B를 넣어 reserve 1,696 B, cache/accumulator 15,960/47,880 B 또는 130,648/391,944 B다. C7은 Phase 3의 약 83 B state 상한을 사용한다. C1/C3에는 남은 run/edge count 중 run 전용 u32 두 개와 variable parser state가 없어 상태 요구가 더 작다. 이 단계의 보수적 provision은 세 후보 모두 96 B다. 형식별로 B0는 독립 decoder를 provision하지 않는 M0를 사용하고, M1 B0는 동일 분할의 대조군으로만 사용한다. 후보별 state 최적화를 통한 cache 증량은 검증하지 않았다.
- 128 B I/O scratch는 단일 ingress 64 B beat, 부분 field 8 B, decoded 출력 latch 12 B, 기존 transfer 16 B가 겹치는 경우 100 B로 모델링한다. 이전 beat를 소비할 때까지 추가 입력을 멈춘다. 독립 decoder state는 miss 중에도 유지한다. Output FIFO 256 B, 기존 staging 1,024 B, PE scratch 64 B는 별도다. 모델의 기존 I/O peak와 여유를 대조하며 FPGA arbitration, skid buffers 및 multi-beat overlap은 미검증이다.

## Host 시간과 손익분기

Assignment C 로드, B3 정렬, linked X, 정밀도별 양자화, 공통 구조 검증, 형식 선택, section 전처리/bytes materialization, 최종 join, software decode, source audit/hash를 분리한다. F18 주 4형식은 warm-up 1회 후 동일 환경에서 각 3회 반복한다. 공통 로드·정렬·linked X·양자화의 관측값 한 번에 반복별 choose+section+join을 더해 배포 준비 비용을 표시한다. 공통 구조 검증을 합한 값도 별도 열에 둔다. Source 감사, 독립 CSR, 파일 저장, H2D/FPGA 및 출력 해석은 준비 합계에 포함하지 않는다. 입력 로드에는 기존 로더의 H5/CSV 읽기가 포함되며 파일시스템 시간만 따로 분리하지 않는다. 인코딩·복원은 in-memory다. 기존 EXP-010의 전체 CSV 저장 포함 경과시간과 이 스테이지의 시간은 측정 경계가 다르다. 전체 시스템 성능 모델은 EXP-015 범위다.

C7의 C3 대비 추가 바이트 이득을 PCIe (B_P)와 DRAM (B_D)의 조건부 유효 대역폭으로 각각 나눈다. 세 구간이 겹치지 않는 경우의 낙관적 절감 한계는 H2D 절감 시간 + preload 절감 시간 + kernel 절감 시간이다. 추가 host encode와 decoder 비용의 합이 이 값 이하여야 한다. 경로 A에서는 H2D 이득만 기본으로 보고, A2의 staging 추가량은 별도 ledger에서 판단한다. 상호 겹침이 있는 경우 단순합은 시스템 개선량을 의미하지 않는다. 소프트웨어 decode 시간은 FPGA latency가 아니다.

## 재현 명령

Python 3.11.9 가상환경과 원본 경로를 `$python`, `$dataRoot`에 지정한다. 기존 중간 결과는 유지하고 새 출력 경로를 사용한다. 실패 시 해당 패치만 별도의 새 위치로 재실행할 수 있다. 패치 결과를 혼합하면 환경·소스·입력 및 timing 방식을 확인한다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$raw = 'results/tmp/exp014-phase4-new'
& $python -B -m experiments.exp013.reproducibility verify-blobs --tree f81caf06482807f934591c0e4f0dad16f98391fd
& $python -B -m experiments.exp013.reproducibility verify-evidence
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_compressed experiments.exp014.test_wire experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase4 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp014.phase4_report $raw results/tmp/exp014-phase4-review
```

[개발 결과](../../results/exp014/phase4/README.md) · [사전 고정 Phase 5 프로토콜](evaluation-protocol.json)
