# EXP-015 최종 요약 및 재현성

개발 4패치와 보류 5패치에서 Host/CPU를 실측하고 FPGA 장치 서비스는 ideal·nominal·restricted 가정으로 모델링했다. 보류 5패치는 기존 EXP-013/014가 사용한 동일 조직 패치다. [Workload](workloads.csv) · [아키텍처](design-decision.md) · [주장별 근거](claims-and-evidence.md)

## 기본 B0/B/M0, 64 KiB

Nominal 배치 중앙값이다. 개발 B0는 직접 C3 관측에 독립 비교에서 구한 형식 차이를 적용했다. 보류 B0/C3는 형식별로 직접 Host를 측정했다. 공통비용 통제 경계는 양쪽 경로에 같은 패치별 준비비용을 더한 투영이다.

| split 및 경계 | B0 동기 (s) | B0 1슬롯 (s) | B0 2슬롯 (s) | C3 1슬롯 (s) | C3 2슬롯 (s) |
|---|---:|---:|---:|---:|---:|
| 개발, 원본 파일 | 96.952 | 96.898 | 96.887 | 96.931 | 96.922 |
| 개발, prepared | 0.897 | 0.843 | 0.831 | 0.876 | 0.867 |
| 보류, 원본 파일 | 108.528 | 108.472 | 108.467 | 109.821 | 109.817 |
| 보류, prepared | 0.646 | 0.590 | 0.585 | 0.634 | 0.628 |

| B0 기본 nominal 지표 | 개발 | 보류 |
|---|---:|---:|
| 장치 상주 kernel 합계, ms | 49.444 | 45.902 |
| 공통비용 통제, 동기 / 1슬롯, s | 95.551 / 95.497 | 111.758 / 111.702 |
| 첫 CSR, 원본 파일 / prepared, s | 53.375 / 0.433 | 40.694 / 0.058 |
| Patches/s, 원본 파일 / prepared | 0.04128 / 4.747 | 0.04610 / 8.473 |
| Active contributions/s, 원본 파일 / prepared | 147,040 / 16.91 M | 123,315 / 22.67 M |
| 동기/비동기 가속률, 원본 파일 / prepared | 1.00056 / 1.064 | 1.00052 / 1.094 |
| Prepared 직렬 CPU / 후보 CPU 대비 비율 | 1.155 / 1.073 | 1.277 / 1.194 |
| Host/kernel 이용률, 원본 파일 | 99.981% / 0.051% | 99.989% / 0.042% |
| Host/DRAM peak, MB, 원본 파일 | 57.69 / 66.20 | 67.52 / 75.64 |
| 논리 SRAM peak, B | 34,570 | 57,386 |

B0 기본의 ideal/nominal/restricted prepared makespan은 개발 **0.843/0.843/1.161초**, 보류 **0.591/0.590/0.754초**다. 원본 파일은 개발 **96.898/96.898/97.034초**, 보류 **108.473/108.472/108.499초**다. B0 원본 파일 모델에 대한 CPU 1/2/4 worker 실측 시간 비율은 개발 **1.087/0.437/0.243**, 보류 **0.980/0.504/0.335**다. Prepared 병렬 CPU는 미측정이다. [기본 B0 전체 시나리오](baseline-b0.csv) · [세 설계 및 64/512 KiB](performance.csv) · [CPU 실측](cpu-measured.csv)

## 평가 고정과 중단 감사

고정 설정의 UTC 타임스탬프는 2026-12-03 14:59:43이며 SHA-256은 [고정 평가 파일](frozen-evaluation.json)과 [검산 기록](validation.json)에 연결된다. 가장 이른 보류 검증 산출물의 기록 시각보다 앞선다. Phase 5A 정책 비교 및 평가 설정과 Host·시뮬레이터 소스를 해시로 고정했다. 표와 모델 집계 실행 코드는 고정 이후 완성했으며 그 실행 소스를 Phase 5 handoff에서 검증하고 결과를 byte-identical로 재생성했다. Phase 5A의 162개 기존/Post-first 시퀀스 전 이벤트 일치를 다시 계산했다.

