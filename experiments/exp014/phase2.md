# EXP-014 Phase 2 — 기준 패킷과 개발 workload

[Phase 1 명세](README.md)의 B3 순서·캐시·early finish·출력 의미를 계승한다. Assignment C, Full 18,085 feature 위치, u16 count, 총 64/512 KiB, reserve 1,600 B와 usable memory의 25% X cache를 사용한다. F18/I11은 주 후보, F23/I11은 입력 크기와 가중치 분포의 민감도 후보다. 팀의 산술과 PE 인터페이스 합의가 남아 있다.

개발 패치 네 개는 EXP-013의 [선정 파일](../exp013/selection.json)에서 읽는다. 원본 H5와 CSV 해시·크기 및 EXP-011 full 통계를 확인한다. 보류 평가 패치는 읽거나 튜닝하지 않는다. [EXP-013 인수인계](../../results/exp013/handoff.md) · [고정 평가 조건](../exp013/evaluation-protocol.json) · [Phase 2 결과](../../results/exp014/phase2/README.md)

## 고정폭 기준 패킷 v1

EXP-012 형식 모델의 64 B header, u32 linked map, u64 row pointer, 6 B X entry와 12 B edge를 사용한다. 다음 레이아웃은 실험용 초기 명세다. 모든 스칼라는 little-endian이며 padding은 header의 명시된 예약 바이트뿐이다.

| 순서 | 레이아웃과 의미 |
| --- | --- |
| 64 B header | Offset 0 magic ASCII `ENACTX01` 8 B, 8 version u8=1, 9 fraction u8=18/23, 10~15 zero 6 B. Offset 16부터 u64 여섯 개로 원본 bin 수, cell 수, feature 수, linked row 수 R, linked nnz N, edge 수 E. |
| Linked map | R개의 u32. 배열 위치가 dense linked row ordinal이고 값이 original bin ordinal이다. 값은 오름차순이며 비활성 edge의 bin 및 빈 연결 X row도 포함한다. |
| X row pointer | R+1개의 u64. X entry 배열 시작점 기준 **entry offset**, 마지막은 N. 조회 주소는 base + 6 × offset이다. 빈 행의 연속 offset은 동일하다. |
| X entries | N개의 `u32 gene, u16 count`. Gene은 feature 위치이며 행 안에서 엄격히 증가한다. |
| B3 edges | E개의 `u32 original bin, u32 cell ordinal, u24 q, u8 flags`. Flags bit 0 exact unity, 1 rounded unity, 2 last edge, 3~7 zero. Unity는 q=0과 각자의 flag로 표현한다. 일반 q=0은 inactive이며 last 처리는 유지한다. 원래 zero와 양자화 zero의 출처는 원본 감사에 남긴다. |

Header와 edge는 schedule H2D 항목, 그 외 배열은 X H2D 항목이다. Decode는 읽기 전용 buffer view를 만들고 크기·예약 비트·범위·정렬·포인터·last 불변식을 검사한다. 독립 nearest-even 정수비 검산과 원본 edge permutation 비교를 적용한다. 양자화·원본 행 선택은 `prepare_packet`, 유효성 검사 및 byte 생성은 `encode`, view 생성과 유효성 검사는 `decode` 구간이다. 3회 메모리상 반복을 기록하며 파일 I/O는 측정 대상에서 제외한다. RSS는 절대 프로세스 peak 표본값이다. Patch_3_2 F18의 CSR 계산은 **decoded buffer의 입력과 flags만** 사용하고 비교에 독립 oracle 및 Phase 1 해시를 사용한다.

## 후보 비용 규칙

