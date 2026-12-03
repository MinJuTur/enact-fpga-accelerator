# EXP-014 Phase 5 — 사전 고정 보류 평가

## 프로토콜과 비교 범위

Phase 4 커밋 `ef96705454d16474e6fc079217e1ec05bd5db2c5`의 프로토콜 Git blob `33cfc842c1bbb5dd4702a27c9917eb08b5c14c70`와 SHA-256 `eaf357d086e70f4e771214b2e399248e3413ff72fed657b62cdcfbac78c85607`를 대조했다. 개발 코드·결과 12개는 커밋과 현재 파일의 LF 정규화 해시가 일치했다. EXP-013/011 의존 파일 61개도 기준 커밋과 대조했다. 평가 실행은 고정된 B0/C3/C7, F18 value, F23 입력 검증, 64/512 KiB 및 M0/M1 배치를 적용했다. Phase 4에서 입력 동일성으로 검증했던 C3의 CSR도 이 단계에서는 복원 패킷을 사용해 직접 계산했다. 프로토콜 또는 후보는 변경하지 않았다. [고정 프로토콜](../../../experiments/exp014/evaluation-protocol.json) · [실행 및 검증 보완](../../../experiments/exp014/phase5.md) · [무결성·환경·소스 해시](run.json)

다섯 패치는 EXP-013에서 사용한 동일 인간 대장암 조직의 패치이며 EXP-014의 형식 선정에서 보류했다. 외부 환자나 타 조직에 대한 일반화는 검증 범위 밖이다. F18/I11과 F23/I11은 팀 최종 합의 전 후보다.

## 실제 입력 패킷과 정확성

| 패치 | B0 bytes | C3 bytes (절감률) | C7 bytes (절감률) |
| --- | ---: | ---: | ---: |
| patch_6_0 | 254,442 | 173,168 (31.94%) | 167,992 (33.98%) |
| patch_4_5 | 8,978,400 | 6,209,376 (30.84%) | 5,893,197 (34.36%) |
| patch_5_0 | 27,126,792 | 18,407,340 (32.14%) | 17,961,699 (33.79%) |
| patch_1_3 | 34,788,414 | 23,792,756 (31.61%) | 22,912,964 (34.14%) |
| patch_2_4 | 7,698,108 | 5,416,112 (29.64%) | 4,985,235 (35.24%) |

F18/F23에서 패킷 크기는 각각 같고, 정밀도별 정수 q와 flag는 별도로 검증했다. F18 15개와 F23 15개 입력에서 EXP-011 fingerprint·full workload 통계, linked X와 B3 edge의 독립 nearest-even 양자화, last와 raw/active 기여, section size와 선택 폭을 확인했다. 모든 packet의 header는 64 B이며 packed padding 및 fallback은 0이었다. F18의 B0·C3·C7 15개 CSR을 실제 복원 패킷만으로 계산해 fresh oracle과 비교했다. `indptr`·`indices`·정수값·sticky overflow 불일치와 누락·중복은 0건이었다. [패킷 구성·해시](packets.csv) · [CSR 검증](validation.json)

- **소형 `patch_6_0`**은 60셀, 880 edges, 796 linked bins였다. C3는 81,274 B를 줄였다. C3의 header 64 B와 map/directory 6,372 B는 합쳐서 C3 packet의 3.72%다. C7의 60개 run header 480 B까지 포함하면 이 비중은 4.12%다. C3의 encode 반복은 1.23~1.33 ms, C7은 1.24~2.17 ms였다. 공통 준비와 C3 인코딩은 16.77초로, 소형 입력에서는 관측된 고정 준비 시간이 추가 schedule 절감보다 크게 나타났다.
- **저공유율 `patch_2_4`**는 67,063개 linked bin 중 3,895개(5.81%)가 공유됐다. C3의 2,281,996 B 절감은 같은 linked row와 map을 유지한 상태에서 X entry 폭 2,013,740 B와 pointer 폭 268,256 B를 줄인 결과다. 기존 linked X의 재사용 효과는 이 수치에 가산하지 않았다.

## 계산 및 측정 경계

