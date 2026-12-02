# EXP-014/015 handoff

## 기준 경로와 고정 파라미터

B3 Ordered direct Cell-cached는 원래 cell ordinal 순서, early finish, packed linked X 및 canonical Ordered direct CSR을 사용한다. Full 18,085 features에서 u16 count와 u32 gene index를 합쳐 X entry 6 B, X row pointer는 64비트다. F18 packed edge에는 u32 bin, u32 cell, 3 B 양자화 가중치, 1 B flag가 들어간다. Caches는 기존 whole-row LRU를 사용한다. [모델 형식과 flag](../../experiments/exp012/formats.json) · [고정 평가 설정](../../experiments/exp013/evaluation-protocol.json)

| 총 예산 | X cache | Accumulator | 고정 reserve |
| --- | ---: | ---: | ---: |
| 64 KiB | 15,984 B | 47,952 B | 1,600 B |
| 512 KiB | 130,672 B | 392,016 B | 1,600 B |

Reserve는 staging 1,024 B, FIFO 256 B, I/O 128 B, control 128 B, PE scratch 64 B다. F18/I11은 팀 합의 전 후보다. F18의 누적 폭은 29비트와 sticky overflow 1비트, 외부 value는 4 B다. F23 대안은 34비트와 overflow 1비트, 외부 8 B다. 정밀도를 바꿀 때 정확성과 포맷 비용을 함께 검증한다.

## EXP-014 형식 비교

- 동일 B3 스케줄·캐시·산술·canonical CSR을 기준으로 전송 형식만 바꾼다. 비교군의 F18 정수값과 flag를 독립 기준으로 대조한다.
- 반복 가중치, unity payload, edge metadata 및 인코딩의 순효과를 계상한다. 기존 packed X, linked X, unity bypass 및 직접 CSR 경로에 반영된 절감량은 증분 절감에 다시 합산하지 않는다.
- PCIe H2D/D2H, DRAM preload/readback 및 kernel DRAM은 별도 경계로 유지한다. 전송 헤더, 인코딩·디코딩 비용 및 포맷 확장도 해당 경계에 기록한다.

## EXP-015 비용 경계

- 선택 경로의 host 입력 준비·스케줄·인코딩, PCIe, FPGA 메모리 및 연산, 출력 해석의 비용을 포함한다. 최종 B3 경로의 host 합계는 B3를 준비하는 실제 비용으로 작성한다.
- Adaptive를 비교할 때는 후보 탐색·예측 시간과 RSS를 별도 항목으로 포함한다. 선택된 B3 경로의 비용표에서 Adaptive 탐색 항목은 제외한다.
- 논리 DRAM 바이트와 측정 또는 추정 FPGA 실행시간을 구분하고, 대역폭이나 연산률을 적용할 때 그 가정을 공개한다.

## 원본 추적

- [최종 조건 manifest](final/condition-manifest.csv)에서 패치, 예산과 정책으로 원본 JSON 경로 및 SHA-256을 찾을 수 있다.
- [개발](phase4/evidence.json)과 [held-out](phase6/evidence.json) evidence는 각각 실행 manifest, 입력 지문과 재사용 근거를 연결한다. 원본 데이터와 재실행 JSON은 로컬에 둔다.
- 세부 입출력 경계는 [개발 ledger](phase4/traffic_breakdown.csv)와 [held-out ledger](phase6/traffic_breakdown.csv)를 사용한다. [최종 감사](final/final-audit.json)는 대표 재현 및 용량 제외 분석 근거를 제공한다.
