# EXP-014 Phase 4 — 개발 비교와 형식 선정

## 입력 패킷과 정확성

개발 네 패치 × F18/F23 × 8형식의 64개 패킷을 실제 생성하고 bit-exact로 복원했다. Phase 2 packed 크기와 오차는 0 B였다. Phase 3의 기존 32개 패킷 해시와 활성 기여, Phase 2의 B0 8개 해시가 일치했다. 실제 폭 fallback은 0건이었다. Phase 3과 같은 64 B 헤더, u16 count, u32 linked map, canonical CSR 및 overflow를 유지했다. 네 패치의 F18 B0/C7 총 8개 CSR은 각각 복원 패킷만으로 계산해 패치별 독립 oracle과 비교했다. 다른 F18 형식의 CSR 동일성은 복원 입력의 완전 일치에 근거한다. F23은 입력 round trip만 검증했다. [패킷 세부표](packets.csv) · [ablation](ablation.csv) · [CSR 및 전체 ledger](validation.json)

| 패치 | B0 H2D B | C1 B | C3 B | C7 B |
| --- | ---: | ---: | ---: | ---: |
| patch_3_2 | 27,549,540 | 19,657,036 | 19,045,312 | 18,051,906 |
| patch_3_5 | 7,665,474 | 5,586,664 | 5,360,992 | 5,000,989 |
| patch_5_5 | 30,293,370 | 20,969,388 | 20,606,592 | 20,021,448 |
| patch_1_2 | 21,784,122 | 15,480,228 | 15,019,996 | 14,276,431 |

B0 대비 전체 packed H2D 절감은 C1 **27.12~30.78%**, C3 **30.06~31.98%**, C7 **33.91~34.76%**다. C3의 u32 pointer는 C1 대비 225,672~611,724 B를 추가 절감하고 고정폭 주소 계산을 유지한다. C7의 S3는 C3 대비 360,003~993,406 B(원래 B0 H2D의 1.93~4.70%p)를 더 줄인다. [H2D 및 kernel 비교 그래프](comparison.svg)

## 기준 ledger 재실행

EXP-013 value 보존본 5개는 SHA-256, 설정, 입력·스케줄·CSR와 새 접근 trace를 대조했다. Phase 2의 투영 3개는 원래 B3 value 모델로 새로 실행했다. 세 조건의 kernel 합계와 투영값이 각각 일치했다.

| 투영 조건 | 기존 예상 B | 새 B3 value B | 차이 B |
| --- | ---: | ---: | ---: |
| patch_1_2 / 512 KiB | 47,873,628 | 47,873,628 | 0 |
| patch_3_5 / 512 KiB | 17,388,408 | 17,388,408 | 0 |
| patch_5_5 / 64 KiB | 70,563,060 | 70,563,060 | 0 |

M1의 8개 완료 value 실행을 포함해 새 전체 모델 실행은 11개, 보존 전체 모델의 재사용은 5개다. 16개의 실제 관측 trace를 만들었으며, 기존 분할 주 비교 32개 및 M1 32개를 실제 패킷 section 크기로 재계상했다. 입력 활성·출력 포화 및 CSR, 부분합, 주소 index는 동일한 decoded stream과 분할의 실행 근거를 공유한다. [기준 실행 및 cache counters](baseline-ledgers.csv) · [M0 주 비교 32조건](main-comparison.csv)

## 전송 및 동일 총예산

B 경로는 실제 H2D packet을 그대로 preload한다. Kernel에는 순차 schedule과 miss별 pointer·X row의 유효 바이트를 반영한다. A1은 압축본을 스트리밍 복원하여 기존 B0 크기만 preload하는 조건부 모델이다. A2는 같은 B0 preload와 별도로 압축본의 write/read 각각 1회가 든다. 예를 들어 `patch_3_2` C3는 H2D와 B preload가 19,045,312 B이고, A1 preload는 27,549,540 B다. A2는 38,090,624 B를 더 읽고 쓰며, 두 입력 영역의 동시 크기는 46,594,852 B다. A1·A2의 kernel은 동일 분할의 원래 B3 ledger를 사용한다. 입력 압축은 D2H/readback의 canonical CSR 크기를 바꾸지 않는다. [A1/A2/B 192조건](traffic.csv)

M0의 reserve 1,600 B는 기존 control 공유가 필요한 조건부 비교다. M1은 96 B를 독립 state로 확보하고 cache/accumulator를 15,960/47,880 B 또는 130,648/391,944 B로 재분할했다. 단일 ingress beat와 보수적인 I/O 100 B bound를 기존 128 B scratch와 대조했다. M1 B0는 같은 분할의 대조군이며 배포 B0는 M0다. C3의 고정폭 parser와 C7의 가변폭 parser에 같은 96 B를 보수적으로 provision해 분할 효과를 별도로 확인했다. 후보별 최적의 decoder 크기는 RTL 설계 후 검증 대상이다. [동일 분할과 용량](baseline-ledgers.csv)

기존 B3 ledger에서 별도 부과하지 않은 map은 original-bin cache tag 확인 이후 miss에서만 sorted map을 탐색하는 보완 모델로 계상했다. Miss 수와 probe당 4 B를 B0와 후보에 동일 적용했다. 16/64 B packet 말단·section 정렬, 4 KiB DMA 블록/최종 beat 및 독립 랜덤 row read의 overfetch는 별도 민감도다. 물리 DRAM 트랜잭션 및 실제 FPGA burst는 미측정이다. [주소·정렬 민감도](alignment.csv)

| B 경로, M1 후보 / M0 B0 | 64 KiB kernel 절감률 | 512 KiB kernel 절감률 |
| --- | ---: | ---: |
| C1 | 13.48~14.89% | 13.44~14.88% |
| C3 | 16.06~16.36% | 16.04~16.30% |
| C7 | 16.89~18.42% | 16.87~18.37% |

