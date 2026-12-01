# EXP-013 설계 조건 및 입력 절감 범위

분모는 각 패치의 64 KiB B3 Ordered direct cell-cached kernel DRAM 전체다. 비교는 Full F18 packed support, linked X, early finish 조건이다. 관찰치는 같은 패치의 B3 Temp row와 Ordered direct 사이의 X payload 및 row pointer read 차이다. 이 두 결과의 실제 CSR 경로에는 차이가 있으므로 관찰치는 입력 항목 비교에만 사용한다.

| 패치 | 관찰된 입력 차이 B (% 기준) | Linked X 1회 + bin당 pointer 2개 B | Linked X 1회 + 고유 pointer 1회 B |
| --- | ---: | ---: | ---: |
| patch_3_2 | 2,979,490 (4.78%) | 2,994,962 (4.80%) | 4,218,394 (6.77%) |
| patch_3_5 | 920,262 (5.28%) | 920,262 (5.28%) | 1,371,590 (7.86%) |
| patch_5_5 | 3,567,902 (5.05%) | 3,762,500 (5.33%) | 4,488,076 (6.36%) |
| patch_1_2 | 1,701,326 (3.55%) | 1,721,296 (3.59%) | 2,641,744 (5.51%) |

두 가정 열은 절감 가능량이다. 계산식은 baseline의 X payload+pointer bytes에서 EXP-011의 linked X once-read 6 B payload와 가정한 pointer 비용을 뺀 값이다. 첫 가정은 canonical linked row마다 8 B 포인터를 두 번 읽어 16 × linked bins B를 쓴다. 두 번째는 compact linked CSR의 연속 pointer 배열을 각각 한 번 읽어 8 × (linked bins + 1) B를 쓴다고 가정한다. 두 경우 모두 출력 및 기타 kernel 비용은 Ordered direct와 동일하다고 둔다. 두 번째는 순서 제약과 포인터 재사용 관리비를 포함하지 않은 낙관적 시나리오다. 관찰값과 이 가정들은 전역 이론 상한이나 구현 결과로 취급할 수 없다. [계산 원단위 및 원본 ID](input-reuse-headroom.csv)

## 손익 조건

같은 예산·산술·출력 의미에서 실제 X 절감량이 추가 partial read/write, schedule/control metadata, CSR 출력 재정렬, address/index 관리의 순증가 합계를 넘어야 한다. 각 항목은 kernel DRAM 바이트로 비교하고, PCIe H2D/D2H의 변화는 별도 보고한다. 예를 들어 patch_3_5에서 관찰된 입력 차이만큼 절약하더라도, 추가 kernel 비용이 920,262 B에 도달하면 총량이 기존 Ordered direct와 같아진다.

1. **Shared-bin-aware cell grouping** · 공유 bin 사용을 같은 그룹에서 모으고 실제 X payload·pointer 중복 읽기를 센다. 스케줄이나 descriptor 추가 바이트를 같은 경계에서 기록한다.
2. **Bounded whole-cell accumulation** · 슬롯 또는 row가 점유하는 실제 capacity를 그룹 경계에서 재고, spill이나 overflow한 host 메모리 배치를 별도 계상한다. 기준 비교는 64/512 KiB의 Ordered direct cell-cached다.
3. **Order-aware sparse output** · 출력 가능 순서를 그룹 구성과 함께 고려한다. Out-of-order 결과를 수용하려면 CSR pointer, index, value 재정렬 비용을 도입한 경로와 직접 출력 가능한 경로를 구분한다.

선정된 네 개발 패치에서만 설계 가설을 수립했다. 이 단계에서는 그룹화 정책 구현, 최적화 효과 검증, 평가 패치 튜닝을 수행하지 않았다. [실측 범위 대신 사용한 논리 모델 비교](baseline-selection.json)
