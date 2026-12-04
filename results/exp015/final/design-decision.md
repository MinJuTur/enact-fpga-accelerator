# EXP-015 최종 아키텍처

| 요소 | 결정 | 근거와 제한 |
|---|---|---|
| 스케줄 | B3 Ordered direct Cell-cached | EXP-013 보류 완전 비교 8/8에서 논리 트래픽 최저. 용량 제외 두 조건에서는 B3만 실행 가능했다. |
| 처리량 기준 | B0/B/M0 | 개발·보류 nominal prepared-input에서 C3/B/M1보다 빨랐다. Route B는 장치 DRAM 상주 후 on-demand 경로다. |
| 메모리 대안 | C3/B/M1 | 고정폭 compact 입력으로 보류 H2D 24.85 MB, 논리 kernel DRAM 29.60 MB 감소. 보류 nominal에서는 느렸으며 PCIe/DRAM 0.5/1 GB/s 조건에서는 5.62 ms 빨랐다. |
| 분할 대조 | B0/B/M1 | M0와 입력 형식을 맞춘 대조군. M1의 64 KiB reserve는 1,696 B, cache 15,960 B, accumulator 47,880 B다. 두 B0 분할의 nominal makespan은 일치했다. |
| 온칩 SRAM | 64 KiB 논리 예산 | 512 KiB의 nominal makespan 개선은 관측되지 않았다. 보류 B0/M0 논리 피크는 57,386 B다. 단일 ingress beat 계약까지 검산했고 추가 FIFO·bank·DSP는 미검증이다. |
| Host | Vectorized edge preparation | 개발 네 패치에서 양자화와 전용 준비 비용 감소. 보류 5패치에서 scalar/vectorized B0·C3 바이트와 독립 F18 CSR 일치. |
| 정책 | Non-preemptive downstream 우선 | 기존 정책과 명시적 Post-first의 개발 이벤트가 162개 시퀀스에서 동일했다. 실행 중인 prep과 staging 의존성은 유지한다. |
| 버퍼 | 기본 1슬롯, 조건부 2슬롯 | 두 슬롯은 평가 이전부터 비교군이었다. 기본 1슬롯은 Phase 5 이후의 설계 판단이다. Host·외부 DRAM에 입출력 슬롯을 두며 kernel과 accumulator는 한 벌이다. |
| 산술과 출력 | u16 count, F18/I11 후보, canonical ordered direct CSR | 독립 oracle과 패킷 바이트를 검증했다. 팀원 생물학적 C4 기준은 38/42이며 최종 정밀도 합의가 남아 있다. |

세 구조의 역할, 예산과 정책은 보류 전에 고정했다. 최종 기본은 모든 패치에 같은 구성을 사용한다. **64,642,908 B**는 보류 C3 패킷과 출력 크기에서 계산한 최대 단일 패치 입출력 합이다. C3에서 파생하는 진단 규칙을 사전에 고정했고 절대 바이트 값은 보류 workload에 따라 결정됐다. 보류 전에 특정한 물리 장치 cap에 대한 독립 검증에 해당하지 않는다.

## PE 연결 계약

팀원안은 u16 count, 18비트 weight, 16×18→34비트 곱, 29비트 누적값과 sticky overflow를 포함하는 30비트 상태를 사용한다. PE 입력은 내부 64비트이고 외부 u32 값은 누적값 [28:0], overflow [29], reserved zero [31:30]이다. Exact와 rounded unity를 bypass로 매핑하고 포화·overflow를 보존한다.

B3 cell-level last와 PE key-level last 연결, contribution generator 및 주소, row drain 또는 key 종료 제어, RAW hazard와 forwarding은 RTL 통합 검증이 필요하다. 실제 clock·II·PE 수, FIFO·banking·arbitration·backpressure, DMA·물리 DRAM transaction과 추가 자원 수용 가능성도 미검증이다. 팀원 기능 모델과 EXP-015 독립 oracle은 별도의 기능 근거다. [Phase 4 PE 명세와 출처](../../../experiments/exp015/phase4-model.md)