- **S1**은 flags를 q 앞에 배치하여 unity의 u24 payload를 생략한다. **S2**는 cell마다 u32 ordinal+u32 edge count header를 두고 edge의 u32 cell을 생략한다. Cell 간 빈 ordinal은 CSR에서 빈 행으로 채운다. Last bit는 두 후보와 결합 S3에서 유지한다. Run length가 u32를 초과하면 포맷 범위를 초과한다.
- **S4**는 dense linked ID를 패치 최대 폭에 맞춰 u16/u24로 저장한다. 기존 u32 map을 보존한다. Delta 대안은 S2 위에서 run 첫 dense ID를 같은 폭의 절대값으로 쓰고 이후 signed 8비트(−127~127) 또는 0x80 escape와 절대 ID를 쓴다. Run 순서를 보존한다. 고정폭+S2를 함께 비교한다.
- Unity 이후 **dictionary16**은 nonunity edge마다 1 B tag를 쓰고 miss는 u24를 덧붙인다. 상위 16개 dictionary entry는 각 3 B다. **RLE**는 cell 경계와 unity edge에서 run을 끊고, 별도 weight stream에 run당 u24 q와 u32 길이를 둔다. Flag와 ID는 edge 순서로 유지한다. 표의 metadata에는 이 lookup 및 run 정보가 포함된다.
- **X1**은 u16 gene과 u16 count의 4 B 고정 entry다. Gene은 18,085개 위치의 ordinal이며 문자열 ID 범위와 별개다. **X2**는 비어 있지 않은 각 row의 첫 gene u16, 이어지는 delta u8(1~255) 또는 0 escape + u16, 각 entry의 u16 count를 둔다. Directory는 R+1개의 u32 **byte offset**을 써서 랜덤 row 시작과 종료를 찾는다. 첫 entry에서 index 상태를 재설정하며 빈 행은 길이 0이다. **X3**의 u32 **entry offset**은 마지막 offset이 2³²−1 이하여야 한다. X2 byte offset은 데이터 영역 2³²−1 B까지다. Base+stride 곱과 최종 주소는 더 넓은 주소 산술이 필요할 수 있다. 초과 시 넓은 기준 형식으로 돌아간다. 선택적 u24 map은 raw bin ordinal이 2²⁴−1 이하일 때 가능하다.
- Candidate CSV는 packed와 directory·entry·schedule aggregate section 각각에 64 B 끝 패딩을 더한 민감도를 기록한다. Header 64 B는 별도 section이다. 실제 v1 wire 순서나 DRAM burst 모델에 대한 claim으로 사용하지 않는다. RLE와 dictionary는 별도 section 및 block framing이 추가될 수 있어 낙관적인 비교다.
- Contribution stream의 비교는 활성 항목당 cell u32, gene u16, count u16, q u24, flags u8과 별도 u32 cell completion marker를 계상한다. Bin-group 비교는 bin u32·fanout u32와 edge별 cell u32·q u24·flags u8에 원래 B3 ordinal u32를 추가한다. 실제 B3 순서를 재구성하려면 host 계획 및 FPGA reorder 또는 indirection 비용이 발생한다. 두 비용의 측정은 보류했다. [Model C](../exp012/key_slot.py)

## 경계와 디코더

| 조건 | H2D, DMA, kernel 처리 | 상태·주소 요구 |
| --- | --- | --- |
| A. DRAM preload 전 복원 | H2D는 압축 입력, preload와 kernel은 원래 B3 형식. FPGA가 스트림에서 바로 풀면 원래 preload 쓰기 외에 중간 DRAM I/O는 0이라는 가정이다. 압축 패킷을 DRAM에서 먼저 staging하면 압축 길이의 쓰기+읽기와 압축·확장 영역 동시 footprint가 든다. | 확장 출력 FIFO와 backpressure, 패킷 길이·offset 및 section 진행 상태 필요. |
| B. encoded DRAM | H2D와 preload는 후보 크기. Kernel은 B3 miss와 동일한 횟수로 X directory·row를 찾고, schedule을 순차로 읽는다고 가정한다. F18 X cache replay로 X2의 가변폭 byte를 miss별로 대조한다. D2H/readback은 기존 CSR을 유지한다. | X1은 stride 계산과 zero-extension, X3는 u32→주소 폭 확장, X2는 row end pointer와 gene 상태가 필요하다. Linked map 조회 횟수와 구현 방식은 기존 모델에 별도 부과되지 않아 추가 비용 후보로 기록한다. |

S2는 cell ID와 남은 count 각각 u32로 8 B, S1은 flags u8와 최대 3 B q scratch, S4 delta는 4 B 직전 bin과 escape 상태가 필요하다. X2의 이전 gene u16·입력 cursor u32·row end u32는 최소 10 B의 논리 상태다. 실제 제어 카운터, section 경계, FIFO와 banking은 추가될 수 있다. 신규 로직은 기존 I/O scratch 128 B와 control 128 B의 동시 사용량을 확인한 뒤 공유 가능 여부를 결정한다. 여유가 부족하면 추가 reserve를 총 예산 내에서 먼저 차감하고, usable memory의 25%를 cache에 재배정한 뒤 용량과 ledger를 다시 검증한다. 표의 예측은 **복원된 6 B entry를 기존 cache에 저장**하는 조건이다. 4 B cache 유지 시 hit/miss나 staging이 달라지는 효과는 별도 재실행 대상이다. 물리 트랜잭션과 FPGA throughput은 미측정이다.

## 실행

검증된 Python 3.11.9 가상환경과 원본 데이터 루트를 `$python`, `$dataRoot`로 지정한다. 새 경로를 사용한다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$raw = 'results/tmp/exp014-phase2-new'
& $python -B -m unittest experiments.exp014.test_wire -v
& $python -B -m experiments.exp014.phase2 --data-root $dataRoot --output $raw
& $python -B -m experiments.exp014.cache_replay --data-root $dataRoot $raw
& $python -B -m experiments.exp014.boundaries $raw
& $python -B -m experiments.exp014.publish $raw results/tmp/exp014-phase2-review
```

Raw 디렉터리에 전체 ordinal/delta histogram을 유지한다. Publish 단계는 재현에 필요한 해시, 집계 분포, 바이트 표와 환경 정보를 내보낸다. 패킷은 메모리에서 생성해 길이와 SHA-256을 기록한다. 압축 후보는 비용 모델로 평가한다.
