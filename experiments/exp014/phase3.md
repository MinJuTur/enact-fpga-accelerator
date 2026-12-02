# EXP-014 Phase 3 — 압축 패킷과 검증 명세

Phase 2의 기준과 비용 모델을 계승한다. EXP-014 비교군 B0는 EXP-012의 legacy B0와 별개다. Assignment C, full 18,085 features, u16 count, B3 순서, packed linked X 및 early finish를 고정했다. F18/I11을 주 산술, F23/I11을 입력 형식 민감도로 다룬다. 두 정밀도와 PE 인터페이스는 팀 합의 전 후보다. 무손실 복원의 대상은 양자화 q/flag와 X, edge 순서 및 기여다. 원래 FP64 weight와 zero provenance는 wire payload의 일부가 아니다.

| 형식 | X entry | Row pointer | Schedule |
| --- | --- | --- | --- |
| B0 | u32 gene + u16 count | u64 | S0 |
| C1 | u16 gene + u16 count | u64 | S0 |
| C2 | u32 gene + u16 count | u32 | S0 |
| C3 | u16 gene + u16 count | u32 | S0 |
| C4 | u32 gene + u16 count | u64 | S1 |
| C5 | u32 gene + u16 count | u64 | S2 |
| C6 | u32 gene + u16 count | u64 | S3 |
| C7 | u16 gene + u16 count | u32 | S3 |

## wire v2와 주소 규칙

B0의 [v1 wire](phase2.md)는 바이트 단위로 유지한다. 다른 조합의 v2도 64 B 헤더다. 이전 예약 6 B를 format u8, zero u8, run count u32로 사용한다. Header의 little-endian layout은 다음과 같다.

| Byte offset | 필드 |
| --- | --- |
| 0 | ASCII `ENACTX01` 8 B |
| 8, 9 | version u8, fraction bits u8(18/23) |
| 10 | Format u8. bit 0 u16 gene, bit 1 u32 pointer, bits 2–3 S0–S3, bits 4–7 예약 0 |
| 11, 12 | zero u8, run count u32. S0/S1의 run count는 0 |
| 16–63 | u64 original bin 수, cell 수, feature 수, linked row 수 R, entry 수 N, edge 수 E |

섹션 순서는 header, sorted u32 linked map, pointer, X entry, schedule이다. 시작 위치는 각각 0, 64, 64+4R, 64+4R+(R+1)P, 64+4R+(R+1)P+NX다. P는 pointer 폭, X는 entry stride다. 마지막 section 길이는 packet 길이에서 앞 section을 뺀 값이며, stream parser가 정확히 E개와 선언된 run 수를 소비했는지 확인한다. 별도 offset/length 배열을 추가하지 않는다. Wire는 packed이며 section·row padding은 0이다. CSV의 16/64 B 민감도는 각 section end를 올림한 저장 표현이다. 레코드마다 16/64 B로 올리면 예를 들어 X1 entry가 각각 4 B에서 16/64 B로 커진다. 본 비교는 record마다 정렬하는 경우를 채택하지 않는다. DMA block 분할과 실제 burst 처리의 비용은 Phase 4 이후 인터페이스 결정 사항이다.

Map 인덱스는 dense linked row, 값은 원래 bin ordinal이다. Edge는 원래 bin ordinal을 유지한다. Pointer는 entry offset이며 첫 값 0, 비감소, 마지막 N이어야 한다. 연속해 같은 offset은 빈 row를 표현한다. Row의 시작 byte 주소는 `entry_base + stride * offset`이다. 곱과 합을 넓게 계산하고 u64 한계를 검사한다. Gene 축소는 feature 차원 ≤65,536과 실제 최대 index ≤65,535를 검증한 뒤 수행한다. Count는 원본 workload에서 1~65,535를 검사한다. Pointer 축소는 monotonic 검증 뒤 최대 offset ≤2³²−1일 때 수행한다. 두 축의 fallback은 독립적이며 실제 선택이 identifier에 담긴다. 둘 다 넓은 폭이고 S0이면 v1으로 복귀한다. Feature 문자열과 full ordinal의 매핑은 변경하지 않는다.

Schedule은 S0에서 `bin:u32, cell:u32, q:u24, flags:u8`이다. S1은 flags를 q 앞에 두고 unity일 때 q를 생략한다. S2는 각 nonempty cell의 `cell:u32, count:u32` 뒤에 `bin:u32, q:u24, flags:u8`을 count번 쓴다. S3는 같은 run header 뒤에 `bin:u32, flags:u8, [q:u24]`를 쓴다. Run은 strictly increasing, 길이는 1~2³²−1이고 edge 합과 last가 반드시 일치한다. 빈 cell은 ordinal gap과 전체 cell 수로 복원한다. Exact/rounded unity는 각각 flag bit 0/1, last는 bit 2다. 두 unity flag가 없을 때 q=0도 3 B로 전송한다. 구조 위반, 미지원 identifier, 예약 비트, 길이 초과·부족, 잘못된 row 및 last는 오류다. 구조가 유효한 bitlevel 손상도 있을 수 있어 독립 source audit를 별도로 수행한다.

## 디코더 모델과 메모리 비용

