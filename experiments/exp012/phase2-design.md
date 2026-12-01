# EXP-012 Phase 2 — Model B 설계안

검토 기준 `exp/012-memory-traffic@38ef093901eaecfe61838f0aeb1ff6b68f5a9c94`. 이 문서와 [후보 설정](phase2-formats.json)은 구현 전 검토본이다. 기존 [실험 명세](README.md)를 따른다.

Phase 1은 PASS로 승인됐다. 보존 위치는 `results/tmp/exp012-phase1-38ef0939/`이며 최초 CLI JSON과 `confirmed/` 재실행 JSON, `tests.txt`, 입력 감사, CSV 및 `summary.md`의 실패·재시도 기록을 사용한다. 최초 입력 감사의 독립 로그 파일은 보존 디렉터리에서 확인되지 않았으며, 당시 도구 출력과 Phase 1 보고서에 오류가 기록돼 있다.

## 1. 입력 및 정책 인터페이스

- A는 기존 CSV/NPZ 및 per-bin 면적 분모와 원래 Legacy CLI를 사용한다. B0의 회귀도 이 입력이다. B1–B3 및 향후 C는 EXP-011 CountSource, Assignment C 및 canonical CSR을 사용한다. Full 18,085열을 원본 feature 위치로 보존하고 reference 1,089열은 고정된 subset 순서로 투영한다.
- Phase 1에서 정렬된 169,733 edge 중 32개 weight가 달랐고 최대 절대 차이는 1.23e-13이었다. 두 입력을 양자화한 뒤의 unity/q=0/정수 기여는 별도 대조 대상으로 기록한다. 순서별 기여 비교는 동일 입력과 수치 정책 안에서 수행한다.
- `edge_order`를 공용으로 사용한다. row는 (row,col,bin,cell), tile은 (tileRow,tileCol,row,col,bin,cell), cell은 (cell,row,col,bin) 순서다. 타일 원점은 전체 패치의 좌표별 최솟값이다. 기준 입력 순번을 완전 동률의 안정 순서로 유지한다. cell+LRU는 cell과 동일 스케줄이다. 원본 dense bin ordinal로 정렬한 뒤 적재용 bin ordinal로 변환한다. `last_edge`는 각 스케줄에서 cell별 마지막 원본 edge에 설정한다. empty/zero도 last 계산에 남긴다.
- 공용 경계는 CanonicalPatch(IDs, CSR, edges), Schedule(ordered edge, last), ArithmeticPolicy(encode, contribution, update), StoragePolicy(admit, touch, evict, finish), Ledger(event, bytes, count)다. B의 eviction 단위는 행 전체, C의 단위는 `(cell, feature)` 슬롯이다. C는 스케줄 재정렬 후 **key별 마지막 유효 기여**를 산출하고 FIFO/LRU를 명시한다. C 전용 슬롯/주소표 및 last 저장·이동 비용은 별도 산정하며 B의 cell last를 그대로 사용하지 않는다.

## 2. 레이아웃 후보

단위는 B와 KiB(1,024 B). Packed는 논리 레코드의 무패딩 배열, aligned는 아래에 표시한 필드 정렬과 stride를 적용한다. 모든 multi-byte 필드의 후보 인코딩은 little-endian이다. DMA 전송 정렬은 별도 민감도다. `Bₓ`는 적재 bin 수, `Nₓ`는 적재 X nnz, `E`는 전체 edge 수, `C`는 전체 cell 수, `Z`는 출력 nnz, `n`은 행 길이다.