M1 B0의 분할 효과는 `patch_3_2` 64 KiB에서 miss 1회와 eviction 1회가 늘어 +232 B였다. 같은 조건 C3/C7은 payload·pointer가 좁아져 분할 증가분이 +152 B였다. 512 KiB의 `patch_3_2`와 `patch_5_5`에서 eviction만 1회씩 증가했고, 다른 예산·패치의 kernel 바이트는 분할 변경 전후가 같았다. Oversized/staging 정책 유지, spill/reload 0, 출력 CSR 일치를 확인했다. M1에서 최고 accumulator peak는 18,392 B, 모델 peak에 I/O 84 B 동시 사용을 추가한 보수적 전체 peak는 64/512 KiB에서 각각 34,666/149,660 B였다. 이 실행 가능성은 단일 beat 논리 모델의 결과다. [M1 ledger와 peak](baseline-ledgers.csv)

Miss별 map 비용은 3,695,372~11,049,208 B다. Map sensitivity를 양쪽에 적용한 C3의 순 kernel 절감률은 13.45~14.72%였다. 정렬 모델에서 최대 packet 말단 16/64 B 패딩은 15/62 B, section 경계는 46/214 B였다. 예를 들어 `patch_3_2` 64 KiB M1 C3의 X payload+pointer 18,953,656 B는 packed 주소에서 독립 16/64 B granule마다 읽으면 23,007,456/39,224,384 B다. 이 overfetch 모델에는 인접 요청의 병합이나 map granule이 없다.

## Host 비용 및 최종 선택

| 패치 | B0 encode / decode ms | C1 | C3 | C7 | 공통 준비 + C3 encode |
| --- | ---: | ---: | ---: | ---: | ---: |
| patch_3_2 | 14.80 / 27.00 | 26.68 / 40.00 | 22.03 / 39.42 | 45.85 / 236.39 | 25.690 s |
| patch_3_5 | 4.95 / 8.94 | 7.12 / 13.42 | 6.71 / 11.65 | 13.50 / 87.89 | 19.888 s |
| patch_5_5 | 15.47 / 22.24 | 40.51 / 49.89 | 35.41 / 38.80 | 35.22 / 146.55 | 20.998 s |
| patch_1_2 | 11.46 / 21.42 | 23.91 / 29.26 | 18.23 / 28.63 | 25.04 / 151.27 | 23.726 s |

Encode/decode는 warm-up 1회 후 각 3회 중앙값이다. 공통 준비는 패치별 단일 입력 로드·정렬·linked X·양자화 관측이다. 배포 준비 합계에서 공통 검증, source audit/hash, CSR과 파일 출력은 별도 열로 둔다. 측정 구간의 표본 최대 RSS는 1,674,952,704 B였다. S3는 추가 section 전처리와 가변폭 Python parser를 사용한다. Phase 4는 공통 검증을 분리하여 이전 Phase 3의 encode 시간과 측정 범위가 다르다. [반복 및 단계별 시간](timing.csv)

**기본 형식은 C3, 주 전송 경로는 B, 후보 메모리 배치는 M1으로 선정한다.** C3는 모든 패치에서 비트 정확성·총예산 조건을 충족했고 C1의 저장 단순성을 유지하면서 pointer를 줄였다. 범위를 벗어난 field만 넓히며 pointer만 넓으면 C1, gene만 넓으면 C2, 양쪽 모두 넓으면 B0로 fallback한다. 선정은 논리 비용과 구현 난이도에 근거한 잠정 아키텍처 결정이다.

C7은 C3 대비 360,003~993,406 B를 H2D, preload 및 순차 schedule에서 각각 줄인다. 가정한 PCIe 8 GB/s와 DRAM 16 GB/s에서 H2D 절감시간은 0.045~0.124 ms, preload 및 kernel은 각각 0.023~0.062 ms다. 구간이 직렬이라는 낙관적 한계도 0.090~0.248 ms다. 세 패치의 C7 encode 중앙값 증가는 6.79~23.83 ms였고, `patch_5_5`는 −0.20 ms 차이였다. 이 한 패치에서는 소프트웨어 encode 측정치만으로 C7의 손익을 판정할 수 없다. C7은 추가 decoder 비용과 실제 전송 중첩이 확인될 때의 비교 대안으로 유지한다. Phase 5 동안 선택 조건이나 임계값을 튜닝하지 않는다. X2는 Phase 2에서 `patch_5_5`에 한해 X1+X3 대비 추가 이득이 있던 보류 후보다. [조건부 손익분기](break-even.csv) · [고정 평가 프로토콜](../../../experiments/exp014/evaluation-protocol.json)

## 실행 재현

Phase 4는 Python 3.11.9, 기존 가상환경, OpenBLAS 1 thread와 Phase 3 HEAD를 사용했다. EXP-013 역사적 blob manifest는 기준 병합 커밋에서 81개, 보존 증거는 240개(역사 JSON 202개 포함) 검증을 통과했다. EXP-014 HEAD 전체에 처음 역사적 blob 검사를 적용했을 때 추가 파일 때문에 manifest 범위가 달라 실패했다. EXP-013 기준 tree로 다시 실행한 뒤 EXP-010~013과 공유 `src/` 경로가 그 기준에서 변경되지 않았음을 확인했다. 기존·Phase 3 합성 테스트 63개는 통과했고 AnnData fixture의 중복 관측 이름 경고 2개가 있었다. 정렬 경계와 동일 총예산의 M1 분할 합성 산술도 통과했다. [실행 명령과 측정 경계](../../../experiments/exp014/phase4.md) · [환경·입력·소스 지문과 원시 타이밍](run.json)
