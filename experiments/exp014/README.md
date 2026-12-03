# EXP-014 — FPGA 입력 직렬화 및 무손실 압축

Phase 1~7 및 최종 감사 완료; [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). 아래 Phase별 명세와 계획은 실험 당시 기록이다. [최종 결과](../../results/exp014/final-summary.md) · [재현](../../results/exp014/reproducibility/README.md) · [EXP-015 입력](../../results/exp014/handoff.md)

Phase 1은 EXP-010~013의 근거 검토, B3 기준 재현과 후속 평가 명세까지 다룬다. 검증 기록은 [Phase 1 결과](../../results/exp014/README.md)에 있다.

Phase 2의 고정폭 패킷 규약, 개발 워크로드 분석과 재현 명령은 [Phase 2 명세](phase2.md), 결과는 [Phase 2 보고서](../../results/exp014/phase2/README.md)에 있다.

Phase 3의 X1/X3 및 S1/S2/S3 wire 규약과 검증 조건은 [Phase 3 명세](phase3.md), 대표 패치의 실측 바이트와 정확성은 [Phase 3 보고서](../../results/exp014/phase3/README.md)에 있다.

Phase 4의 전체 개발 비교·동일 총예산 검증·기본 형식 선정은 [Phase 4 명세](phase4.md)와 [Phase 4 보고서](../../results/exp014/phase4/README.md)에 있다. 보류 평가는 [고정 프로토콜](evaluation-protocol.json)을 따른다.

Phase 5의 보류 평가 절차, 실행 범위와 검증 보완은 [Phase 5 명세](phase5.md)에 있고, 조건별 결과와 다음 감사 근거는 [Phase 5 보고서](../../results/exp014/phase5/README.md)에 있다.

Phase 6의 통합 조건 manifest, 증거 보존 및 격리 재현은 [최종 감사 보고서](../../results/exp014/phase6/README.md)에 있다.

## 연구 질문과 가설

이미 양자화된 입력을 무손실로 표현하면서 B3의 순서와 정수 출력을 보존하고, 메타데이터와 복원 비용을 포함한 경계별 바이트를 줄일 수 있는가? Exact/rounded unity의 빈도 및 cell ordinal의 연속성이 schedule 절감의 근거다. X는 H2D와 kernel 읽기에서 더 큰 비중을 차지하므로 행 단위 압축의 잠재량도 확인한다. 바이트 순절감이 없거나 복원 자원·host 비용이 이득을 상쇄하면 기준 형식 A를 유지한다.

EXP-010은 CSV를 포함한 host 준비 비용을 시스템 모델에 남길 근거를 제공한다. EXP-011의 42개 패치 감사는 지문과 full feature 위치의 기준이다. EXP-012에서 packed linked X, unity bypass, staging/LRU 및 direct CSR이 반영됐다. EXP-013의 완전 비교 조건에서 B3가 최소였으며 두 held-out 64 KiB 그룹 비교는 용량 상계로 제외됐다. 기존 최적화에 따른 절감량은 EXP-014 증분에 다시 합산하지 않는다. [EXP-010](../../results/exp010/README.md) · [EXP-011](../../results/exp011/README.md) · [EXP-012](../../results/exp012/README.md) · [EXP-013](../../results/exp013/README.md) · [handoff](../../results/exp013/handoff.md)

## 고정 기준

- Full 18,085 feature 위치와 Assignment C, u16 count, 원래 cell ordinal 순서, early finish, whole-row LRU, packed linked X, canonical ordered direct CSR. Cell 내 순서는 공간 row, column, bin ordinal 순이다. 스케줄은 모든 edge의 permutation이고 마지막 edge는 cell마다 표시한다. 빈 cell의 CSR 포인터도 보존한다.
- 64 KiB는 cache 15,984 B와 accumulator 47,952 B, 512 KiB는 130,672 B와 392,016 B다. 공통 reserve 1,600 B는 staging 1,024 B, FIFO 256 B, I/O 128 B, control 128 B, PE scratch 64 B로 구성된다. Cache는 reserve 차감 후 25%다.
- F18/I11과 F23/I11은 팀 최종 합의 전 후보다. 1 미만 weight는 nearest-even 양자화하고 exact unity와 rounded unity는 별도 flag로 유지한다. Unity의 저장 q는 0이며 기여는 count를 fraction 폭만큼 시프트한다. 두 unity flag가 없는 q=0은 X 읽기와 누적을 건너뛰면서 edge와 last를 보존한다. 원래 weight=0 여부는 모델 통계의 원본 속성이며 외부 flag에는 없다. 해당 통계의 재현에는 원본 속성 또는 별도 감사 자료가 필요하다. 누적은 F18 29비트 또는 F23 34비트로 포화되고 overflow는 sticky다.
- Last edge는 cell 완료를 지시하며 비활성 edge나 빈 X row에도 올 수 있다. PE last contribution은 해당 누적 키에 대한 마지막 실제 곱셈·bypass 기여를 표시한다. EXP-012 Model C는 기여당 u64 CSR position/last schedule과 edge offset, host symbolic prepass를 사용한다. B3에는 고정 slot allocator 구현이 없다.