| 구조 | 필드 및 배치 | 바이트 × 개수 |
| --- | --- | --- |
| X entry | gene u32@0, count u16@4, aligned padding 2 B | 6 또는 8 × Nₓ |
| X row pointer | u64 entry offset, 마지막 sentinel 포함 | 8 × (Bₓ+1) |
| X bin map | local row ordinal → 원본 dense bin ordinal u32, 전체 적재에서는 항등 매핑으로 생략 | linked 전용 4 × Bₓ |
| 고정소수점 edge, packed | local bin u32@0, cell u32@4, q18/q23을 3 B@8에 저장, flags u8@11 | 12 × E |
| aligned edge 및 FP32 edge | bin u32@0, cell u32@4, q u32 또는 FP32@8, flags u8@12, padding 3 B | 16 × E |
| Patch header | 8개의 u64, schema/flag word 및 Bₓ, Nₓ, C, G(feature 수), E, X 영역 시작 주소, schedule 시작 주소. X 내부 위치는 형식과 길이로 유도 | 64 × 1 |
| DRAM spill/final temp index | cell ordinal로 인덱싱. record address u64, length u32, state u8, padding 3 B | 16 × C 예약, 접근당 16 |
| Partial/temp row header | cell u32, n u32. record base는 8 B 정렬 | 8 × write/read 행 수 |
| Partial/temp entry | gene u32와 value 배열. F18/FP32는 연속 배열, F23은 values 시작 전에 gene 배열을 8 B로 올림 | gene 4n + value vn + F23이면 4(n mod 2) B |
| DRAM 최종 출력 | 별도 64 B header(형식/C/G/Z 및 3개 배열 오프셋, reserved), u64 CSR pointers, u32 indices, v-byte values를 별도 연속 배열로 저장 | 64 + 8(C+1) + 4Z + vZ |

Partial/temp record base 정렬은 allocator의 주소 간격에 반영한다. 레코드 사이 빈 공간은 전송하지 않는다. 최종 output 배열은 개별 DMA segment로 두어 배열 사이 주소 정렬 공간을 전송 바이트에 넣지 않는다. Patch header와 schedule은 host가 생성한다. schedule 자체가 정렬된 W edge list이므로 독립 W CSR, schedule row pointer 및 row length는 기본안에서 추가 저장하지 않는다. bin 길이는 X CSR pointers로 얻는다. global ID 문자열과 feature ID는 host에 유지한다. FPGA는 local bin row ordinal을 사용하므로 map은 linked 적재 시 H2D에 한 번 포함되며 기본 kernel 중에는 읽지 않는다.

| 수치 모드 | On-chip value | Off-chip value (v) | PE 내부 값 입력 |
| --- | --- | --- | --- |
| F18/I11 후보 | 29-bit unsigned 누적 + 1-bit sticky overflow | 4 B, 하위 29비트 값과 다음 1비트 overflow | x 16, q 18 |
| F23/I11 후보 | 34-bit unsigned 누적 + 1-bit sticky overflow | 8 B, 하위 34비트 값과 다음 1비트 overflow | x 16, q 23 |
| FP32 | 32-bit 값 | 4 B | x 16, weight 32 |

고정소수점 edge flags의 bit0은 exact unity, bit1은 rounded unity, bit2는 last edge다. `bypass = exact_unity OR rounded_unity`이며 두 unity flag는 배타적이다. FP32는 bit0/bit2를 사용하고 bit1은 0이다. q 필드는 unity bypass 시 0으로 넣어도 q=0 비기여와 구분된다. Exact unity는 입력 float64에서 정확히 1인 경우다. 검토 후보로 `0 ≤ w ≤ 1`에서 nearest-even으로 `w·2^F`를 반올림하고, 1 미만이면서 결과가 `2^F`면 rounded-unity로 표시해 `x << F`를 더한다. 대안은 rounded-unity를 `2^F-1`로 clamp하거나 q에 추가 비트를 배정하는 방식과 ties-away 반올림이다. 입력에 범위 밖 weight가 있으면 수치 실행을 중단해 보고하고, clamp 또는 확장 여부는 별도 합의한다. 누적은 후보안에서 최대값으로 포화하며 overflow는 spill·restore·output을 거쳐 sticky로 보존한다. Wrap 및 overflow 오류 처리는 독립 민감도 후보다.

기본 zero 정책은 X의 명시적 0 제거, weight=0이나 양자화 후 q=0인 edge의 **기여 생략**, 스케줄과 last 유지다. 대안은 기여 없는 edge에서도 X를 읽는 정책이나 host pruning 후 last 재생성이다. Float64 support는 동일 Assignment C 양수 weight와 canonical X에서 얻고, quantized support는 위 정수 정책으로 얻는다. FP32는 후속 값 검증 시 순서에 따른 반올림 및 0 판단을 기록한다. 폭 효과가 목적일 때는 동일한 support 마스크를 고정해 비교한다.

