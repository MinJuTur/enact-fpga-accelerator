# EXP-014 논문 및 발표 문안

## IEEE 본문용 영문 요약

For spatial transcriptomics bin-to-cell aggregation, we retain the B3 cell-ordered schedule and reduce the input footprint by narrowing the feature index and linked-row offset. The C3 format stores a 16-bit feature ordinal and a 16-bit count in four bytes and uses 32-bit entry offsets. The kernel model reads the compact representation from device DRAM and retains the existing six-byte decoded row cache. Across four development and five held-out patches from one colorectal tissue specimen, C3 reduced measured packed input size by 31.36% in aggregate. At 64 and 512 KiB of total on-chip memory, trace-based logical kernel DRAM traffic decreased by 16.06–16.69% and 15.96–16.62%, respectively, relative to B0. Decoded F18 results matched an independent integer CSR reference for all five held-out C3 packets. The selected fixed-width layout trades a smaller byte reduction than variable-length C7 for simpler address computation and decoding. These results report serialized bytes and modeled traffic. Device throughput and energy remain unmeasured.

## 상세 근거용 영문

**Motivation and workload.** B3 already shares linked expression rows across schedule edges and reuses decoded rows in a whole-row cache. EXP-014 isolates the incremental benefit of narrowing fields for the 18,085-feature workload. The range check applies to ordinal indices and directory offsets.

**Representation and method.** C3 reuses the 64-byte header, 32-bit linked map, and 12-byte fixed-width edge. Gene and pointer widths fall back independently. The layout is packed and little-endian. We compared actual packet lengths and accounted for logical reads and writes using B3 value access traces. B0 uses the original SRAM partition. C3 reserves 96 additional bytes for decoder state within the same total SRAM budget. The cache holds the same decoded six-byte entries.

**Correctness.** Round-trip validation preserved linked CSR structures, quantized weights and flags, and the B3 edge sequence. The combined audit includes 94 actual packets and 23 direct F18 decoded-packet CSR evaluations. The integer oracle independently computes rounding from the source weight and checks output structure, values and sticky overflow. The lossless guarantee covers the quantized representation. F23 was evaluated for input-format sensitivity.

**Traffic and trade-offs.** The equal-patch mean packed H2D reduction was 31.13%, and the byte-weighted reductions were 31.23% on development and 31.51% on held-out patches. C7 reduced packet size further with a variable-length schedule. Its observed encoding median was approximately 0.20 ms lower than C3 on development patch `patch_5_5`. The repeated timing differences crossed the conditional break-even bound on held-out patches `patch_6_0` and `patch_4_5`. A gene-delta alternative showed an additional projected size benefit on `patch_5_5` and remained outside implementation scope.

**Limitations.** The held-out patches come from the same tissue specimen. Memory capacity is evaluated under a single-ingress-beat model. The map and alignment results are logical sensitivities. Actual arbitration, backpressure, DRAM transactions, decoder throughput, and total system latency remain open.

## 1~2분 발표 문안

“EXP-013에서 고른 B3는 세포 순서대로 edge를 처리하고, 한 세포가 끝나면 canonical CSR로 바로 내보냅니다. EXP-014에서는 이 스케줄을 유지하면서 이동하는 입력의 폭을 줄였습니다.

기존 X entry는 gene 인덱스 4바이트와 count 2바이트를 합쳐 6바이트입니다. 이 실험의 gene ordinal은 18,085개 feature 위치를 나타내므로 16비트로 표현할 수 있습니다. 그래서 C3는 두 필드를 각각 2바이트로 저장합니다. 행 포인터도 64비트 대신 32비트 entry offset으로 저장하고, 범위를 넘으면 해당 필드만 넓힙니다. C3 패킷은 FPGA DRAM에 압축 상태로 둔다는 모델이고, 필요한 행은 복원해 기존 6바이트 캐시에 넣습니다.

개발 네 패치와 보류 다섯 패치를 합치면 실제 H2D 패킷이 31.36% 줄었습니다. 64와 512 KiB 예산의 논리 kernel DRAM 트래픽은 약 16% 줄었습니다. 보류 C3 패킷에서 직접 복원한 F18 CSR과 독립 정수 기준도 일치했습니다. C7은 더 작은 패킷을 만들지만 가변폭 schedule을 읽어야 합니다. 지금 근거에서는 고정폭으로 주소를 바로 계산할 수 있는 C3를 기본으로 선택했습니다. 이 수치는 실제 직렬화 바이트와 논리 접근량이며, FPGA의 처리량이나 속도는 후속 검증 항목입니다.”

발표 순서는 6→4 B entry 및 u64→u32 pointer 도식, [H2D 그림](final/h2d.svg), [논리 kernel 그림](final/kernel.svg)을 권장한다. 선택 근거를 질문받으면 [trade-off](final/trade-off.svg)와 [개발 ablation](final/ablation.svg)을 보여준다.