공유 1슬롯의 보류 B0 원본 파일 block 2에서 첫 패치의 egress staging은 20.903초에 준비됐고, Host worker가 다음 패치 prep을 끝낸 41.785초에 시작했다. 이 예에서는 post 자체의 자원 대기는 0초였다. Prepared 경계에서도 non-preemptive prep 및 staging에 따른 첫 결과 지연이 발생할 수 있다.

두 최초 실행은 통째로 보존했다. patch_5_0 최초 warmup에는 31,601.247초의 post, 1,618.988초의 C3 prep과 실측 첫 CPU 반복 201.586초가 있었다. patch_1_3 첫 CPU 반복은 220.302초였다. Windows 시스템 로그에 해당 실행 시간대의 Kernel-Power 506/507 및 시간 변경 이벤트가 남았으며, 원본 타이밍은 monotonic 상대시간을 쓰므로 각 반복의 정확한 이벤트 매핑에는 한계가 있다. 재측정 기준은 중단과 비정상 wall 시간의 확인 후 적용했다. 사전에 고정한 outlier 필터는 없었다. 모델 평가와 요약 전, 두 패치 모두 warmup·prepared·encoder·원본 경계 **65행씩 전 구간**을 같은 설정으로 다시 측정했다. 가장 긴 실측 원본 경계 시간은 재측정에서 각각 22.690초와 28.558초였다. [시스템 이벤트, UTC](windows-interruption-events.csv) · [최초·재측정 해시](../evidence/manifest.json)

## Phase 0–5 근거

- Phase 0의 입력·출력 및 시간 경계는 EXP-014 인수인계와 EXP-015 실험 문서에 있다. Phase 1은 patch_3_2 원본 지문, FP64 CPU, C3 wire와 독립 F18 검증을 연결했다.
- Phase 2A는 배타적 stage 측정과 원본 파일/희소 출력/CSV 경계를 기록했다. Phase 2B는 4패치의 full/prepared 및 B0/C3 실측을 제공했다. Phase 2C는 scalar/vector와 CPU CSR 후보를 동일 입력에서 비교해 vectorized FPGA Host와 기존 CPU canonicalization을 채택했다. Phase 2A의 당시 소스 지문은 Phase 2B의 역사 기록과 대조했다.
- Phase 3 소프트웨어 입력 1,944개를 원시 타이밍에서 다시 계산했다. Phase 4는 전체 993개, 정상 완료 993개, 이벤트 27,804개다. Phase 5는 장치 30조건, 시퀀스 1,935개 중 **1,875개 정상 완료와 60개 B0 용량 제외**, 기본 시나리오 이벤트 42,000개다. Host 실측 workload는 개발 4개와 보류 5개이며 모델 조건 수와 별개다.
- EXP-014 LF-normalized 공개 소스 15개와 raw ZIP 엔트리 45개를 검산했다. EXP-015 evidence ZIP과 개별 항목은 raw bytes SHA-256으로 보호한다. Phase 5 최종 review 산출물 25개를 확인했다.
- PR #9 병합 커밋 `e8fe1594ff4d52dc705fce73580d55045a8e3eba`의 clean checkout에서 원본 ENACT 데이터 없이 회귀 테스트 108/108을 통과했다. Phase 3 투영을 재산출했고, Phase 4/5의 결정적 산출물 12/25개와 최종 CSV·SVG·설정 14개가 바이트 단위로 일치했다. 두 단계의 실행 출처 handoff JSON은 바이트 비교에서 제외했으며 Host/CPU 원시 타이밍은 보존본을 사용했다. [PR #9](https://github.com/MinJuTur/enact-fpga-accelerator/pull/9)

[문서 및 PowerShell 재현](handoff.md) · [시간·버퍼 비교](overlap-by-boundary.svg) · [형식 trade-off](format-tradeoff.svg) · [Host 벡터화](host-vectorization.svg) · [CPU 대비](cpu-vs-fpga.svg) · [대역폭](bandwidth-crossing.svg) · [장치 가정](device-assumptions.json)
