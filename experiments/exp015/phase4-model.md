# EXP-015 Phase 4 — 패치 단위 이벤트 계약

## PE와 외부 데이터 경계

팀원의 F18/I11 권고안은 u16 count, q 18비트, 16×18→34비트 곱, 29비트 누적값 및 sticky overflow 1비트를 사용한다. 외부 u32 출력은 A[28:0], ovf[29], reserved zero[31:30]이다. 내부 64비트 PE 워드는 x[15:0], q[33:16], bypass[34], last[35], addr[63:36]이다. 기능 검증 3패치 60/60은 순차 기능 모델 결과이며 HLS F18 초안은 미합성이다. DSP48E2 수는 폭 기반 예상, II=1은 목표다. 실측 클록, II, lane 수와 합성 자원은 미확정이다. [1차 설계](https://docs.google.com/document/d/1ea61fA_0oMor1l34zI4PHM47SmAB_JjbiUxGZgot46w/edit) · [후속 설계](https://docs.google.com/document/d/1_P_URqIPVW_8kbQKb8Lhje0B08KUZf0qtAqLhJC0_EY/edit) · [공동 실험 기록](https://docs.google.com/spreadsheets/d/1h_ajsqVRgZDUoHta6z5Ul9aXK-RNBIIt4lev2ZhBpJU/edit#gid=185115185)

EXP-014 외부 C3 edge의 exact/rounded unity는 둘 다 내부 bypass로 변환할 수 있다. 이때 q payload는 0으로 유지하고 PE는 `x << 18`을 더한다. Unity flag가 없는 q=0은 비활성 기여다. 기여 워드를 생략하는 모델에서도 외부 edge parsing 및 완료 제어는 수행한다. 팀원 PE의 last는 cell/gene key 슬롯을 배출·해제한다. B3의 last는 cell의 마지막 edge이며, 이때 정렬한 누적 행을 drain한다. 팀원 인터페이스를 그대로 쓸 경우 별도 key-last 생성, 슬롯 매핑 및 canonical CSR emit 비용이 필요하다. 이번에는 Phase 3의 조건부 rate를 B3의 active contribution issue·누적과 row drain 모델에 그대로 적용했다.

`pe-interface-demands.csv`는 raw/active/unity/nonunity/inactive와 **active × 8 B**의 조건부 내부 PE 워드 payload를 표시한다. 내부 평균 포트율은 payload를 modeled issue 서비스 시간으로 나눈 값이다. 내부 워드는 외부 DRAM 장부에 더하지 않았다. F18/I11은 동일 조직 42패치의 C1~C3 42/42, C4 38/42로 5개 세포에서 단순 마커 판정 차이가 있다. F23 수치 검증 근거와 시스템 비용 평가는 별개다.

## 자원·버퍼 및 시간 경계

각 패치는 Host prep → ingress staging → DMA ingress → kernel → egress staging → DMA egress → Host post로 실행된다. Phase 3 ingress/egress에 합산된 staging을 각각 Host worker에 배치하므로 총 서비스 시간은 동일하다. Prep, post와 staging은 한 Host worker를 공유한다. 한 번에 하나의 kernel만 실행한다.

- Sync는 패치를 순서대로 완료한다. Independent는 방향별 link/engine과 별도 DRAM 채널을 가정한다. Shared는 하나의 link/engine과 DMA·kernel의 공동 DRAM을 가정한다. Shared에서는 각 DMA 또는 kernel의 **전체 서비스 구간에서** DRAM을 독점한다. 이 방식은 부분 공유에 비해 중첩을 보수적으로 제한할 수 있다. Intrinsic 링크·DRAM 서비스와 모델의 점유 구간을 각각 기록한다.
- Host 입력은 prep 시작에 예약해 ingress 종료에 해제하고, Host 출력은 egress 시작에 예약해 post 종료에 해제한다. Device 입력은 ingress 시작에 예약해 kernel 종료에 해제하고, 출력은 kernel 시작에 예약해 egress 종료에 해제한다. Ingress는 가장 오래된 대기 device 입력이 출력을 예약할 여유를 남긴다. Pinned staging 복제 용량, 준비 중 H5/geometry 작업 메모리, 물리 SRAM 자원은 논리 버퍼 피크 밖에 있다.
- 입출력에 각각 1/2 슬롯을 두고 Host 및 장치 DRAM의 합산 byte cap을 적용한다. 같은 슬롯 비교는 형식별 `슬롯 × (최대 입력 + 최대 출력)`, 같은 byte cap 비교는 C3의 2슬롯 cap을 B0에도 쓴다. SRAM은 64/512 KiB 기존 분할과 단일 ingress beat 보수 피크를 보존한다. 이중 버퍼는 Host·외부 DRAM에 적용하고 accumulator는 한 벌이다. 중첩 시 실제 FIFO, banking 및 backpressure는 미검증이다.
- 이벤트는 준비가 된 downstream 단계부터, 동일 단계에서는 패치 순서대로 예약한다. Ready 이후 대기는 버퍼가 차면 buffer 대기, 그 외에는 자원 또는 순차 입장 대기다. Dependency 기간은 배치 도착부터 해당 단계의 의존성 충족까지이므로 단계별 합은 중첩될 수 있다. Kernel input-starved는 작업이 남았고 준비 완료된 kernel이 없었던 idle 시간이다.

기본 순서는 `patch_3_2 → patch_3_5 → patch_5_5 → patch_1_2`다. Original-file 3개와 prepared 6개의 Phase 2C 블록 번호를 연결한 **조건부 시퀀스**다. B0 prep은 Phase 3의 독립 형식차 보정값을 유지한다. 역순과 preencoded는 nominal C3/64 KiB의 제한적 비교다. Preencoded 입력은 이미 생성해 재사용하는 archive를 전제로 한다. Archive 바이트와 작업 버퍼를 따로 기록하고, 재사용 수에 따른 인코딩 amortization은 이번 수치에 포함하지 않았다.

유한 makespan, 첫 출력, 패치별 완료 시간, 완료 간격과 실효 처리량을 출력한다. 최대 자원 lock 합과 최장 패치 의존성의 최댓값을 lower bound로 검산한다. 자원 lock 합에 기반한 정상상태 ceiling과 실제 유한 배치 처리량은 별도 항목이다.

## CPU 비교 경계

Original-file CPU는 Windows spawn worker에서 4패치의 CSR을 실제 생성한다. Worker 안에서 결과를 소비·해제하고 부모에는 소형 완료 정보만 돌려준다. Pool startup, dispatch, CSR 완료, 해제, 부모 notification을 분리한다. 측정 반복 전후에는 Phase 2C의 FP64 CSR 해시를 확인한다. OS 파일 캐시는 비우지 않았다. RSS 합계는 표본화한 값이며 프로세스 간 공유 페이지를 포함할 수 있다.

Prepared-input 병렬 CPU는 이번 단계에서 미측정이다. Prepared 및 CPU canonicalization 후보 비교에는 Phase 2C 원시 관측의 **직렬 CPU 투영**을 제공한다. 원본 파일 1/2/4 worker 실측은 별도 배치 중앙값으로 비교하고 FPGA projection block에 paired하지 않는다.