PE 슬롯 주소 `a=max(1,ceil(log2 Sslot))`. B에서 이 주소는 accumulator arena의 값 슬롯 식별자다. 선언한 cap에서 row descriptor 하나와 key/value를 넣을 수 있는 최대 엔트리 수로 `Sslot`을 산출한다. Byte offset 및 row handle은 별도 controller 필드다. C는 실제 설정의 고정 슬롯 수를 사용한다. 내부 flags 4비트 후보는 exact unity, rounded unity, last contribution, valid이며 last contribution은 PE에 마지막 entry를 보낼 때만 사용한다. 빈 마지막 edge의 완료는 controller 이벤트로 처리한다. PE 폭은 F18 `38+a`, F23 `43+a`, FP32 `52+a` bits. 예를 들어 4,096 슬롯에서 50/55/64 bits이며 64-bit 적합 여부는 설정마다 계산한다. PE 스트림과 on-chip register는 PCIe/DRAM ledger에 넣지 않는다.

## 3. 용량 회계

### 위치와 비용

| 위치 및 구조 | 용량 회계 |
| --- | --- |
| Host | 원본 ID/feature map, geometry, 정렬 및 schedule 생성, 적재용 이미지, 출력 회수. FPGA SRAM과 별도 |
| FPGA DRAM | X/CSR/map, header+schedule, 16C index, spill/temp arenas 및 최종 CSR. kernel 시작 시 index를 zero 상태로 초기화해 16C B 쓰기를 계상 |
| On-chip input cache | bin당 16 B descriptor(bin u32, n u32, LRU prev/next 각 u32) + 6n B canonical packed entries. 길이/CSR offset은 miss 때 얻고 cache에 저장 후 재조회 생략 |
| On-chip accumulator | cell당 16 B descriptor(cell u32, n u32, LRU prev/next 각 u32) + ceil(n·(32+p)/8) B. p=30/35/32. key와 value를 한 행 레코드에 bit-pack하고 행 끝을 byte-round |
| On-chip directory 및 allocator | descriptor와 keyed scan, arena 안의 순차 레코드 순회로 위치 및 빈 공간을 산출. pointer는 32-bit arena byte offset이며 sentinel 포함. 별도 전체-patch 인덱스는 DRAM에 둔다 |
| On-chip fixed reserve | staging 1,024 B, output FIFO 256 B, I/O scratch 128 B, 제어/주소/last 128 B, PE/pack scratch 64 B. 합계 1,600 B |

Staging은 row entry 전용이며 bin ID와 length는 제어 영역을 사용한다. I/O scratch는 입력 beat, spill/index/header 및 compaction의 순차 소형 전송에 시분할 사용한다. 제어 영역은 현재 edge와 bin, FIFO 헤드/테일, 두 LRU 헤드/테일, arena 커서, index/DRAM 주소와 last 상태를 포함하는 제안 상한이다. PE/pack scratch는 한 레코드 조각과 누적 중간값 및 이전 flag를 포함한다. SRAM 비교는 BRAM 단위 절삭, 뱅크, 포트, 클럭 및 회로 비용을 별도 추정 영역으로 둔다. Python 컨테이너의 크기·연산시간은 SRAM 회계와 무관하다.

예산 T=64/128/256/512 KiB에서 `U=T−R`, `K=floor(U·f)`, `A=U−K`, `f∈{0,1/8,1/4,1/2}`. 64 KiB 기본 U=63,936 B, f=1/4에서 K=15,984 B, A=47,952 B. reserve 민감도는 staging 512/1,024/2,048 B 및 FIFO 128/256/512 B를 한 번에 하나씩 바꾼다. 최소 전송 레코드가 해당 버퍼를 초과하면 설정 오류로 처리한다. arena는 논리적으로 압축 가능하며 compaction 시 기존 레코드에서 빈 공간으로 한 조각씩 이동하고 handle을 갱신한다. 전체 행 복사본과 별도 free-list는 두지 않는다. 이동 순서·충돌 방지와 내부 대역폭은 구현 검증 대상이다.

### 입력 및 누적 상태 전이

