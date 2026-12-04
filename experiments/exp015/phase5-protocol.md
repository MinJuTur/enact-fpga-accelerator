# EXP-015 Phase 5 평가 계약

개발 4패치로 정책을 선택한 뒤 `frozen.json`을 생성한다. `development-policy.csv`는 nominal의 2예산 × 3구조 × 동기/공유 1/공유 2슬롯을 원본 파일 3블록과 prepared 6블록에서 재현한다. 두 경계에서 첫 CSR이 개선되고 nominal makespan 퇴행이 1% 이하여야 새 정책을 선택한다. 실제 기존 이벤트 우선순위는 실행 가능한 post를 가장 먼저 선택한다. 명시적 Post-first와 일치하므로 downstream 우선순위를 유지한다. 선점, 별도 Host worker, Zero-duration staging의 예약 규칙 변경은 탐색 범위 밖이다.

보류 실행 순서는 patch_6_0, patch_4_5, patch_5_0, patch_1_3, patch_2_4다. 이 다섯 패치는 같은 조직의 EXP-013/014 평가에 포함되었으며 EXP-015 개발 정책 선택의 입력에서 제외한다. B3 F18/I11 vector Host, B0/B/M0와 C3/B/M1, 분할 대조 B0/B/M1을 64/512 KiB에서 모두 평가한다. 한 Host worker, 단일 kernel, DMA/link 공유, DMA·kernel 전체 구간의 exclusive DRAM 예약을 사용한다. Ideal/nominal/restricted 처리율은 Phase 3과 같다. Direction별 링크·DMA와 DRAM 채널이 독립인 2슬롯 조합도 이상적 비교군에 있다.

Host 정확성은 기존 fingerprint·ordinal·FP64 weight·B3 순서와 직접 대조한다. B0/C3는 scalar/vectorized 전체 wire 및 저장 SHA-256을 대조하고 두 형식에서 독립 F18 oracle과 CSR 네 해시를 검증한다. CPU FP64와 F18의 support 차이 및 최대 오차는 별도로 기록한다. Host 계측은 파이썬 프로세스별 1 warmup, 전체 경로 3반복, prepared 및 encoder 각 6쌍이다. 전체 경로에서는 B0/C3를 직접 측정한다. 단계 합과 미귀속 wall, 검증 시간, RSS를 각각 기록한다. 원본 ENACT A와 prepared-input spawn CPU는 이번 평가에서 미측정이다. CPU 배치 1/2/4 worker는 warm pool에서 3회 측정하고 warmup·postflight 해시를 확인한다.

하드웨어 민감도는 nominal/64 KiB/공유 2슬롯에서 두 주요 시간 경계를 사용한다. 링크·DRAM·issue·decoder·누적·emit을 한 번에 한 축씩 0.5배 및 2배로 비교한다. Issue의 이론적 무한 처리율, lane 2/8개, DMA startup 0/20 µs, staging 0/200 µs, 내부 64비트 스트림 1/4/16 GB/s, 링크와 DRAM 동시 제한 1/16·1/8·1/4를 별도로 계산한다. 내부 스트림은 별도 병렬 서비스 수요이며 외부 DRAM 바이트에 추가하지 않는다. 기본 모델의 슬롯 수 비교 외에 C3 2슬롯 byte cap을 공통 적용하고, C3의 최대 단일 패치 입출력 합으로 더 좁은 공통 한도를 확인한다. 한도 위반과 교착은 사유와 함께 보존한다.

전체 파일 및 prepared-input의 원시 관측은 같은 패치·타이밍 블록 안에서 비교한다. 다른 패치의 독립 블록 연결은 모델 투영이다. 통제 경계는 패치별 CPU 공통 준비 중앙값을 CPU와 FPGA 전용 관측에 한 번씩 더한다. Device-resident kernel은 장치 입력 사전 상주 조건이고 CPU 전체 경로와 가속률을 직접 비교하지 않는다.

PE 합성, 클록/II/RAW hazard, key-level last와 B3 row drain의 통합, 추가 FIFO·bank·DSP 및 물리 DMA/DRAM arbitration은 미검증이다. F18은 후보이며 팀원의 동일 조직 42패치에서 C1~C3 42/42, C4 38/42 및 5개 세포 마커 판정 차이가 기록됐다.
