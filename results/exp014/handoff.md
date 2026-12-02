# EXP-015 입력 인수인계

기본 모델은 **B3 Ordered direct Cell-cached + C3 + 경로 B + M1**이다. 입력은 compact 상태로 DRAM에 놓고 cache에는 decoded 6 B entry를 사용한다. 출력은 canonical ordered direct CSR이다. F18/I11을 모델의 후보 산술로 사용하며 F23/I11은 입력 포맷 비교까지 검증했다. 최종 정밀도와 PE 스케줄·인터페이스는 팀 합의 전이다. [확정 설계와 용량](final-summary.md)

## 모델 입력 사용법

- [handoff.json](final/handoff.json)은 schema version, 단위, 기본 선택, wire와 용량, 감사 커밋, 근거 경로/SHA-256 및 미측정 변수 목록을 제공한다. 경로는 저장소 루트 상대다. `sources`는 LF 정규화 SHA-256이며 `raw_sources`의 원래 바이트는 Phase 6 증거 ZIP에서 조회한다.
- [system-inputs.csv](final/system-inputs.csv)는 9패치 × 2예산 × 2 SRAM 분할 × 3형식 × 3경로의 324행이다. 먼저 `primary=True`인 **18행**을 사용한다. baseline 비교는 같은 패치·예산의 `B0/B/M0`, 동일 분할 대조는 `B0/B/M1`, 추가 schedule 절감 대안은 `C7/B/M1`이다. 이 행들은 패킷과 접근 trace를 공유하므로 독립 반복으로 세지 않는다.
- `h2d_bytes` / `d2h_bytes`는 host link 경계, `preload_bytes` / `readback_bytes`는 DMA와 장치 DRAM 경계다. A1은 기존 형식 preload, A2는 압축본 임시 write/read 추가, B는 compact preload를 사용한다. A2의 `ingress_dram_bytes`에는 임시 작성과 재읽기가 이미 포함된다. Kernel 세부합은 X payload/pointer, partial read/write, schedule/control, address index, output/reorder다. 입출력·preload와 kernel을 경계별로 모델링하고 중첩 가능성을 명시한다.
- Map 비용은 B0와 후보의 miss 이후 probe를 별도 계상한다. `kernel_including_map_sensitivity`를 쓸 때 map bytes를 다시 더하지 않는다. `x_amplified_*`는 독립 16/64 B 요청에서 **X payload와 pointer의 대체 비용**이다. `section*_padding`은 wire 실측 packet에 없는 선택적 저장 정렬 비용이다. 다른 항목과 합성한 민감도는 [예산별 검산표](phase6/supplement/per-condition.csv)에 있다.
- `cache_hits/misses/evictions`와 `spill/reload_events`, reserve·cache·accumulator·peak 자료는 같은 분할의 value 접근 근거에 연결된다. Peak는 기존 모델의 값이다. 단일 ingress beat에서 보수적으로 +84 B를 적용한 계정은 [capacity 검산](phase6/supplement/capacity.csv)에 있다.
- Raw contribution은 geometry edge의 X row 길이 합, active는 F18의 실제 유효 기여다. Unity는 EXP-011의 exact unity contribution을 F18의 일치하는 exact-edge 수 및 rounded-unity edge 0과 대조하여 사용했다. Active nonunity는 active−unity다. Inactive는 raw−active다. 이 값들을 PE 분기 비용에 사용할 때 edge와 contribution을 구분한다.
- Packet hash와 CSR 4개 해시, `csr_evidence`의 직접 decoded-oracle 또는 입력 동일성 근거를 보존했다. `output_nnz`는 정수 F18 CSR이며 `output_csr_bytes`는 최종 wire output이다. 기본 C3의 보류 5패치에서 직접 oracle 검증이 수행됐다.

## Host 시간과 재측정 계획

[패치·형식·반복별 host stage](phase6/supplement/host-stages.csv)의 시간 단위는 초다. 공통 단계는 패치별 한 번 관측했고 `repeat`의 세 값에 공유한다. 공통 준비+C3 encode는 개발 **19.89~25.69초**, 보류 **16.77~32.45초**다. 로더 이후 B3 schedule·linked X·양자화·C3 encode subtotal은 개발 **0.172~0.587초**, 보류 **0.00591~0.704초**다. 로더는 패킷에 사용하지 않는 CPU `W @ X`, reference feature 준비, identity 해시도 수행한다. 로더 안 세부 비용은 분리 측정되지 않았다. 이 시간을 offload의 필수 비용으로 고정하거나 EXP-010 CPU 기록에서 직접 차감하는 근거가 없다. [타이밍 감사](phase6/supplement/README.md)

| 배타 구간 | 다음 측정 경계 |
| --- | --- |
| H5/CSV I/O | 읽기와 count canonicalization을 별도 표시. 동일 cold/warm cache 정책 |
| 공간 할당 | geometry decode, STRtree/연결 및 면적·가중치 확정 |
| CPU 전용 | W CSR 생성과 W @ X를 분리. Offload 로더에서 실행하지 않는 CPU 대조 구간 |
| FPGA 전용 schedule | B3 edge permutation 및 last 생성 |
| Linked X 및 양자화 | linked row/index 생성과 정밀도별 q/flags 생성 |
| C3 encode | 범위/폭 선택, section materialization·join, pinned buffer와 DMA submit의 하위 구간 |
| 출력 | D2H 뒤 wire decode·dtype 변환·검증·저장을 분리 |
| 연구용 검증 | 입력 fingerprint, source audit, oracle, result hash를 별도 계측 |

CPU W @ X와 reference 준비를 건너뛰는 offload 전용 로더가 필요하다. 이 단계에서 구현하지 않았다. CPU와 FPGA 경로의 입력, 산출물의 의미·정확성 요구 및 저장 범위를 맞춘다. FP64와 F18의 정밀도 차이는 별도 수치로 검증한다. 워밍업 뒤 모든 반복과 범위를 기록하고, 공통 단계와 장치 단계 중첩은 시스템 모델에서 조정한다.

## 실측이 필요한 시스템 변수

PCIe/DRAM 유효 대역폭, DMA 고정 비용과 burst, PE 수·처리율, decoder 처리율, clock·II, fill/drain, double-buffer 메모리, 링크·DRAM·SRAM 경합과 CPU/FPGA 단계 중첩은 [JSON](final/handoff.json)에 미측정 변수로 남겼다. Phase 6의 PCIe 8 GB/s와 DRAM 16 GB/s는 조건부 비교 가정이다. Python decode로 FPGA latency를 채우지 않는다. M1 용량 검증은 단일 ingress beat 모델이고 실제 backpressure·arbitration은 팀의 PE/HLS 근거가 필요하다.