H2D 집계는 패치당 packet 1개만 합산한다. Kernel 합계는 64/512 KiB를 따로 산출한다. 주 표는 경로 B에서 B0/M0와 C3·C7/M1을 비교한다. 동일 분할 B0/M1은 분할 변경과 형식 효과를 분리한다. Packed 패킷은 실제 bytes이며, kernel·map·정렬은 관측 접근 trace와 wire section을 이용한 논리 재계상이다. Map 전체를 초기 preload에 포함하고, kernel 보완 모델에서는 miss마다 original ordinal을 sorted map에서 찾아 probe당 4 B를 양쪽에 부과한다. 16/64 B 독립 pointer/row 요청은 요청별 overfetch를 모델링하고 인접 요청 병합을 적용하지 않는다. [조건별 주 비교](primary.csv) · [A1/A2/B ledger](traffic.csv) · [주소와 정렬](alignment.csv)

A1은 압축 H2D 이후 스트리밍 확장과 기준 B0 preload를 가정한다. A2는 추가로 압축 packet 전체의 DRAM write 및 read를 각각 계상한다. A1·A2 kernel은 해당 메모리 분할의 B0 value ledger다. D2H와 DMA readback은 F18 canonical CSR로 유지한다. F23의 kernel이나 출력 ledger를 계산하지 않는다.

## 기준 실행 및 M1 용량

F18 B0/M0 10개 중 EXP-013 value 보존본 5개를 재사용해 fingerprint·case SHA·설정·CSR와 새 접근 trace를 확인했다. 보존본이 없던 정확한 패치·예산 5개는 새 전체 모델로 실행했다. B0/M1 10개도 모두 새로 실행했다. 따라서 전체 모델은 **신규 15개, 검증 후 재사용 5개**이며, 새 접근 trace는 20개다. 경로 B의 패킷 기반 재계상은 부가 분할 포함 60행, 주 조건은 30행이다. A1/A2를 합친 경계 표는 180행이다. 실패·누락·fallback·infeasible 0건이었고 F18 독립 및 모델 CSR의 overflow는 모두 0이었다. [기준과 M1 ledger](baseline-ledgers.csv) · [조건 manifest](condition-manifest.csv)

M1의 총 reserve는 1,696 B다. Cache/accumulator는 64 KiB에서 15,960/47,880 B, 512 KiB에서 130,648/391,944 B다. M0→M1에서 `patch_2_4/64`의 eviction이 1회 증가했다. 모든 조건의 hit, miss, streamed-edge 및 kernel 합계는 분할 변경 전후 동일했고 spill/reload는 0이었다. 최대 accumulator peak는 40,983 B다. 기존 transfer와 동시 사용을 포함한 보수적 총 peak는 **57,482 B / 172,528 B**로 64/512 KiB 각 예산 안에 있었다. 독립 decoder state 96 B와 단일 ingress beat의 I/O bound를 적용한 논리 용량 검증이다.

예를 들어 `patch_6_0` 64 KiB C3의 H2D는 173,168 B다. A1은 254,442 B를 preload하고, A2는 압축 write/read 346,336 B를 추가해 ingress DRAM이 600,778 B다. B의 preload는 173,168 B이고 논리 kernel은 455,732 B다. A1/A2의 kernel은 545,690 B이고 D2H 및 readback은 각각 270,168 B다.

## 개발과 보류 결과 비교

아래의 평균은 패치 동일 가중, 가중률은 전체 절감 bytes / 전체 기준 bytes다. B의 후보는 M1이며 분모는 동일 패치·예산의 B0/M0다. 이 평가에서는 B0/M1 kernel 합계가 B0/M0와 같아 순수 형식 절감률도 같다.

| 범위 | 형식 | 개발 범위 | 보류 범위 | 보류 평균 / 가중률 |
| --- | --- | ---: | ---: | ---: |
| packed H2D | C3 | 30.06~31.98% | 29.64~32.14% | 31.24% / 31.51% |
| packed H2D | C7 | 33.91~34.76% | 33.79~35.24% | 34.30% / 34.15% |
| B kernel 64 KiB | C3 | 16.06~16.36% | 16.10~16.69% | 16.35% / 16.19% |
| B kernel 512 KiB | C3 | 16.04~16.30% | 15.96~16.62% | 16.21% / 16.16% |
| B kernel 64 KiB | C7 | 16.89~18.42% | 16.79~19.33% | 17.73% / 17.33% |
| B kernel 512 KiB | C7 | 16.87~18.37% | 16.77~19.27% | 17.60% / 17.30% |