Python 전체 복원기는 narrow X를 canonical 배열로 확장하고 CSR 결과를 검증한다. 별도 schedule iterator는 chunk 가운데서 끊긴 field를 복원한다. 현재 chunk view 및 최대 8 B 부분 필드로 `run header → IDs → flag/q → edge`를 순차 해석한다. 게이트 수준 FIFO 제어·backpressure·RTL timing은 모델링하지 않았다. X는 고정 stride이며 packet-backed 모델이 linked map과 pointer를 읽고, 실제 packet byte offset에서 miss row를 찾아 복원된 entry를 대조한다. FPGA는 row 전체 scratch 없이 entry 단위 zero extension을 할 수 있다.

| 논리 상태 또는 buffer | 보수적 크기와 사용 시점 |
| --- | --- |
| Schedule cursor/end, cell, 남은 edge, 전체 남은 edge/run, 정밀도/format, q/flags, parser tag, bin | 47 B 내외. Row 처리 중 run 및 진행 상태를 유지한다. |
| Row base·두 pointer의 u64 주소 산술, map 검색 lo/hi/mid u32 | 36 B 내외. Cache miss에서만 쓰지만 schedule의 진행 상태와 동시에 live다. |
| 제어 배정 | 위 약 83 B를 96 B 논리 배정으로 올린다. 기존 control 128 B와의 레지스터 통합은 RTL에서 확인할 항목이다. |
| 입력 또는 DRAM beat 64 B, 부분 field 8 B, decoded edge/entry 출력 최대 12 B, 기존 model transfer 16 B | 단일 입력 beat를 공유하고 다른 burst는 backpressure로 막는 경우 100 B 동시 footprint로 기존 128 B I/O scratch 안에 들어간다. Chunk view는 호스트 copy 비용과 별개다. |
| Output FIFO, staging, PE scratch | 기존 256/1,024/64 B 유지. Row decoder가 forward/cache fill할 때 decoded 6 B entry만 적재한다. 입력·출력 double buffering을 추가하면 peak를 다시 계산한다. |

기본 논리 비교는 기존 총 64/512 KiB, reserve 1,600 B, cache/accumulator 15,984/47,952 B와 130,672/392,016 B를 유지한다. 단일 beat·소형 staging은 위 scratch 산정의 가정이다. 기존 control에 레지스터를 합칠 수 있는지는 미검증이다. 96 B를 독립 제어로 예약하는 보수적 배치는 reserve 1,696 B와 cache/accumulator 15,960/47,880 B 또는 130,648/391,944 B다. 대표 F18의 확인된 누적 peak는 이보다 작다. 이 작은 cache에서 hit/miss와 트래픽은 다시 검증해야 하므로 기본 형식 효과에는 반영하지 않았다. 4 B cache는 별도 확장 실험이다.

## 전송 경계

- **A**는 H2D에 실제 압축 packet 크기, preload와 kernel에 기존 형식을 사용한다. 바로 복원하면 압축본의 중간 DRAM I/O가 0이라는 설계 가정이다. 압축본을 DRAM에 먼저 저장하면 추가 write+read는 2×H2D, 최대 입력 영역 합은 compressed+expanded다. B0에 이 staging 시나리오를 선택할 필요는 없다.
- **B**는 encoded packet을 preload에 그대로 쓰고 schedule은 순차 해석한다. 접근 검증은 patch_3_2 F18 B0와 C7의 64/512 KiB에서 같은 WholeCell decoded-footprint cache 모델로 수행한다. Oversized row는 staging에 세우지 않으며 다음 접근에 resident cache 여부로 재읽기를 결정한다. Row size는 기존 모델의 control plane에 노출된다는 가정을 유지하고 miss에서 실제 packet pointer 두 개를 별도로 대조한다. 이 control plane의 row size 제공 구현은 후속 검증 대상이다.
- 기존 EXP-013 ledger는 map 읽기를 따로 부과하지 않는다. Map-only 대안은 miss별 sorted map binary search의 probe당 4 B를 B0 및 C7에 동일하게 적용하고 별도 열에 기록한다. Map cache나 associative directory 비용 및 물리 transaction을 가정하지 않는다. 나머지 조합은 동일 순서·decoded footprint와 기존 miss ledger를 바탕으로 투영한다. D2H/readback은 기존 F18 CSR이며 F23의 kernel·output 수치는 산출하지 않는다.

## 실행

검증한 Python 3.11.9 가상환경과 현행 원본을 각각 `$python`, `$dataRoot`에 지정한다. `--output`은 새 경로다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_compressed experiments.exp014.test_wire experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase3 --data-root $dataRoot --output results/tmp/exp014-phase3-new
```

실행 범위는 patch_3_2/patch_3_5 × F18/F23 × B0, C1~C7이다. 입력·스케줄·패킷 준비는 mode 사이에서 가능한 부분을 공유한다. 형식별 인메모리 warm-up 1회 후 encode/decode 각각 3회, 폭 선택 함수 단독 3회를 기록한다. Encode는 구조 검사와 선택을 포함하므로 선택 시간은 중복 합산하지 않는다. Decode는 구조 검사 및 필요한 복사를 포함한다. 독립 source audit, hash, CSR, 경로 B replay, 파일 I/O는 encode/decode 측정 밖이다. 실제 decoded CSR은 patch_3_2 F18 B0/C7 두 조건에서 계산한다. 나머지 조건의 F18 동일성 근거는 원본 및 canonical 패킷과의 완전 일치다. Phase 4에는 나머지 개발 패치, 공정한 시간 비교, 확정된 경로·alignment·자원 배치와 보수적 reserve의 재실행을 남긴다. 보류 평가 패치는 Phase 3에서 실행하지 않는다. [Phase 3 실행 결과](../../results/exp014/phase3/README.md)