## A의 논리적 바이트 구성

| 구간 | 구성 |
| --- | --- |
| X | entry는 u32 gene + u16 count로 6 B, 연결된 bin 행의 u64 pointer 배열은 8 × (R+1) B, linked bin map은 4 × R B. R은 edge에 연결된 고유 bin 수로 비활성 edge의 bin도 포함한다. |
| Schedule | patch header 64 B와 12 B/edge. u32 bin + u32 cell + 3 B q + 1 B flags. Bit 0 exact unity, bit 1 rounded unity, bit 2 last edge. F23 q도 3 B에 들어간다. |
| Kernel 입력 | schedule header와 모든 edge를 읽고, staged/cache miss에서 pointer 2개(16 B)와 X payload를 계상한다. Linked map은 H2D와 preload에 포함되며 kernel에서 별도 map read를 계상하지 않는다. 후속 구현은 bin ordinal→row 주소 해석의 비용과 위치를 명시해야 한다. |
| Canonical CSR | 64 B header, u64 indptr, u32 indices, 분리된 연속 value 배열. F18 value 4 B(29+1 bit), F23 8 B(34+1 bit), 남는 bit는 0. |
| 부분합 | 16 B/cell directory(u64 주소, u32 길이, u8 상태 및 패딩), 8 B row header, u32 gene 배열, F18 4 B 또는 F23 8 B value 배열. Row base 8 B 정렬, F23 홀수 gene 배열 뒤 4 B padding. 논리 ledger와 주소 예약 여유를 각각 기록한다. |

이는 little-endian 형식 후보의 계상 규칙이다. 모델은 X/edge wire stream을 실제로 생성하지 않아 header 필드 배치나 DMA burst 크기는 후속 명세에서 결정한다. 내부 PE word는 u16 count + F18/F23 q + exact/rounded/last contribution/valid 4 bit + slot 주소다. 주소 폭은 실제 배치 slot 수 N에 대해 max(1, ceil(log2(N)))이다. B3 Layout의 단일 descriptor 기반 논리 상한은 F18 6,185/50,580 slot → 13/16 bit 주소와 51/54 bit word, F23 5,723/46,805 slot → 13/16 bit 주소와 56/59 bit word다. 실제 patch_3_2 F18 resident peak 13,990 B는 descriptor 제외 1,803 entries로, 한 cell 내 연속 배치 시 최소 11 bit다. Model C의 24 B slot에서는 같은 accumulator 분할에 1,998/16,334 slot과 11/14 bit 주소가 필요하다. 실제 PE 구현의 주소 폭은 slot 배치 합의 후 확정한다. [형식 설정](../exp012/formats.json) · [산술 및 용량](../exp012/formats.py) · [B3 모델](../exp012/whole_cell.py) · [Model C](../exp012/key_slot.py)

## 압축 후보

| 후보 | 절감 필드와 메타데이터 | 순차 복원·자원 및 주소 비용 | 순서·경계·개발 통계 |
| --- | --- | --- | --- |
| A. Fixed-width | 12 B edge와 6 B X, 위 포인터·맵·헤더 포함 | 고정 stride, bounded parser. X 임의 row 조회와 정렬 비용을 계상 | B3 유지. 실제 byte encoder의 기준으로 사용. 행 길이·cache miss·패딩 기록 |
| B. Unity payload 생략 | Exact/rounded flag 유지, unity edge당 최대 3 B q 제거. 태그 또는 기존 flag의 선행 배치, block 길이·패딩 포함 | Flag 뒤 q 길이를 결정하는 가변폭 파서와 fragment/FIFO 필요. 임의 edge 접근 시 block offset 필요 | B3 유지. H2D 및 압축 DRAM schedule 후보. Bypass는 A에 반영됨. exact/rounded를 edge 단위로 따로 집계하고 연속 구간·정렬 비용 확인 |
| C. Cell run | edge당 4 B cell ID를 run header의 cell ordinal+edge count로 대체. 빈 cell은 ordinal gap으로 유지 | 현재 cell과 남은 길이 카운터로 순차 복원. 분할·재시작용 block offset과 last 일치 검사. B와 결합 시 가변폭 parser | B3의 cell 연속성을 사용하고 순서 유지. H2D 및 schedule DRAM. run 길이·빈 cell·블록 경계 확인. Last flag 생략은 복원 검증 이후 별도 평가 |
| D. Delta | bin ordinal은 cell 내 signed delta 또는 escape, gene은 정렬된 row 내 unsigned delta. 첫 절대값·reset·길이·escape·offset 필요 | 가변폭 누산 상태. 공간 순서의 bin ordinal 단조성은 보장되지 않는다. X는 row 단위 독립 decode, compressed byte offset, whole-row cache 및 staging 요구량 계상 | 순서 유지 시 H2D 및 schedule/X DRAM 후보. Bin delta 부호·폭·escape, gene gap·row 길이와 miss 가중 histogram 확인. Map·포인터 경비를 포함 |
| E. Weight dictionary/RLE | non-unity q를 코드 또는 run count로 대체. 테이블·escape·길이·정렬 포함. Unity는 B의 절감과 중복 제거 | Dictionary lookup 또는 run 카운터·재시작 상태. 테이블 preload/BRAM과 대역폭 계상. Run 길이 가변 | 순서 유지 시 H2D 및 schedule DRAM. F18/F23별 non-unity q 빈도, 연속 run과 테이블 손익 확인 |
| F. Bin/group 또는 contribution stream | bin 공유 표현에는 fanout·member·순서 복구 정보 필요. 고정폭 contribution은 X·edge lookup을 줄일 수 있으나 count/q/주소/flag가 기여마다 필요 | 그룹 순서 복구 또는 버퍼·scatter·주소 상태 필요. EXP-012 Model C의 8 B schedule word에는 기여 값과 weight가 별도다. 실제 제안 stream의 전 필드를 계상 | Bin 재정렬과 그룹화는 B3 고정 비교 밖의 기준. 동일 edge 순서 복원 비용을 포함한 경우만 증분 절감 후보. Fanout, contribution/edge, slot 요구량, host prepass 확인 |

