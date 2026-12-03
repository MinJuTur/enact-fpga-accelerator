# EXP-014 최종 연구 결과

**실험·최종 감사·문서 정리 완료 및 main 반영 완료(2026-12-03).** [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). 감사 기준은 `be7c3e177c2af7a7d1ee5024eac1f50f5647e6e1`이다. 공동 기록의 상태는 별도로 관리한다.

## 확정한 연구 설계

B3 Ordered direct Cell-cached의 cell ordinal 순서, early finish, whole-row LRU와 canonical ordered direct CSR을 유지한다. Assignment C의 full 18,085 feature ordinal을 사용한다. 기본 C3는 외부 6 B X entry의 u32 gene을 u16으로 좁혀 **u16 gene + u16 count = 4 B**로 저장하고, 행 directory는 u64에서 **u32 entry offset**으로 줄인다. u32 linked bin map과 12 B S0 fixed edge(u32 bin, u32 cell, u24 q, u8 flags)는 유지한다.

C3는 64 B v2 header 뒤에 map, directory, X entries, schedule을 little-endian으로 연속 저장한다. Packed 섹션 padding은 0이다. Directory offset은 entry 단위이며 `entry_base + stride × offset`을 넓은 정수로 계산하고 u64 범위를 검사한다. Feature 차원·ordinal 또는 offset이 좁은 폭을 넘으면 해당 필드만 넓힌다. Header가 실제 폭을 나타낸다. Pointer만 넓으면 C1, gene만 넓으면 C2, 둘 다 넓으면 B0 v1이다. Exact/rounded unity, q=0과 last를 보존한다.

경로 B는 compact packet을 FPGA DRAM에 저장하고 필요할 때 복원하는 모델이다. Cache는 기존 decoded 6 B entry다. M1은 1,600 B 기본 reserve에 독립 decoder state 96 B를 더한다.

| 총예산 | Reserve | X cache | Accumulator |
| --- | ---: | ---: | ---: |
| 64 KiB | 1,696 B | 15,960 B | 47,880 B |
| 512 KiB | 1,696 B | 130,648 B | 391,944 B |

이 용량 판단은 단일 ingress beat와 보수적 I/O 합계에 근거한다. 실제 FPGA arbitration과 backpressure는 미검증이다. F18/I11은 value 및 traffic의 주 산술 후보이고 F23/I11은 입력 형식 민감도에 사용했다. 두 정밀도와 PE 인터페이스는 팀 최종 합의 전이다. [wire 상세](../../experiments/exp014/phase3.md) · [EXP-013 기준](../exp013/handoff.md)

## 핵심 수치

| H2D | B0 | C3 | C7 | C3 바이트 가중 절감 |
| --- | ---: | ---: | ---: | ---: |
| 개발 4패치 | 87,292,506 B | 60,032,892 B | 57,350,774 B | 31.23% |
| 보류 5패치 | 78,846,156 B | 53,998,752 B | 51,921,087 B | 31.51% |
| 전체 9패치 | 166,138,662 B | 114,031,644 B | 109,271,861 B | **31.36%** |

패치당 실제 packed H2D를 한 번 집계했다. C3의 패치 동일 가중 평균은 31.13%, 범위는 29.64~32.14%다. 동일 패치·예산에서 **C3/M1 경로 B와 B0/M0**를 비교한 9패치 논리 kernel 절감은 64 KiB에서 16.06~16.69%, 512 KiB에서 15.96~16.62%다. 두 예산의 최소~최대를 합쳐 miss-only map 포함 모델은 13.18~15.62%, **section을 64 B로 정렬하고 pointer/row 요청을 독립 64 B granule로 올린 모델**은 10.48~13.81%다. 후자는 인접 요청 병합과 map granule을 포함하지 않는다. [집계 CSV](final/summary.csv)

총 패킷 94개, 직접 F18 CSR 23개, 접근 trace 36개, 경로 B 재계상 124행을 감사했다. 547행 manifest는 역사적 조건을 구분한다. 보류 C3의 다섯 직접 CSR 집계가 독립 oracle과 일치했다. 입력 절감은 기존 양자화 표현의 무손실 복원에 대한 결과다. [감사와 대표 재현](phase6/README.md)

## 왜 C3인가

개발에서 X1이 H2D 27.12~30.78% 절감을 제공했고, X3는 u32 pointer로 추가 225,672~611,724 B를 줄였다. C3는 고정 stride와 동일 6 B decoded cache를 유지해 주소 계산 및 복원이 단순하다. M1 동일 총예산의 value 모델과 보류 평가에서 적용 가능성을 확인했다.

C7은 X 폭 축소에 가변폭 schedule을 더해 C3보다 5,176~993,406 B를 더 줄인다. PCIe 8 GB/s, DRAM 16 GB/s 가정의 직렬 절감 상한은 0.001294~0.248352 ms다. 개발 `patch_5_5`의 C7 encode 중앙값은 약 0.20 ms 짧았고, 보류 `patch_6_0`·`patch_4_5`의 반복별 차이는 조건부 손익분기점을 넘나들었다. X2 gene delta는 `patch_5_5`에서 X1+X3 대비 1,132,813 B 추가 절감이 예측됐다. C7과 X2의 적용 가능성은 실제 디코더·접근 조건에 따라 달라진다. [손익분기와 예외](phase6/supplement/trade-off.csv)

## 그림

논문에는 [H2D](final/h2d.svg), [kernel DRAM](final/kernel.svg)을 우선 추천한다. 공간이 허용되면 [C3/C7 trade-off](final/trade-off.svg)를 추가한다. [개발 ablation](final/ablation.svg)과 [주소·정렬 민감도](final/sensitivity.svg)는 발표 보충이나 가정 설명에 적합하다. 각 그림의 D는 개발, H는 보류를 뜻한다.

보류 패치는 동일 인간 대장암 조직 안에서 선정했다. 타 조직·독립 환자 일반화, FPGA 속도·에너지, 실제 DRAM 트랜잭션 및 F23 kernel은 미검증이다. [논문·발표 문안](paper-and-talk.md) · [EXP-015 전달](handoff.md)