1. Edge를 읽고 기여 가능 여부를 판단한다. 0 weight/q이면 X를 조회하지 않되 last는 처리한다. staging에 있는 현재 bin은 다음 연속 edge에서도 유지한다. bin이 바뀌면 이전 staging은 무효화한다. 빈 bin도 길이 0으로 staging에 표시할 수 있다.
2. Staging miss 시 input LRU를 조회한다. cache hit이면 MRU로 옮기고, 짧은 행은 staging에도 복사한다. cache miss에서는 ptr 두 개를 읽고 cache fit 여부를 계산한다. `16+6n ≤ K`인 비어 있지 않은 행은 필요한 cache eviction 후 스트리밍으로 fill한다. `6n ≤ staging`이면 staging에 보존한다. 그보다 크면 I/O scratch로 cache 또는 DRAM에서 한 조각씩 소비한다. staging을 넘는 연속 bin은 cache hit이면 on-chip 재독출만, cache에도 없으면 **edge마다** DRAM pointers와 payload를 재독출한다. staging/cache 중복 저장 시 각각의 해당 영역에 실제 사용량을 반영한다.
3. 유효 기여가 하나라도 있으면 resident 행을 pin한다. resident miss이면 DRAM index를 읽는다. 이전 partial이 있으면 길이에 맞춰 공간을 확보한 뒤 header, gene/value를 제자리 복원하고 index를 EMPTY로 갱신한다. 공간 확보 중 다른 행의 spill이 필요하면 eviction 대상 행을 끝까지 pin하고 DRAM write 및 index publish를 끝낸 뒤 해제한다. 기존 current row를 별도 full-size 버퍼에 복제하지 않는다.
4. 새로운 key를 넣기 전에 다음 행 크기를 계산한다. `row_bytes(next) ≤ A`와 `resident_other + row_bytes(next) ≤ A`가 모두 맞은 뒤 삽입한다. 부족하면 current row를 제외한 LRU에서 whole-cell eviction을 반복한다. 같은 key의 value 갱신은 occupancy를 늘리지 않는다. 현재 행 하나가 A를 초과하면 infeasible로 종료하고 실패 위치를 남기며 해당 누적 ledger는 완주 결과와 비교하지 않는다. 성공 edge가 끝나면 current row를 MRU로 둔다.
5. exact-fit은 등호까지 허용한다. 모든 sub-event에서 `cache≤K`, `resident + 예약/복원 중 공간≤A`, `staging+FIFO+scratch+control≤R`, 두 영역과 reserve의 합 `≤T`를 검사한다. spill publish 전에는 DRAM index와 on-chip 행에 같은 key가 잠시 존재할 수 있으며 각각의 위치에 계상한다. 슬롯/레코드 이동은 liveness와 free-before-reuse를 보장해야 한다.

## 4. Ledger와 최종화

Host staged 시나리오에서는 X/W/control을 patch당 한 번 적재한다. 전체 X는 모든 bin 행, linked X는 원본 edge에 등장한 bin 행을 선택하고 dense ordinal로 다시 매핑한다. empty 및 zero-only 연결 행도 보존한다. 별도 host streaming 시나리오에서만 staging 경계 자체를 바꾼다.

| 이벤트 | 조건과 횟수 | Ledger 갱신 |
| --- | --- | --- |
| H2D X | 패치당 1회 | X stride × Nₓ payload, 8(Bₓ+1) + linked 4Bₓ metadata |
| H2D schedule/header | 패치당 1회, E edge | edge stride × E + 64 B |
| DMA DRAM preload | H2D의 각 실제 segment | 동일 bytes의 DRAM write를 DMA 구간에 기록 |
| Kernel header / edge read | patch header 1회, 처리한 각 edge 1회 | 64 B 및 edge stride × 처리 edge 수, input metadata에 별도 하위 항목 |
| X DRAM miss / streaming replay | staging과 cache 모두 놓친 유효 접근마다 | 16 B row-pointer read와 X stride × n payload, empty에 payload 0. 두 pointer의 재사용은 기본안에서 생략 |
| Cache/staging hit, eviction, fill | 해당 on-chip 사건마다 | 용량 및 횟수만 기록. fill을 유발한 DRAM miss는 위 이벤트 한 건 |
| Spill index initialize/read/update | 패치당 C개 초기화. resident miss, finish·drain의 미상 cell, compaction 조회 시 read. spill, 복원 후 clear, finalize descriptor publish 시 write | 초기화 16C B, lookup/update 각각 16 B. compaction 종료 시 descriptor를 순차 커서로 소비하며 추가 clear는 하지 않는다 |
| Partial spill/reload | eviction당 1회 write, 복원당 1회 read | value vn payload, `8+4n+pad(n)` metadata. byte padding은 해당 ledger에 포함 |
| Finalize spilled row | 마지막 edge 또는 drain 시 DRAM에 남은 partial | 동일 partial read 1회 후 아래 temp write. FINAL로 index를 덮어써 별도 clear 생략 |
| Temp row write/read | 확정된 비어 있지 않은 cell마다 write 1회, compaction에서 read 1회 | 각각 vn payload + `8+4n+pad(n)` metadata, final reorder 항목 |
| CSR write | compaction 중 key당 1회, 빈 cell 포함 모든 루프에서 pointers 생성 | 최종 payload vZ, metadata `64+4Z+8(C+1)`. arrays와 header를 kernel이 쓴다 |
| DMA DRAM readback / D2H | 완성 CSR segment 당 1회 | DMA DRAM read와 PCIe D2H를 독립 ledger에 동일 CSR bytes로 기록 |

