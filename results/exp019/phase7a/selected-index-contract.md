# 채택한 유한 gene 색인 계약 (후보 H)

Python 기능 모델(`experiments/exp019/bounded_cell_index.py`)로 구현하고 실행한 구조다. RTL, 클록, II, 포트 구성은 정하지 않았다.

## 구조

| 항목 | 값 |
|---|---|
| 테이블 | 4,096 slot, open addressing, 선형 탐사(wrap-around) |
| 해시 | `((gene × 0x9E3779B1) mod 2^32) >> 20` (12 bit) |
| entry | gene 32 b + 상태 30 b(F18) 또는 35 b(F23), bit-packed. 기존 `Layout.accumulator`의 entry 폭과 같다 |
| 빈 slot | gene 필드 `0xFFFFFFFF` (gene 번호는 18,085 미만이라 충돌 없음) |
| 상태 | value(F+11 b) + sticky overflow 1 b. 포화와 overflow 규칙은 Phase 1-B PE와 같다 |
| 테이블 크기 | F18 31,744 B, F23 34,304 B |
| 존재 bitmap | 18,085 bit = 64 bit word 283개 = 2,264 B |
| 색인 control | 32 B 예약(entry 수, 스캔 위치, spill 모드 등. 레지스터 배치는 정하지 않음) |
| entry 한도 | 3,072 (load factor 0.75). 초과하면 기존 외부 dense-row spill |
| 접근 단위 | 탐사 1회 = entry 1개 읽기(⌈(32+상태 bit)/8⌉ B: F18 8 B, F23 9 B). 갱신·삽입 = entry 1개 쓰기 |

## 연산

1. **기여 적용**: X 행의 각 (gene, count)에 대해 곱(unity bypass이면 `x << F`, 아니면 `x × q`)을 구한다. 곱이 0이면 건너뛴다. 해시 자리에서 gene이 같거나 빈 slot이 나올 때까지 탐사한다. 새 gene이면 slot을 채우고 bitmap 비트를 세운다(8 B word 읽기-수정-쓰기). 상태는 `S = A + P`, `A' = min(S, 2^(11+F) − 1)`, `ovf' = ovf OR (S > 상한)`.
2. **spill 사전 검사**: `entries + 행 길이 > 3,072`일 때만 행의 gene을 탐사해 새 gene 수를 센다(탐사 비용 계상). `entries + 새 gene 수 > 3,072`이면 색인을 flush하고 기존 참조 커널이 cell을 외부 dense 행으로 옮긴다.
3. **flush** (spill 전용): 아래 drain과 같은 스캔, 탐사, 정리 비용을 `flush_*` 카운터에 계상한다.
4. **drain**: `drain-contract.md`.

## 용량과 partition

기존 A의 accumulator 영역(M0 47,936 B, M1 47,864 B) 안에 테이블, bitmap, control을 넣었다. cache(15,984/15,960 B), staging 1,024 B, FIFO 256 B, I/O 128 B, PE 64 B는 그대로다(`memory-partition.csv`).

| 구성 | 고정 색인 구조 | 미사용 accumulator | 입력·출력 외 고정 구조 합 (+ingress 84 B) |
|---|---:|---:|---:|
| F18/4B M0 | 34,040 | 13,896 | 51,320 |
| F23/8B 또는 5B M0 | 36,600 | 11,336 | 53,880 |
| F18/4B M1 | 34,040 | 13,824 | 51,392 |
| F23/8B 또는 5B M1 | 36,600 | 11,264 | 53,952 |

한 cell이 담을 수 있는 gene은 이전 A의 약 6,180(F18)과 5,720(F23)에서 3,072로 줄었다. 최대 출력 행은 개발 2,371개, 보류 2,638개라 두 군 모두 spill이 없다. 한도(3,072)와 보류 최대 행(2,638) 사이 여유는 434 gene(14%)이며 다른 조직에서는 이 여유가 없을 수 있다.

## 관측 (개발군 36조건)

- 기여당 평균 탐사 1.029–1.104회, 최대 탐사 길이 23, 최대 load factor 0.579(patch_5_5, 2,371 gene).
- drain에서 gene당 평균 탐사 1.031–1.110회.
- 모든 cell에서 drain 결과가 참조 dict와 같았고(`index drain differs` 검사), drain 후 테이블과 bitmap이 비어 있음을 전 cell에서 확인했다(stale 검사 11,841회 이상, patch_3_2 한 조건 기준).
- spill, flush, 사전 검사는 개발군에서 한 번도 발생하지 않았다. 이 경로는 단위 테스트의 강제 용량 fixture로만 검증됐다.

## 한계

- 최악 탐사 길이는 이론적으로 한도(3,072)까지 늘 수 있다. 관측 최대 23은 개발군 표본이며 파이프라인 stall 폭은 정하지 않았다.
- 한 사이클에 몇 번 탐사할 수 있는지(메모리 포트, banking)는 미확인이다. 시간 모델은 탐사 1회 = 1 ns 프록시다.
- 해시 함수는 개발군에서만 확인했다.
