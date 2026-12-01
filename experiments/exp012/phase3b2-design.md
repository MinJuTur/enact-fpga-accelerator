# EXP-012 Phase 3B-2 — Model C

기준 브랜치 `exp/012-memory-traffic`, HEAD `38ef093901eaecfe61838f0aeb1ff6b68f5a9c94`. [Phase 3B-1의 Model B](phase3b-design.md)와 동일한 입력, 산술, DRAM 경계, cache 및 reserve를 사용한다. Model B의 ordered direct CSR은 cell baseline으로 보존한다.

## 슬롯, 주소 및 교체

논리 key는 (cell ordinal, feature ordinal)이다. Host가 이를 canonical CSR 순번으로 일대일 부호화하므로 FPGA 슬롯과 partial에는 8 B key ID 하나만 저장한다.

| 구조 | 필드와 비용 |
| --- | --- |
| FPGA on-chip slot | key ID u64, F18 30bit/F23 35bit/FP32 32bit state를 각각 4/5/4 B로 반올림, valid u8, prev/next u32 2개, 8 B stride 정렬. 세 형식 모두 24 B |
| Key 탐색과 free list | 상주 키는 위 배열의 valid와 key ID를 검색한다. 별도 on-chip lookup table은 두지 않는다. Free slot의 next를 free list 링크로 재사용하고, free/replacement의 head/tail은 공통 제어 reserve에 포함한다 |
| DRAM spill index | CSR 순번으로 직접 주소 계산, u64 record address, u8 live flag, padding 7 B. output key마다 16 B 초기화. 상주 miss 및 spilled drain마다 16 B read. spill publish/restore clear마다 16 B write |
| DRAM partial | u64 key ID와 값/overflow 4 B 또는 8 B. 전송은 12/16 B, append record stride는 16 B. 추가 주소 간격은 트래픽에 포함하지 않는다 |
| Host → FPGA 순서 metadata | 기존 edge 형식과 64 B header, 유효 contribution마다 u64 word. 하위 1 bit는 last, 상위 63 bit는 CSR 순번. Scan이 X row의 길이와 edge active 상태를 사용하므로 edge별 contribution pointer 배열은 host 전용 |
| 출력 | Host가 정확한 u64 CSR row pointer와 u32 indices를 한 번 적재한다. Kernel은 각 CSR value 위치에 값/flag만 직접 쓰고 64 B 최종 header를 기록한다. Temp 레코드는 없다 |

Header 후보의 8개 u64는 X bin 수/entry 수, cell 수/feature 수, edge 수, contribution 수, 출력 key 수, 형식/옵션 word다. 영역 위치는 위 값 및 레이아웃에서 계산한다. Support-only edge는 양수 여부를 flag로 전달한다. X의 gene/count를 contribution word에 중복 저장하지 않는다. 주소표 초기화와 preloaded CSR metadata는 각각 kernel DRAM index write와 H2D/DMA preload에 귀속된다. Host CSR pointer/indices 배열은 D2H 최종 출력에도 포함한다.

기본 예산 T는 64/128/256/512 KiB이고 공통 reserve R=1,600 B 및 cache 비율을 먼저 반영한다. `U=T−R`, `K=floor(U·f)`, `A=U−K`, budget 슬롯 수는 `floor(A/24)`다. 고정 슬롯 경로는 요청 슬롯 수가 budget 슬롯 수 이하인지 확인하고 초과하거나 actual=0이면 infeasible로 반환한다. 슬롯 주소 폭은 `max(1, ceil(log2(actual)))`, PE word는 `16 + q_width + 4 + address_bits`다. 4,096 슬롯 비교는 별도의 고정 슬롯 정책이며 EXP-017 수치를 대조하지 않았다.