DRAM kernel total에는 초기 H2D에 따른 DMA write와 D2H에 따른 DMA read를 넣지 않는다. DMA와 PCIe를 더해 하나의 절감률을 내지 않는다. DRAM staging이 추가되는 대안은 별도의 write/read 이벤트를 추가한다. 단일 append-only DRAM allocator의 spill/temp 주소는 64-bit이며 이번 모델은 live와 할당 high-water를 함께 보고한다. arena reuse 민감도, DMA burst padding, memory line write allocation, bank conflict, host 전처리·reorder 시간 등은 독립 비용이다.

### 최종화 상태기계

- Legacy는 terminal spilled row의 마지막 write를 partial에서 빼서 final에 넣는다. B0에만 이 장부 재분류를 허용하며 실제 drain 읽기/쓰기와 혼합하지 않는다.
- B의 명시적 방식은 `finish=False`에서 마지막 edge 뒤 전 cell을 ordinal 순회하며 확정한다. Resident면 행을 출력 스트림으로 넘긴 뒤 해제한다. Nonresident면 16 B index를 읽어 spilled 상태를 확인한다. Spilled 행은 read 후 temp row로 스트리밍하며 전체 행을 SRAM에 복원할 필요가 없다.
- `finish=True`는 last edge 직후 같은 경로를 실행한다. Last가 empty/zero여도 적용한다. Edge 없는 셀은 이후 CSR compaction에서 empty로 처리한다. 미완료 resident/spilled를 검출하기 위한 종료 sweep에서 모든 nonresident descriptor를 읽는 진단 모드는 별도 계상한다. 기본 `finish=True`는 host의 last 개수와 완료 카운터를 검증하고 정상 종료 시 중복 sweep을 생략한다.
- 각 cell의 상태는 EMPTY/RESIDENT/SPILLED/FINAL(빈 행 포함)이다. 빈 행의 확정은 index에 FINAL,length=0으로 publish한다. Edge 없는 cell의 초기 EMPTY는 compaction에서 길이 0으로 인식한다. Resident rows는 확정 시 gene 순서를 정렬하고, DRAM partial은 spill할 때부터 gene 오름차순으로 저장한다. on-chip 정렬은 in-place 후보이며 scratch 및 FIFO 내에서 스트리밍한다.
- Temp record는 완료 순서로 쓰고 index의 FINAL 주소로 찾는다. Compaction은 cell ordinal 순서로 모든 C index를 읽어 temp record를 순차 read하고 최종 CSR arrays로 변환한다. Prefix sum은 controller의 running nnz counter로 만들고 빈 cell에서는 이전 pointer를 반복한다. 초기 pointer와 종료 sentinel까지 총 C+1개를 쓴다. 각 유효 output key는 최종 CSR에 한 번만 확정한다. index는 완료 뒤 소비된 descriptor로 취급하며 resident/spilled live 상태는 0이다.
- Direct finalization은 host가 예측한 **동일 수치 정책의 정확한 최종 row offset/length**와 호환되는 CSR split arrays에 마지막 spill이 이미 들어간 경우, 유일한 최종 version·정렬·값/flag 의미·주소 ownership을 입증한 뒤 별도 시나리오로 허용한다. CSR pointers/header 및 필요한 주소표·제어 비용은 여전히 기록한다. 기본 headered interleaving row 또는 완료 순서 append는 주소/레이아웃 호환이 성립하지 않는다.

## 5. 설정 기반 비교

