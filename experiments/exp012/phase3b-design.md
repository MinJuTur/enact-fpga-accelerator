# EXP-012 Phase 3B-1 보완

기준 HEAD `38ef093901eaecfe61838f0aeb1ff6b68f5a9c94`. [Phase 2 설계](phase2-design.md)와 검토 당시 후보 JSON은 이력으로 유지한다.

## 지표와 비교 조건

| 단계 | 설정 차이 | 비교 필드 |
| --- | --- | --- |
| B0 | Legacy 입력 및 처리 | 기존 `traffic` 5개 필드 |
| B1 | Assignment C와 폭 변경, 같은 support | 합성 `traffic`, terminal reprice 별도 표시 |
| B2a | B1 형식 조합에 off-chip metadata ledger 추가. 무제한 adjacency 및 payload-only on-chip 예산 | 합성 `accounted_kernel_bytes`, payload/metadata 분리 |
| B2b | B2a에 cache/accumulator descriptor 및 bit-packed row size 추가 | 합성 ledger 및 occupancy |
| B2c | B2b에 reserve와 staging 한계·replay 추가 | 합성 ledger 및 occupancy |
| B3a / B3b | 동일 B2c 구성, 명시적 CSR. B3b에서만 last-edge early finish | `kernel_dram_total_bytes` |

B2a/b의 staging 가정은 효과 분리용이다. B2c의 terminal spill 재분류도 합성 비교다. B3에는 부분 합계 `traffic`을 내보내지 않는다. `accounted_kernel_bytes`는 기존 출력 호환 필드이며 B3에서 공식 kernel 필드와 같다. PCIe H2D·D2H와 DRAM DMA preload·readback은 각각 별도다. Kernel total은 kernel payload와 metadata의 합으로 대조한다.

## 순차 CSR

B3의 기본은 여전히 `temp_rows_then_csr`다. `ordered_direct_csr`는 실행 전에 실제 cell ordinal이 비감소 순서인지 및 last 표시가 permutation의 실제 마지막 edge와 일치하는지 확인한다. 순서가 맞지 않으면 거절한다. 조기 해제에서 cell의 마지막 edge가 empty 또는 q=0이어도 행을 확정한다. 미연결 cell과 중간·후행 빈 행은 pointer를 반복한다. 조기 해제 없이 DRAM에 spill된 행은 index lookup, partial read 및 descriptor clear가 필요하다.

Cell ordinal과 running nnz를 사용해 분리 예약한 CSR arrays의 logical output 위치를 검사한다. 최대 예약 상한은 전체 cell 수 × feature 수이며 회수는 실제 nnz 길이에 한한다. Temp write/read와 CSR compaction용 index scan을 생략한다. 직접 resident/empty 행은 FINAL index publish도 생략한다. 공통 spill directory의 초기화 및 first-touch 조회는 정책 차이를 분리하기 위해 두 경로에 동일하게 둔다. `direct_if_proven`은 비활성화된 별도 후보다.

## 검증과 용량

일반 Assignment C CLI는 원본 H5와 4개 CSV의 SHA-256을 EXP-011과 대조하고 입력 특성도 비교한다. ID 또는 feature 문자열 대신 순서 있는 ID/위치 해시만 내보낸다. CSR과 schedule/last 해시는 고정 little-endian dtype을 사용하며 support-only 검증에는 값·overflow가 없다. Value 모드는 독립 oracle로 nearest-even, FP32 연산 또는 고정소수점 포화·sticky flag 및 support를 비교한다. 정수 출력 오차 단위는 저장 스케일의 정수 tick이다. 입력 로더의 기존 EXP-010/011 코드는 보존한다.

DRAM의 예약 주소 span과 append-only record high-water, 헤더·정렬을 포함한 compact region footprint, 동시 논리 live payload/metadata peak를 각각 기록한다. Live bytes에는 주소 간격 및 record 간 정렬 빈 공간이 없으며 compact footprint에는 정렬과 append-only 누적분이 포함된다. 둘 다 실제 FPGA 물리 할당량을 검증한 값은 아니다. On-chip arena compaction과 scratch/FIFO 조각 이동은 이상화하며 cycle-level stall, 포트 충돌 및 BRAM 단편화는 모델 밖이다.
