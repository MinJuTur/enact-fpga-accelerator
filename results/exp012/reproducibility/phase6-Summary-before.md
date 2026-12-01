# EXP-012 Phase 6 — 통합 분석

브랜치 exp/012-memory-traffic, 기준 HEAD 38ef093901eaecfe61838f0aeb1ff6b68f5a9c94. 분석 파일은 미커밋 상태다. 모든 트래픽은 논리 모델의 바이트 수다. 그래프의 MB는 1,000,000 B, 예산의 KiB는 1,024 B다.

## 결과 범위와 검산

| 출처 | 정상 완료 | 고유 설정 | 이번 분석에서의 사용 |
| --- | ---: | ---: | --- |
| Phase 4 | 83 | 78 | 실제 patch_3_2 비교와 보완 조건 |
| Phase 5 | 42 | 42 | 개발 3패치의 support 39개와 patch_3_2 Full value 3개 |
| 통합 | **125** | **120** | 개발 패치 직접 비교는 support 52개와 Full value 3개 |

설정의 동일성은 실제 configuration, 출력 정책, patch·scope, H5/CSV 및 CSR·edge·schedule 해시 기준으로 판정했다. Phase 4의 반복 설정 그룹은 003/012/069, 004/008, 007/068, 015/071이며 검증·이벤트 ledger가 일치했다. Phase 5 통합 결과가 인용한 Phase 4 support 13개는 원본 ID를 연결했다. 최초 FP32 저장 실패는 정상 완료 집계에서 제외했고, 유효 재실행 P4-079를 사용했다. 기록과 입력 audit를 기존 리뷰 ZIP과 바이트 단위로 대조했다. [전체 결과](integrated-results.csv) · [고유 설정](unique-settings.json) · [실패 기록](failed-attempts.json) · [소스 해시](source-hashes.json)

## 입력 재사용, partial 및 스케줄 교차

| 패치 | Linked bins | Shared bins | Shared 비율 | Raw contributions | 기여/cell |
| --- | ---: | ---: | ---: | ---: | ---: |
| patch_3_2 | 152,930 | 16,560 | 10.83% | 4,402,740 | 371.85 |
| patch_3_5 | 56,417 | 6,120 | 10.85% | 1,176,767 | 216.68 |
| patch_5_5 | 90,698 | 11,820 | 13.03% | 5,258,302 | 670.62 |
| patch_1_2 | 115,057 | 9,142 | 7.95% | 3,415,553 | 382.52 |

64 KiB에서 row·tile32·tile64의 X payload와 pointer read는 패치 안에서 서로 같았다. Partial은 스케줄에 따라 달랐다. 아래에서 Cell-cached는 cache 25%이고 공간 순서는 cache 0%다. [워크로드 원단위](development-workloads.csv) · [패치·예산별 상세](development-comparison.csv)

| 패치 | Row/tile X payload + pointer B | Cell-cached X payload + pointer B | B3 Temp row / tile32 / tile64 / cell-cached partial B |
| --- | ---: | ---: | ---: |
| patch_3_2 | 23,692,776 + 2,447,088 | 26,404,938 + 2,714,416 | 108,628,224 / 3,359,744 / 2,410,560 / 0 |
| patch_3_5 | 6,236,430 + 902,672 | 7,057,188 + 1,002,176 | 3,600,112 / 337,152 / 235,408 / 0 |
| patch_5_5 | 28,164,048 + 1,453,664 | 31,542,126 + 1,643,488 | 123,296,560 / 5,271,376 / 7,664,400 / 0 |
| patch_1_2 | 18,931,380 + 1,841,184 | 20,485,650 + 1,988,240 | 63,841,040 / 2,368,304 / 2,314,240 / 0 |

64 KiB에서 B3 Temp row의 partial은 X 이득을 네 패치 모두에서 상회했다. Tile32와 tile64는 row보다 partial을 줄였으며, 공유율이 가장 높은 patch_5_5에서는 tile32가 tile64보다 낮았다. 512 KiB에서는 네 패치 모두 row·tile32·tile64가 B3 Temp 최저에 동률이었고 partial은 0 B였다. Patch_3_2에서 B3 Temp row는 cell-cached보다 128 KiB에서 높고 256 KiB에서 낮아, 관찰된 순위 교차는 128–256 KiB 구간에 있다. 다른 개발 패치는 64와 512 KiB에서 두 순서의 순위가 바뀌었다. 정확한 교차 예산은 미측정이다. [모델별 최저·원본 ID](baseline-selection.json) · [Partial 그래프](fig4-temp-partial.svg)

## Whole-cell, key-slot 및 강한 baseline

| 패치 | B3 Temp row 64 KiB | C FIFO row 64 KiB | C 변화율 | B3 Temp row 512 KiB | C FIFO row 512 KiB | C 변화율 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| patch_3_2 | 231,587,444 | 201,566,240 | −12.96% | 121,329,380 | 201,564,728 | +66.13% |
| patch_3_5 | 37,281,422 | 55,191,950 | +48.04% | 33,615,454 | 55,191,950 | +64.19% |
| patch_5_5 | 263,482,104 | 239,666,676 | −9.04% | 139,115,336 | 234,280,716 | +68.41% |
| patch_1_2 | 158,384,824 | 156,599,880 | −1.13% | 93,936,536 | 155,918,400 | +65.98% |

