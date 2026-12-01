# EXP-012: Memory traffic model validation and format-aware accounting

상태는 실험·최종 재현성 검증 완료, [PR #6](https://github.com/MinJuTur/enact-fpga-accelerator/pull/6) main 병합 완료(667af4f)이다. EXP-011 병합 기준은 0ef039e이며 Phase 7 기준 HEAD는 38ef0939다. [결과 안내](../../results/exp012/README.md)

## 최종 구현과 실행 범위

EXP-012는 row·tile의 입력 재사용이 partial spill을 상쇄하는 예산, whole-cell과 key-slot의 트래픽, 순차 CSR 출력의 효과를 비교했다. PCIe H2D/D2H, kernel DRAM, 두 DMA 구간은 각각 집계한다.

- **Legacy A/B0**는 EXP-004/005의 8 B/entry, whole-cell LRU, 연속 bin 재사용, terminal spill 재분류를 재현한다. A는 기존 실험, B0는 독립 재현이다. 최신 코드의 실제 검증은 patch_3_2의 28조건, finish=False다.
- **Format-aware B**는 whole-cell LRU다. B1/B2는 synthetic ablation이고 B3는 명시적 출력 비용과 kernel DRAM을 집계한다. Temp와 cell ordinal 순서의 Ordered direct CSR 두 경로를 검증했다.
- **Format-aware C**는 24 B key-slot의 FIFO/LRU와 contribution별 last를 사용한다. Host symbolic scatter에서 8 B contribution word, spill directory와 CSR 사전 적재 비용을 계상한다.
- 기본은 Full 18,085 feature, F18/I11, packed 6 B X, linked X, finish=True, reserve 1,600 B다. 비교 예산은 64/128/256/512 KiB다. Cell-cached의 cache는 usable memory의 25%, 다른 기본 순서는 0%다. 다중 패치 실험은 64/512 KiB다.
- 개발 패치는 patch_3_2, patch_3_5, patch_5_5, patch_1_2다. [EXP-011 선정 결과](../../results/exp011/all/selection.json)의 held-out 패치는 평가나 튜닝에 사용하지 않았다. Reference 1,089 feature는 회귀와 대표 민감도에 사용했다.
- 독립 CSR support·정수값·overflow flag, 입력과 순서 해시, capacity peak와 전이 불변조건을 검증했다. Full F18 value는 patch_3_2의 세 대표 조건에서 검증했다. F18은 후보 정밀도다. 팀원 PE 및 EXP-018과의 수치 정책·비트 동일성은 미검증이다.
- 순차 접근, compaction, slot 탐색 및 DRAM 주소·정렬은 논리 모델로 계상했다. 실제 FPGA 실행 시간·전력, BRAM 물리 배치, 랜덤 접근의 transaction amplification, port conflict는 측정하지 않았다.

## 재현 진입점

저장소 루트에서 기존 Windows Python 3.11.9 EXP-010 환경을 사용한다. [의존성](../exp010/requirements.txt)과 Phase 7 환경 기록을 참고한다. 모델 실행은 로컬의 ENACT H5·patch CSV 또는 legacy 샘플 CSV·NPZ를 사용하며 결과는 새 경로에 저장한다.

    & $python -B -m experiments.exp012.run --stage B0 --data-root $sample --phase1 results/exp012/evidence/legacy-phase1 --output "$out/b0.json"
    & $python -B -m experiments.exp012.run --stage B3 --data-root $dataRoot --patch patch_3_2 --schedule cell_cached --finalization ordered_direct_csr --budget-kib 64 --finish-early --output "$out/direct.json"
    & $python -B -m experiments.exp012.run --stage C --data-root $dataRoot --patch patch_3_2 --schedule row --slot-policy fifo --budget-kib 64 --finish-early --value --output "$out/c-value.json"

소형 근거에서 통합 분석과 SVG를 재생성한다. 이전 검토 ZIP, results/tmp, 원본 생물학 데이터가 필요 없다.

    & $python -B -m experiments.exp012.phase6 --evidence results/exp012/evidence --output "$out/analysis"

Phase 4–7의 역사적 배치 명령과 Phase 7 테스트 39개·실제 재실행 37개의 기록은 [재현성 기록](../../results/exp012/reproducibility/README.md)에 있다.

## 최초 실험 명세

아래는 구현 전 설계·후보를 보존한 기록이다. 실제 실행 범위는 위 최종 구현 설명과 결과 파일에 따른다.

## 1. 연구 질문
제한된 FPGA 내부 메모리에서 bin 중심 row/tile 순서와 cell 중심 순서의 입력 재사용 이점이 partial spill/reload에 의해 상쇄되는지 확인한다. EXP-011의 11.2092%는 전체 패치의 4+2B input payload replay 대비 이상적 절감 상한이며 전체 DRAM/PCIe 절감률이 아니다. EXP-010의 CSV 병목과 별개로 희소 출력을 동일하게 비교한다. 실제 FPGA 시간/전력/BRAM 배치 측정 아님.

## 2. 입력과 기존 모델 재현
- Windows EXP-010 Python 3.11.9 재사용, 필요 시 기존 EXP-004/005 환경도 보존. patch_3_2 개발, full 18,085 feature 주 분석, reference 1,089 회귀. EXP-011 CountSource/assignment C 및 canonical CSR 재사용; 동일 edge/weight/ID 및 feature 위치, 입력 fingerprint 확인. 0 weight와 q=0을 구분, 제거 정책 명시. 원본 수정 금지.
- 먼저 기존 src/memory_model.py, exp004/005 CLI 및 PR #1 기록을 확인. 기존 8B/entry, whole-cell LRU, 인접 동일 bin 재사용, cache=25%, finish=False 조건 그대로 재현: full 64/256/512 KiB, reference 4/8/16/32 KiB; EXP-004 row/tile16/32/64/cell peak. 기존 모델의 last-release 옵션은 별도 실험. 기록 수치와 다르면 원인 분석; 기존 구현 변경 금지.
- 기존 모델은 spilled whole-row payload의 일부를 최종 쓰기로 재분류하고 메타데이터/포인터/정렬/제어 등을 제외한다. 새로운 모델은 이벤트별 명시적 ledger로 재분류 조건과 최종 drain을 검증. whole-cell LRU 모델과 EXP-017 key-slot FIFO 모델은 다른 정책이므로 동일 수치를 강요하지 않는다.

## 3. 시스템 경계 및 포맷 가정
- CPU에서 geometry/weight/schedule 생성, FPGA 외부 메모리에 입력을 patch 단위 1회 적재, FPGA 내부 캐시/누적 슬롯에서 처리 후 외부 메모리에 sparse output 생성, CPU로 회수하는 staged architecture를 기본 가정. PCIe H2D/D2H와 FPGA DRAM read/write는 별도 ledger; CPU-host streaming 대안은 별도 시나리오(중복 적재 합산 금지). X는 linked bin만 적재하는 경우와 전체 X를 명시적으로 구분.
- EXP-016/017/018 공동 기록 참고(팀원 코드가 이 repo에 있다고 가정 금지): count u16 필수(최대 439); F=18/I=11 후보, accumulator 29bit + ovf 1bit, output/partial value 4B; F=23/I=11 대안 34bit+ovf 1bit, 8B 저장. F=16은 과거 비교. q는 unity bypass flag 별도이므로 F=18에서 q=2^18 표현은 bypass로 처리하되 규칙 명시. F=18 C4 38/42이며 최종 팀 합의 전 후보로만 표기. F=23이 C1~C4 42/42였다는 팀원 보고와 구분. 정확한 rounding/saturation/zero 제거 규칙은 팀 합의 필요. EXP-016 64bit PE word는 F=16 초안이므로 F=18/23에서 q, x, flags, addr 합산 및 packing 가능 여부 재계산; 고정 64bit를 무조건 유지하지 않음. addr는 실제 슬롯 수에 필요한 폭 ceil(log2 slots), 최소 1bit, 30bit 필드와 12bit HLS 초안 구별.
- 주 비교용 명시적 논리 layout 후보: X entry gene index u32 + count u16=6B packed, 8B aligned 대안. W/스케줄 metadata: bin ID/cell ID/row pointer/weight/flags/last 등 실제 사용 필드 별도 정의하고 모든 바이트 포함. q=18bit는 3B packed 또는 4B aligned, q=23bit도 동일 후보; unity flag 포함. 부분합/출력 value 4B(F18) 또는 8B(F23) + key metadata(cell/gene ID 또는 row context, length); CSR output의 row pointer 포함. 별도 bit-packed on-chip vs byte/word-rounded off-chip 구분. FP32 비교는 동일 key/control/format, value 4B; overflow flag 차이 명시. PE word는 내부 스트림이며 외부에 실제 저장/전송하는 시나리오에서만 해당 ledger에 포함.
- 포맷·layout 표 및 각 필드 폭/정렬/메타데이터 횟수 명시. 최종 포맷 미확정이면 가정별 민감도 결과로 보고. EXP-014 실제 직렬화/압축은 범위 밖. DMA burst padding, transaction alignment, write allocation 등 모델링하지 못한 항목은 제외 목록과 logical vs aligned scenario로 분리.

## 4. 모델 및 비교
- row, tile16/32/64, cell, cell+LRU input cache. 기존 순서 동일, stable tie-break. EXP-013 그룹화는 아직 하지 않음. 동일 workload와 출력 의미. 기본 예산 64/128/256/512 KiB; memory capacity 합계에 input cache, accum payload, slot/key/address map 및 replacement metadata, input/current-bin staging, output FIFO 및 제어/last 정보 포함. 전체 host-side schedule과 spilled-state index를 FPGA SRAM 무료 저장으로 가정 금지; host/DRAM 위치 및 접근 비용 구분. 구현이 필요한 모델을 단순화하면 별도 명시. fixed reserve와 cache allocation 0/25% 비교, 0/12.5/25/50% 민감도(남은 usable 예산 기준); 각 policy에 동일 총예산/format, 캐시 비율 조정 조건 기록. BRAM primitive fragmentation/port bandwidth는 모델 밖 또는 명시적 별도 추정.
- 모델 A: legacy whole-cell payload 재현. 모델 B: 동일 whole-cell policy에 포맷·metadata·reserve 반영, finish=False/True 분리. 모델 C: key=(cell,feature) slot 기반 partial spill/reload, last 재계산, FIFO 또는 LRU 명시(동일 조건 비교). B/C의 서로 다른 교체 단위 및 정책을 독립 변수로 표시. 구현 우선순위 A→B→C; C가 팀원 모델과 연계되지 않으면 구현 가능 범위와 차이 기록, 검증되지 않은 bit-exact claim 금지.
- 각 모델에서 한 bin row가 cache를 초과하면 bypass/stream 정책, 한 cell row가 usable accum 예산을 넘으면 infeasible로 기록하거나 명시적 gene-block/key-slot fallback을 별도 비교; 조용히 예산 초과 금지. current bin을 무료 무제한 버퍼로 취급 금지. cache hit/miss 기준 edge 및 byte 단위 구분, 인접 bin 재사용도 기록. spill key/row count, read/write entries, metadata bytes, occupancy peak 및 last 시점, output key count, finalization을 기록.
- 정량 지표: H2D X/W/schedule/headers, D2H output, DRAM input data/metadata read, partial data/metadata read & write, final output data/metadata write, 필요 시 staging write/read 별도. PCIe와 DRAM 두 계층을 독립 보고; total read+write within boundary. 초기 PCIe DMA DRAM write 및 D2H read를 kernel DRAM traffic과 구분. 최종 output nnz는 float64 support와 quantized support 구분, zero 정책 고정. 순서별 (cell,gene) contribution set 보존, last 한 번, spill/reload 복원 및 overflow flag 보존 검증. 모델이 support-only이면 수치 검증이 아님을 명시하고 별도 integer reference fixture 또는 EXP-017 인터페이스로 확인.
- 비교: (1) same policy에서 payload-only vs metadata-inclusive 차이 (2) same budget/format에서 scheduling 차이 (3) same schedule/format에서 early release, cache allocation 및 eviction policy 영향 (4) F18/F23 포맷 민감도. input replay 기준 6B 상한과 EXP-011 patch별 수치 대조; no-cache row 방식 인접 bin 재사용으로 replay 상한과 차이 가능. 최적화된 baseline보다 불리하면 그대로 기록.

## 5. 검증 및 실행 순서
1. 환경/기존 코드/기록 검토, legacy 회귀. 
2. 손계산 fixture: shared bin, empty input, zero weight/q, 중복 gene contribution, cache hit/miss/eviction, forced spill/reload, exact-fit/oversize, last after reorder, zero-output, partial flag 보존. 이벤트별 기대 ledger, total, capacity assert. 모든 종료 키 1회 final output, resident/spilled 상태 0, contribution count, write/read pairing 또는 명시적 direct finalization 검산. full support 출력 nnz를 EXP-011과 대조. 
3. patch_3_2 full/reference 결과; 이전 64/256/512 KiB 트래픽 값과 비교, 차이를 요소별 분해. EXP-017 4096 slot FIFO의 538325 spill/reload 수는 입력/순서/정밀도/정책 완전히 일치할 때만 비교; 다르면 별도.
4. EXP-011 개발 4개 patch_3_2, patch_3_5, patch_5_5, patch_1_2에서 모델 검증 및 예산별 민감도. 평가 4개는 EXP-013 선택 전까지 튜닝에 사용하지 않음. patch_6_0(60 cells)은 소형 edge case; 충분히 큰 저공유율 평가 patch 추가 선정은 EXP-013 전에 EXP-011 특성만 사용해 규칙 확정. 기존 selection.json 변경 금지. 
5. 결과 분석: 입력 절감 상한 대비 실제 logical traffic, partial 비중 및 병목 전환 예산, metadata/packing 영향, 정책별 tradeoff. baseline 우수하면 그룹화 가설 수정 근거 제공. FPGA 시간/실측 성능 주장 금지.

## 6. 산출물 및 완료 기준
experiments/exp012/ 내 CLI, format config, model, test, README 재현 명령. results/exp012/에 legacy_regression.json, formats.json, traffic_breakdown.csv, capacity.csv, validation.json, metadata.json, summary.md/README, 예산별 stacked traffic 그래프. 정확한 schema/단위 B, KiB, MB 및 제외 항목 기록. 소스 SHA-256 (Git blob vs Windows CRLF 차이 기록), 입력 fingerprint, 실행 환경, CLI, 실패/infeasible 조건, 개발/평가 범위 기록. raw traces/원본/NPZ/results/tmp 커밋 금지. 기존 코드 및 팀원 문서 변경 금지. 완료: legacy 재현 또는 설명, fixture ledger와 memory cap 검증, 실제 patch 개발 범위 및 비교군 결과, 수치/지원 범위 검증, 포맷 미합의 사항 명시. Codex가 구현·실행 후 보고, 사용자 승인 후 branch commit/push, ChatGPT 검토 및 main 병합/공동 기록 갱신.