## 후속 평가 절차

1. 개발 패치 `patch_3_2`, `patch_3_5`, `patch_5_5`, `patch_1_2`에서 위 통계를 수집한다. 보류 평가 `patch_6_0`, `patch_4_5`, `patch_5_0`, `patch_1_3`, `patch_2_4`는 EXP-013에서 사용됐으며 EXP-014 설계·튜닝에 사용하지 않는다.
2. A의 실제 serializer와 oracle 검증을 우선 확립한 뒤 B와 C의 개별 및 결합 순절감을 추정한다. 적은 상태로 동일 순서를 복원하고 X 배치 변경을 피할 수 있기 때문이다. D는 row 주소 비용을 포함해 이득이 남을 때 검토한다. E는 B 이후 남는 q 분포로 판단하고 F는 비용 비교 기준으로 유지한다.
3. 후보별 schema version, byte order, ID 매핑, padding/정렬, block 재시작, 길이/범위 검사, 복원 시점과 반복 시간 측정 방식을 개발에서 결정한다. 실제 파일 바이트를 header/index/padding/payload별 합계로 검산한다. 소프트웨어 encode/decode 시간은 같은 환경·스레드에서 반복별 값과 집계 방법을 남긴다. EXP-015용으로 host 입력 준비·스케줄·양자화·인코딩·출력 해석의 구간을 기록한다.
4. Bit-exact round trip으로 양자화 q와 flag, edge 순서/last, X counts/gene/row 경계 및 mapping을 대조한다. 활성 기여를 edge ordinal과 row entry ordinal 기준으로 검산하여 누락·중복 0을 확인한다. 독립 F18 oracle과 CSR indptr, indices, 정수 values, overflow가 모두 일치해야 한다. F23 비교에도 같은 기준을 적용한다. 빈 행, q=0, rounded unity, 포화, escape, 잘린 block을 확인한다.
5. 같은 총 SRAM 예산에서 decoder state, FIFO, offset/table cache, 주소 상태와 동시 사용 peak를 계상한다. 추가 사용량으로 분할이 바뀌면 그 조건에서 cache/accumulator 가능성과 end-to-end ledger를 다시 검증한다. H2D 이후 preload 전에 풀면 PCIe에 압축 바이트, preload/kernel에 A 바이트를 기록한다. DRAM에 압축으로 유지하면 preload와 kernel에 압축 block·index 읽기를 적용한다. DRAM에서 풀어 별도 영역에 쓰는 경우 압축본 읽기, 확장 쓰기 및 양쪽 peak를 기록한다. 입력만 바뀌는 후보는 D2H/readback의 원래 CSR 비용을 포함한다.
6. 논리 DRAM 바이트, 주소 공간 footprint와 실제 burst/cacheline 트랜잭션은 각각 보고한다. 물리 접근 가정 없이 FPGA 시간·에너지로 환산하지 않는다. 실제 전송 바이트 순감소, bit-exact 검증, 동일 예산 가능성이 후보 진입 조건이다. 시간과 자원 비용을 함께 비교해 후보를 고정한 뒤 보류 패치를 실행한다.

Phase 2 시작 전 비교 대상 F18/F23 범위, B/C 후보 우선순위, H2D 복원과 압축 DRAM 중 평가할 경로, 정렬·block·주소 규약과 decoder 자원 계상 방법을 합의한다. Phase 1 범위에는 압축기 구현과 hold-out 실행이 포함되지 않는다.