| 단계 | 정책과 대조 |
| --- | --- |
| A | 보존된 Phase 1 Legacy. 28개 조건의 기록을 계속 참조 |
| B0 | 동일 Legacy 입력과 8B payload, free staging, 구조 overhead 생략, whole-row LRU, terminal spill reclassification. 동일 28개 조건에서 A와 대조 |
| B1 | 먼저 Legacy/C 입력 교체만 하고 8B baseline을 연결한다. 다음에 C support를 고정해 X/누적/출력 폭을 하나씩 바꾼다. B1은 metadata와 reserve 생략, 출력 분류는 B0 유지 |
| B2 | 필드 metadata ledger, 용량 회계, staging/replay 및 reserve를 차례로 토글한다. B2의 terminal 재분류는 이전 단계와의 합성 비교 전용이며 배포 경로의 ledger로 해석하지 않는다 |
| B3 | 동일 B2 설정에서 먼저 `finish=False` 명시적 drain을 적용한 뒤 같은 출력 경로로 finish=True를 비교한다. Direct finalization은 별도 대안 |
| C | 공용 입력 및 ledger 스키마를 유지하면서 교체 단위를 key-slot으로 바꾼다. 같은 format/finish에서 FIFO/LRU 및 slot metadata 차이를 보고한다 |

Full을 주 비교, reference를 회귀로 둔다. row/tile16/tile32/tile64/cell은 기본 f=0, cell+LRU는 f=25%로 주 비교하며 cell baseline과 12.5/50%를 함께 둔다. 필요 시 같은 f에서 비-cell 순서도 실행해 순서와 cache 효과를 분리한다. F18/F23/FP32 지원집합 차이를 폭 효과에 섞기 전에 고정 support 비교를 우선한다. EXP-011 6B replay 상한은 linked payload를 전부 replay하는 기준이다. 실제 adjacency/cache 및 전체 계층 ledger의 절감률과 함께 비교하되 각각의 분모를 표시한다.

## 6. 손계산 검증

### 대표 fixture — spill/reload, 조기 해제, 완료 순서 역전

행 A=cell0, B=cell1. Bin a=(g0,1), b=(g0,2), c=(g1,7), e=빈 행. packed F18, fixture cap A=24 B, cache K=22 B, staging 6 B, scratch/FIFO는 기본과 동일한 독립 fixture 설정이다. 1-key accumulator는 `16+ceil(62/8)=24 B`, cache 한 엔트리 행은 `16+6=22 B`. 외부 1-key record는 value 4 B + header/gene 12 B. a와 b는 unity, c의 양수 weight는 q=0으로 내려간다. e는 weight=0이 아닌 빈 입력이다. `finish=True`이며 last는 주어진 순서의 마지막 edge에서 판단한다.

| # | edge | 이벤트 | Accumulator peak → 종료 B | Cache end B | Staging end B |
| --- | --- | --- | ---: | ---: | ---: |
| 1 | a→A | X miss, A index miss, A 생성 | 24→24 | 22 | 6 |
| 2 | a→B | 공유 bin staging hit, B index miss, A spill, B 생성 | 24→24 | 22 | 6 |
| 3 | b→B | X miss, a cache eviction, g0 중복 기여 누적 | 24→24 | 22 | 6 |
| 4 | a→A | X miss, b cache eviction, A index hit, B spill 후 A reload, A index clear, 중복 기여 누적 | 24→24 | 22 | 6 |
| 5 | c→B last | q=0으로 X 생략, B partial read 후 B temp record 확정, A 유지 | 24→24 | 22 | 0 |
| 6 | e→A last | X miss, empty라 payload 0, A resident temp record 확정 | 24→0 | 22 | 0 |
| drain | compaction | A/B index read, A→B 순서로 temp read 및 CSR write | 0→0 | 22 | 0 |

최종 CSR은 pointers `[0,1,2]`, indices `[0,0]`, values `[2<<18,3<<18]`, overflow 0이다. Resident와 spilled의 live 수는 0이며 compaction 뒤 cache를 버린다. 값은 unpacked 표현으로 적었다.