C3는 일부 보류 패치에서 개발 범위의 최소·최대를 벗어났지만 모든 평가 조건에서 양의 절감을 유지했다. Map 보완 모델에서 양쪽에 동일 적용한 추가 논리 bytes는 27,852~9,624,004 B였고, C3 순 절감률은 13.18~15.62%였다. Packed 대비 최대 말단 16/64 B padding은 13/60 B, section padding은 34/157 B, 고정 4 KiB DMA block 규약의 최대 마지막 padding은 4,040 B였다. 요청별 64 B granule 모델에서 C3 kernel의 절감은 packed 주소 기준 12.47~13.81%, section 정렬 기준 10.48~13.81%였다. 이 비교는 요청 병합 및 map granule을 포함하지 않으며 물리 DRAM 트랜잭션 예측 검증은 남아 있다. [개발·보류 집계](development-held-out.csv) · [정렬 비교](alignment-comparison.csv) · [그래프](comparison.svg)

Host는 1 thread에서 F18 형식별 warm-up 1회와 측정 3회다. 공통 load/Assignment C, 정렬, linked X, 양자화는 패치별 1회 관측을 공유했다. H5/CSV 읽기와 Assignment C는 고정 프로토콜의 통합 스테이지다. Format 검사·section bytes 조립·join과 in-memory decode를 나누고, 공통 validation 및 source audit/hash는 배포 준비 합계에서 분리했다. 그래프 및 표의 FPGA 시간은 실측 범위 밖이다. [반복별 timing](timing.csv) · [중앙값과 범위](timing-summary.csv)

| 패치 | B0 encode/decode ms | C3 encode/decode ms | C7 encode/decode ms | 공통 준비 + C3 encode |
| --- | ---: | ---: | ---: | ---: |
| patch_6_0 | 0.97 / 1.10 | 1.25 / 0.96 | 1.46 / 2.09 | 16.77 s |
| patch_4_5 | 6.18 / 12.47 | 12.35 / 20.57 | 12.95 / 70.47 | 22.85 s |
| patch_5_0 | 14.91 / 25.35 | 22.41 / 31.96 | 29.02 / 118.35 | 20.13 s |
| patch_1_3 | 25.25 / 38.39 | 37.94 / 51.77 | 70.39 / 325.10 | 32.45 s |
| patch_2_4 | 5.27 / 11.18 | 11.97 / 21.33 | 14.89 / 135.46 | 28.72 s |

준비 및 C3 인코딩 합계는 보류 16.77~32.45초, 개발 19.89~25.69초다. 패치 간 범위 차이는 workload와 공통 로드의 관측 차이를 포함한다. 표본 최대 RSS는 1,754,193,920 B였다.

**고정 C3 선택은 다섯 패치에서 지지됐다.** C7은 C3보다 H2D·preload·schedule에서 각각 5,176~879,792 B를 추가 절감했다. PCIe 8 GB/s와 DRAM 16 GB/s 가정에서 세 구간의 직렬 합계 상한은 0.001294~0.219948 ms다. 다섯 패치의 C7 추가 encode 중앙값 차이는 0.203~32.457 ms로 모두 각 직렬 상한보다 컸다. 이 중앙값 기준의 C7 우위 사례는 0/5다. 다만 `patch_6_0`과 `patch_4_5`의 같은 반복 번호 차이는 손익분기 상한을 양쪽으로 넘나들었다. 이 변동을 반례 가능성으로 기록한다. 입력 타이밍을 재조정하거나 C3 채택 규칙을 변경하지 않았다. 중첩이 가능하면 직렬 합계에서 이용할 수 있는 시간이 달라진다. 실제 decoder 및 전체 시스템 우열은 미확정이다. [손익분기](break-even.csv)

기존 합성·회귀 테스트 63개가 1.617초에 통과했다. AnnData fixture의 중복 이름 경고가 2개 있었다. EXP-013 blob 81개 및 보존 증거 240개도 검증했다. 개발 재실행, F23 kernel, cache 내부 4 B, FPGA 실측 및 EXP-015의 시스템 모델은 실행 범위 밖이다.

## Phase 6 감사 입력

패치별 원시 근거는 `results/tmp/exp014-phase5/<patch>/`의 `packets.csv`, `traffic.csv`, `alignment.csv`, `validation.json`, `run.json`이다. 경로와 각 파일 SHA-256을 요약 JSON에 남겼다. 후속 감사에서는 이 원시 파일과 요약의 일치, 재사용한 EXP-013 case SHA, 직접 CSR oracle, 대표 packet/access 재실행 및 증거 보존 범위를 확인한다. Phase 6의 재실행·결론 확정은 이 단계 범위에 포함하지 않는다. [조건 manifest](condition-manifest.csv) · [검증 및 원본 근거 연결](validation.json)