FIFO는 입장 순서만 변경하고 hit를 이동시키지 않는다. LRU는 hit를 MRU로 옮긴다. Miss에는 index를 확인하고, 필요하면 victim을 먼저 write/publish한 뒤 슬롯을 해제한다. Incoming slot을 예약한 후 spill 값을 복원하고 index를 clear한다. 마지막 기여 직후에는 바로 출력한 뒤 슬롯을 해제한다. Early가 꺼진 경우에는 drain에서 spilled 값을 scratch/FIFO로 전달하며, 해당 key에 추가 누적 슬롯은 필요 없다. Software의 dict/OrderedDict/free list 및 출력 ownership 추적은 모델 자료구조다. 논리 슬롯의 검색 지연, 포트/병렬 탐색 비용, 실제 BRAM 배치, cycle-level stall은 측정하지 않았다.

## Host symbolic scatter와 last

한 번 입력 스케줄을 순회해 실제 유효 contribution의 key와 마지막 사용 위치를 만들고 key를 (cell,feature) 순서로 정렬한다. Float64 support는 양수 weight, value 모드는 공유 layout의 F18/F23/FP32 변환 결과로 activity를 선택한다. q=0이나 원본 weight=0은 기여를 만들지 않으며 empty bin은 contribution word를 만들지 않는다. Edge 순서에는 이 edge들 역시 남는다. Host 계획의 software elapsed time, 길이, 해시, 전송 배열 바이트를 기록한다. 계획 수행량은 edge와 contribution을 순회하고 고유 key를 정렬하는 비용이다. Host Python 객체의 물리 메모리나 FPGA host 전처리 시간 추정으로 해석하지 않는다.

두 순서 정책 모두 같은 canonical CSR index를 사용한다. Kernel update는 확정된 ordinal을 다시 처리하지 못하게 검증한다. 각 유효 key 위치에 값이 한 번 기록된다. CSR position이 비연속일 수 있으므로 본 모델은 논리 바이트만 보고하며 random scatter의 transaction amplification과 DMA burst padding은 별도다. 총 주소 span, append high-water, compact footprint, 동시 live peak를 각각 표시한다.

Model B와 비교할 때는 공통 입력/순서/수치 모드/총예산에서 CSR 동일성을 먼저 확인한다. C의 contribution metadata와 host CSR preload, B의 temp/compaction, 두 모델의 index와 partial 비용을 항목별로 제시한다. 전체 kernel 바이트 차이를 교체 단위 단독 효과로 해석하지 않는다.

## 1-slot 손계산 fixture

F18 value, cell 0, bin rows `[[1,1],[2,0],[0,3]]`, edge 세 개는 bin 순서대로 unity, FIFO, early. 슬롯 1개 exact fit 24 B. A=(0,0), B=(0,1).

1. Edge 1의 A는 입장하고 B가 입장할 때 A가 spill된다.
2. Edge 2에서 B를 spill하고 A를 reload한다. A를 누적한 뒤 last에 786,432를 기록하고 슬롯을 해제한다.
3. Edge 3에서 B를 reload해 1,048,576을 기록하고 해제한다.

| 구간 | 독립 기대 산식 |
| --- | ---: |
| H2D X | 24 payload + 32 row pointer + 12 linked map = 68 B |
| H2D schedule/CSR | 64 header + 36 edges + 32 contribution words + 16 CSR pointer + 8 indices = 156 B |
| Kernel 입력·순서 | 64 header + 36 edge + 48 X pointer + 24 X payload + 32 contribution words = 204 B |
| Kernel index | 32 init + 64 read + 64 update = 160 B |
| Kernel partial | read/write 각각 2 × (4 value + 8 key) = 합계 48 B |
| Kernel 출력 | 64 header + 8 values = 72 B |
| 최종 계층 합 | H2D 224 B, kernel DRAM 484 B, D2H 96 B |

CSR pointers `[0,2]`, indices `[0,1]`, values `[786432,1048576]`다. Peak는 슬롯 1개이며 spill append high-water는 32 B다.