| 경계 / 항목 | 손계산 |
| --- | ---: |
| H2D X | 3×6 payload + 5×8 pointers + 4×4 map = 74 B |
| H2D schedule/header | 6×12+64 = 136 B |
| DMA preload | 210 B |
| Kernel input | header/schedule 136 B + X metadata 4×16 B + X payload 3×6 B = 218 B |
| Partial write / read 각각 | 2×4 payload + 2×12 metadata = 32 B |
| Temp write / read 각각 | 2×4 payload + 2×12 metadata = 32 B |
| DRAM index | 2×16 초기화 + 6×16 read + 5×16 update = 208 B |
| Final CSR write | 8 payload + 8 indices + 24 pointers + 64 header = 104 B |
| Kernel DRAM total | 658 B |
| DMA readback 및 PCIe D2H | 각 104 B |

Index read 6건은 edge 1/2/4/5와 compaction A/B다. Update 5건은 A/B spill과 A restore clear, B/A FINAL publish다. 이 fixture는 적재 시 linked bin map을 포함한다. c는 zero-only라 C support와 quantized support가 다르며 e는 마지막 empty edge의 완료 규칙을 검증한다.

### 추가 fixture와 판정

| Fixture | 입력 조건 및 기대 |
| --- | --- |
| 비인접 cache hit/LRU | 1-entry bin a,b,c, K=44 B 및 staging 6 B에서 a,b,a,c,b. DRAM miss a,b,c,b 네 번, cache hit a 한 번, eviction b→a 두 번. X 24 B payload/64 B pointers. cache peak 44 B |
| Oversized X exact bound | K=22, staging 6에서 두 X entry의 같은 bin 연속 2회. K와 staging 모두 초과하며 edge별 12 B payload+16 B ptr을 읽어 합 56 B. K=28에서 정확히 fit하므로 두 번째는 cache hit, DRAM 합 28 B. staging 12로 늘리고 K=0이면 adjacency로 동일 합 28 B |
| Acc exact/oversize | F18 cell의 1-key row 24 B는 A=24에 정확히 fit. 두 번째 distinct key를 만나면 32 B가 필요해 infeasible. A=32에서는 exact fit. 중복 g0는 cap을 바꾸지 않는다 |
| Empty / zero weight / q=0 | empty 첫 edge는 ptr 16 B와 payload 0, 0 weight와 양자화 q=0은 X ledger 0. 빈 출력은 pointers 및 header만 쓰고 temp 0 B. original edges 및 완료 상태는 유지 |
| Last 재계산/finish=False | 대표 순서에서 c/e의 위치를 바꿔 last를 재계산한다. 새 last만 완료를 유발해야 한다. 원래 순서에 finish=False를 적용하면 end-of-schedule까지 A resident, B spilled이며 drain에서 partial read 1회 및 두 temp write. finish=True 기록과 별도로 대조 |
| Overflow 보존 | F18 행의 기존 g0=(2^29−2, flag=0)에 정수 기여 3을 더하면 (2^29−1,1), spill/reload 이후 기여 0을 더해도 flag=1. 외부 4 B word는 `0x3fffffff`. F23도 35-bit state의 8 B 왕복을 별도 확인 |
| Direct 허용/거절 | 한 행의 고정 sorted CSR offset과 길이를 확보해 terminal spill이 최종 배열 원소 위치로 직접 쓰인 경우 중간 record와 추가 data copy가 0. 대표 fixture의 headered DRAM records는 주소/형식 불일치로 direct 경로를 거절하고 2회 temp read/write를 유지 |
| Unity 경계 | F18 ties-to-even에서 정확한 1 및 `1−2^-20`은 산술상 bypass 가능하되 flag가 다르다. `2^-19`는 q=0, `3×2^-19`는 q=2. `w>1` 입력은 후보 설정에서 실패 사유가 기록돼야 한다 |

Support-only 검증은 방문 edge, contribution key, membership, nnz 및 ledger를 비교한다. Value 검증은 fixture의 별도 정수 산술 oracle로 rounding, 누적, overflow flag 및 spill 후 복원값을 검사한다. 팀원 PE와 bit-exact 판정은 합의된 인터페이스 및 수치 규칙 확인 뒤의 일이다.

## 7. 실행량·파일 계획 및 검토 지점

### Phase 3A 보완

