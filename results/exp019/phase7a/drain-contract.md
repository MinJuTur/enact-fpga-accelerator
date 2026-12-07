# Drain와 canonical CSR 순서 계약

기존 A는 `sorted(row)`로 gene 순서를 얻었고 하드웨어 비용이 장부에 없었다(`missing-cost-inventory.csv` M09). Phase 7-A는 비교 정렬을 쓰지 않고 존재 bitmap을 gene 순서로 스캔한다.

## 절차 (cell 하나, 비어 있지 않은 경우)

1. bitmap 283개 word를 순서대로 읽는다(2,264 B). 켜진 비트가 gene 오름차순 목록이다.
2. 목록의 gene마다 해시 테이블을 탐사해 상태(value, overflow)를 읽는다. 이 구간에서는 테이블을 지우지 않는다(탐사 사슬 유지).
3. 읽은 slot을 모두 비운다(entry 쓰기 1회씩). 0이 아니었던 bitmap word를 0으로 쓴다.
4. 결과 행은 기존 `emit_direct`/`final_write` 경로로 출력된다. DRAM 쓰기, I/O fragment, indptr 갱신은 기존 장부가 계상한다.

entry 수가 0인 cell은 스캔하지 않는다(entry 수 레지스터 사용). 출력 계약(cell 순서, gene 오름차순, 중복 없음, 값 0 제거, overflow 보존, 모든 cell의 행 포인터)은 그대로이며 개발군 36조건에서 독립 정수 oracle과 전체 배열이 일치했다.

## 비용 (계상한 항목)

| 항목 | 개발군 patch_3_2 F18/B0/M0 | 규칙 |
|---|---:|---|
| 비어 있지 않은 cell | 11,839 | |
| bitmap word 읽기 | 3,350,437 | 283 × 비어 있지 않은 cell |
| 0이 아닌 word 쓰기 | 1,885,453 | |
| drain 탐사 | 4,080,258 (gene당 1.064) | |
| entry 정리 쓰기 | 3,836,572 | gene당 1회 |
| 정렬 비교 | 0 | 정렬하지 않음 |

작은 행이 많으면 고정 283회 읽기가 gene 수보다 커진다(patch_3_5: cell당 평균 gene 약 203개). 요약 bitmap으로 빈 word를 건너뛰는 변형은 평가하지 않았다.

## 겹치지 않는 점

- C의 `sort_work`(n⌈log2 n⌉)와 B의 Host 정렬은 기존 장부 그대로다. A에 정렬 비용을 따로 넣지 않고 bitmap 스캔 비용으로 대체했다.
- 외부 dense-row fallback의 init, RMW, drain 스캔은 기존 장부가 계상한다. 색인 flush 비용만 추가로 계상한다.
- 출력 DRAM 쓰기와 D2H는 기존 값과 같다(36조건에서 참조 Phase 5 값과 일치).