표의 총량은 kernel DRAM B이며 변화율 분모는 동일 행의 B3 Temp row다. C의 64 KiB partial은 패치 순서대로 504, 0, 1,795,320, 227,160 B였다. C contribution metadata와 directory init/read/update의 합은 158,037,168 / 43,091,128 / 189,091,264 / 122,293,944 B였다. 512 KiB에서 양쪽 row의 partial은 모두 0 B였다. B3 Temp는 임시 행을 쓰고 CSR 생성 때 읽는 경로를 사용한다. C는 H2D symbolic CSR metadata와 kernel scatter를 사용한다. 같은 row·예산의 비교에는 이러한 출력 경로 차이도 포함된다. [Partial payload·metadata 및 directory 세부 항목](development-comparison.csv) · [64 KiB 스택 그래프](fig3-row-stack.svg)

같은 row 지원집합에서 C의 H2D는 B3 Temp보다 패치 순서대로 50,668,428 / 13,667,216 / 60,058,428 / 39,210,264 B 증가했다. D2H는 각각 30,798,352 / 8,462,768 / 35,921,352 / 23,700,304 B로 두 모델이 같았다. PCIe 변화는 kernel 절감률에 합산하지 않았다.

B3 Ordered direct cell-cached는 실행한 개발 패치·예산 **8/8 조합**에서 가장 낮았고, 같은 조합의 최저 B3 Temp보다 **48.25–50.53%** 낮았다. Patch_3_2의 4개 예산 Phase 4 전체 기본 행렬과 개발 패치 64/512 KiB 행렬은 별도로 선택했다. C LRU는 Phase 4 patch_3_2 row 64 KiB의 대표 조건 한 개다. [Baseline 선택·동률](baseline-selection.json) · [Patch_3_2 네 예산](fig1-patch32-model-min.svg) · [기여당 B로 정규화한 개발 비교](fig2-development-normalized.svg)

## Format 및 정확성

Phase 4 row 64 KiB의 B1/B2a/B2b/B2c 계상값은 168,537,376 / 176,074,580 / 176,074,580 / 176,090,052 B였다. 네 값은 합성 분해 지표다. 명시적 최종화를 사용하는 B3a/B3b의 kernel DRAM은 299,724,612 / 231,587,444 B였고, B3b에서 early finish를 사용했다. Cell ordered direct의 고정 support에서 F18/F23/FP32는 62,346,184 / 77,697,964 / 63,025,116 B였다. F18의 X와 edge를 함께 aligned로 바꾼 조건은 71,830,576 B였다. Staging 512 B 또는 FIFO 128 B의 단일 변경은 해당 cell 조건의 kernel 총량을 바꾸지 않았다. [전체 Phase 4 민감도](format-ablation.csv)

Full F18 value의 B3 Temp, C FIFO, B3 Ordered direct는 canonical CSR 네 배열 해시가 일치했다. 3,836,572 nnz로 Float64 대비 1,373개 key가 줄고 추가는 0개였다. Quantized-zero edge 54개, active contribution 4,401,076개, exact unity 136,398개, rounded unity와 overflow 0개였다. 독립 정수값과 overflow flag 불일치 0건을 확인했다. Support 대비 kernel DRAM 변화는 B3 Temp −64,744 B, C FIFO −62,740 B, B3 Ordered direct −21,690 B였다. D2H는 모두 −10,984 B였고 C H2D만 −18,804 B였다. Support 변화율의 해석 범위는 key 집합이다. 팀원 EXP-018 수치 정책과의 동일성은 미검증이다. [해시 및 통계](full-f18-value.json)

## EXP-013에서 비교할 입력 절감 여지

64 KiB Ordered direct cell-cached와 B3 Temp row의 관찰된 X payload+pointer 차이는 **1,701,326–3,567,902 B**, Ordered direct 전체 대비 **3.55–5.28%**였다. 별도의 이상적 once-read 가정과 비용 손익 조건은 설계 메모에 기록했다. 이 단계는 가정 기반 분석까지 수행했다. [입력 절감 원단위](input-reuse-headroom.csv) · [관찰값·가정 비교 그래프](fig5-input-headroom.svg) · [EXP-013 설계 조건](exp013-design-conditions.md)

## 재현 및 종료 상태

저장소 루트에서 기존 Python 3.11.9 환경으로 다음을 실행한다. 입력은 보존된 Phase 4/5 JSON, 리뷰 ZIP, EXP-011 소형 통계다.

    & $python -B -m experiments.exp012.phase6 --phase4 results/tmp/exp012-phase4-38ef0939 --phase5 results/tmp/exp012-phase5-38ef0939 --archive4 results/tmp/exp012-phase4-review/exp012-phase4-review.zip --archive5 results/tmp/exp012-phase5-review/exp012-phase5-review.zip --exp011 results/exp011/all --output $freshOutput
    node results/tmp/exp012-phase6-38ef0939/render-png.cjs $freshOutput

PNG에는 로컬 런타임에 설치된 sharp를 사용했다. 필요한 경우 해당 node_modules를 프로세스의 NODE_PATH로 지정한다. 분석 스크립트는 첫 구문 오류를 수정한 뒤 종료 코드 0으로 완료했고, SVG 5개와 PNG 5개를 검산했다. 초기 브라우저 PNG 경로는 실패해서 sharp로 렌더링했다. 신규 실험 및 기존 실제 데이터 재실행은 없었다. 최신 실제 B0 회귀는 Phase 7에 남겨뒀다. FPGA 속도·전력·BRAM 실측 및 평가 패치 결과는 이번 분석에 포함되지 않는다. [논문 주장과 근거](claim-evidence.md)