- `ordered_direct_csr` 후보는 완료 ordinal을 검사하고, 다음 ordinal의 행만 running nnz 위치로 확정한다. edge가 없는 cell과 확인된 빈 cell은 pointer를 반복한다. 완료 순서가 어긋나는 경우에는 실행 전 조건을 거절하거나 별도 buffering 정책을 모델링해야 한다. indices와 values는 주소가 겹치지 않는 영역을 최대 출력 nnz 상한으로 예약하며, 실제 길이·offset과 끝 pointer로 회수 범위를 결정한다. SRAM에 resident인 행을 순서대로 확정할 수 있으면 temp record와 해당 temp index publish/read를 생략한다. Spilled 행의 lookup과 partial read는 계속 필요하다. 정확한 최종 offset에 이미 기록한 행을 재사용하는 `direct_if_proven`과 독립된 후보다. 두 경로는 Phase 3A에서 비활성화한다.
- B의 주소 폭은 가변 행 arena에 들어갈 수 있는 최대 논리 값 슬롯 수에서 유도한 추정이다. C는 고정 key-slot 주소를 사용한다. Python 상태 컨테이너의 내부 객체 주소와 독립적이다. Resident 행을 pin하고 eviction을 커밋한 뒤 reload/성장 공간을 예약한다. 정렬·이동은 제한된 scratch로 가능하다고 가정하며 추가 전체 행 buffer를 용량에 넣지 않는 이상화다.
- DRAM은 입력 구간 뒤에 cell ordinal로 접근하는 index 구간을 둔다. spill과 temp는 독립된 논리 append arena이며 레코드 시작 주소를 8 B로 올린다. 영역 간 충돌을 피하도록 최대 레코드와 최대 할당 횟수로 base를 분리한다. CSR header/pointer/indices/values는 뒤의 분리된 주소 영역에 배치하고 실제 nnz만 쓰거나 회수한다. 예약 주소 범위, append high-water 및 실제 traffic은 별개다.
- Unity bypass는 q 필드를 0으로 canonicalize한다. F18/F23에서 최대 u16 count로 unity를 펼친 곱은 34/39 bit, 최대 누적값과의 합은 35/40 bit에 들어간다. 포화 경계의 등호에서는 overflow를 새로 세우지 않는다.

### 구현 계획

patch_3_2 full은 schedule당 약 17만 edge와 최대 440만 raw contribution, reference는 동일 edge와 약 13.5만 contribution이다. 예산 4개 × (기본 무캐시 5순서 + cell 캐시 3비율) = format·finish·feature 모드당 32개 시나리오다. 3개 값 포맷 × 2개 finish × 2개 모드를 전개하면 patch당 384개이며 전부 실행하면 변수당 중복 비용이 크다. 먼저 B0 28개 및 소형 fixture, 이후 patch_3_2에서 주 후보 하나와 32개 예산/순서, 필요한 경우 폭과 정밀도 민감도를 단계별로 확장한다. 예비 실행으로 event 처리량과 infeasible을 확인한 후 4개 개발 패치 범위를 산정한다. 실제 시간 추정값은 아직 없다.

CountSource 읽기, canonicalization 및 Assignment C는 patch당 한 번 수행하고, 각 순서의 edge permutation 및 last는 시나리오 간 재사용한다. X entry 길이·수치 support 마스크는 포맷별로 재사용한다. 각 정책의 resident/cache/ledger는 매번 초기화한다. 대표 fixture는 이벤트별 trace를 보존하고 실제 패치는 집계·peak·실패 좌표(ordinal)만 보존한다. 이벤트별 Python 객체 생성을 피하고 sparse 행과 compact ordinal을 사용하되, 변수별 계상 근거는 유지한다. prefix/행 상태가 같은 경우 외에는 여러 예산의 결과를 공유하지 않는다.

향후 파일 후보는 `formats.json`(검토 후 고정 설정), `formats.py`(검증 및 size 산식), `workload.py`(공통 입력/순서), `ledger.py`(이벤트와 경계), `whole_cell.py`(B 상태기계), `run.py`(CLI/시나리오), `test_model_b.py`(독립 fixture)다. C의 `key_slot.py`는 후속 단계다. EXP-013 그룹화와 평가 패치 튜닝은 별도 연구 단계다.

우선 검토할 설계 결정은 ① 입력과 수치 정책 고정 방법, ② DRAM index 접근·temp CSR compaction의 기본 비용, ③ 1,600 B reserve와 on-chip arena compaction 가정, ④ 조기 해제와 출력 레이아웃의 ablation 순서다. 이 모델의 트래픽은 논리적 예측이며 DMA 버스트, BRAM 단편화, 제어 타이밍과 실제 FPGA 성능·전력 검증은 별도다.
