# EXP-011 전체 패치 결과

명세 커밋 `ea9b704a`의 `exp/011-workload` 미커밋 구현에서 Python 3.11.9로 전체 42개 패치를 순차 실행했다. Reference와 full 각각 42/42 통과, 실패 패치 0개, 종료 코드 0이다. 재현 명령과 입력·소스 해시는 다음 파일을 참고한다. [실험 README](../../experiments/exp011/README.md#7-로컬-실행) · [전체 실행 환경](all/metadata.json) · [검증 결과](all/validation.json)

## 전체 검증과 workload

Geometry에만 있는 3,786개 셀은 모두 bin 연결이 없었다. 42개 패치 각각에서 기준 비교가 확인한 미연결 누락 셀 수와 입력 감사의 누락 수가 일치했다. 모두 기준의 0행으로 정렬했으며 geometry 세포 320,887개 전체를 지표의 분모에 포함했다. Reference는 모든 기준 출력에 대해 최대 절대 오차 2.27e-13이었다. Full은 개발 패치의 전체 셀과 나머지 41개 패치의 2,512개 표본 셀을 독립 직접 누적과 비교했고 최대 절대 오차는 5.68e-14였다. 두 모드에서 1e-7 초과는 0건이다.

전체 bin 8,731,400개 중 3,864,738개(44.2625%)가 연결됐다. 공유 bin 450,349개는 연결 bin의 11.6528%, 전체 bin의 5.1578%다. 공유 edge는 전체 4,322,734개 중 908,345개(21.0132%)다. 0 가중치 edge는 0개였고, 빈도가 가장 큰 가중치인 정확한 1의 full contribution은 130,767,192개(77.7709%)였다. 단일 연결 bin의 full contribution은 130,751,075개였다.

| 지표 | Reference 1,089 feature | Full 18,085 feature |
| --- | ---: | ---: |
| 입력 nnz | 5,843,634 | 250,543,220 |
| Geometry contribution | 3,526,449 | 168,144,117 |
| 출력 nnz | 2,130,598 | 143,673,542 |
| 출력 희소성 | 99.3903% | 97.5243% |
| 출력 CSR 합계 B | 26,850,892 | 1,725,366,220 |
| 출력 dense float32 합계 B | 1,397,783,772 | 23,212,965,580 |
| 출력 dense float64 합계 B | 2,795,567,544 | 46,425,931,160 |
| 입력 payload 1회 읽기, 4+2 B | 18,884,580 | 895,778,784 |
| 입력 payload edge replay, 4+2 B | 21,158,694 | 1,008,864,702 |
| 이론 절감 상한 B, replay 대비 | 2,274,114 (10.7479%) | 113,085,918 (11.2092%) |

Full의 패치별 contribution 중앙값은 4,103,546.5, 범위는 51–10,138,418이었다. 셀당 contribution은 전체 합계 기준 524.00, 패치별 중앙값은 483.27, 범위는 7.29–921.62였다. Full의 패치별 이론 절감률은 중앙값 11.1990%, 범위 0–13.8082%였다. Reference의 `patch_2_0`은 contribution이 0개여서 절감률의 분모가 0이며 CSV에 빈 값으로 기록했다.

4+4 B 대안에서 full의 이론 절감 상한은 150,781,224 B였다. 전체 패치의 canonical count 최댓값은 439다. 이 바이트는 gene index와 count payload만 포함한다. 실제 전송량, 캐시 절감, FPGA 성능은 측정하지 않았다.

공유 셀 쌍은 패치별 합계 237,490개다. 쌍이 있는 41개 패치에서 쌍별 거리의 패치 중앙값은 16.76–26.57 원본 geometry 단위였고, 그 중앙값은 23.39였다. 셀 쌍 payload는 다중 연결 bin을 쌍마다 세므로 재사용 상한에는 합산하지 않는다.

[패치 지표](all/patch_metrics.csv) · [분포](all/distributions.csv) · [그래프](all/workload.svg) · [전체 요약](all/summary.md) · [입력 manifest](all/patch_manifest.csv) · [경계 감사](all/boundary_audit.json)

## EXP-013 후보

두 기준에서 각각 14개 패치씩 저·중·고 순위 구간을 구성했다. 결측, 빈 패치, 후보 부족은 없었다. 서로 겹치지 않는 개발 4개와 평가 4개를 선정했다.

| 선정 기준 | 순위 구간 | 개발 | 평가 |
| --- | --- | --- | --- |
| 연결 bin 중 공유 비율 | 저 | `patch_3_2` | `patch_6_0` |
| 연결 bin 중 공유 비율 | 중 | `patch_3_5` | `patch_4_5` |
| 연결 bin 중 공유 비율 | 고 | `patch_5_5` | `patch_5_0` |
| 셀당 contribution | 저 | `patch_3_5` | `patch_4_5` |
| 셀당 contribution | 중 | `patch_1_2` | `patch_1_3` |
| 셀당 contribution | 고 | `patch_5_5` | `patch_5_0` |

`patch_4_0`은 EXP-010에서 검증한 패치로 표시했다. 평가 후보는 같은 조직의 특성을 사용해 선정했다. [선정 규칙과 전체 순위](all/selection.json)

## 입출력 ID와 경계

- 네 CSV 입력 종류의 동일한 42개 패치를 감사했다. 기준 유전자 1,089개의 이름 및 순서가 모든 패치에서 동일하다.
- 패치 bin 8,731,400행은 H5 barcode 8,731,400개에 일대일로 대응한다. 패치 간 중복 bin barcode는 0개다.
- Geometry의 320,887개 셀 ID는 패치 내·패치 간에 중복되지 않았다. Lookup과 기준 출력은 각각 317,101행이며, 패치별 행 인덱스 집합이 일치했다. 따라서 팀원 보고값 317,101은 lookup 및 기준 결과의 행 수와 일치한다.
- Geometry에만 있는 셀은 23개 패치에서 총 3,786개였다. 전체 패치 기준 검증에서 모두 공간 미연결임을 확인했다. 중복 ID가 없어 그 ID를 대상으로 하는 경계 좌표·geometry 대조는 발생하지 않았다.

[파일별 목록과 SHA-256](input-audit/patch_manifest.csv) · [경계 감사](input-audit/boundary_audit.json) · [감사 환경](input-audit/metadata.json)

## patch_3_2

EXP-011 합성 테스트 5개와 EXP-010 회귀 테스트 4개가 통과했다. 패치에서 EXP-010 C와 동일한 edge 169,733개, 공유 edge 33,363개, 0 가중치 edge 0개를 확인했다. 첫 연결 bin 분모와 개별 bin 분모의 최대 가중치 차이는 1.23e-13이었다.

| 검증 | 행렬 크기 | 출력 nnz | Geometry contribution | 최대 절대 오차 | 1e-7 초과 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reference 대 ENACT 기준 CSV | 11,840 × 1,089 | 72,166 | 135,075 | 5.68e-14 | 0 |
| Full 대 전체 셀 독립 직접 누적 | 11,840 × 18,085 | 3,837,945 | 4,402,740 | 5.68e-14 | 0 |
| 기존 EXP-002 CLI 대 ENACT 기준 CSV | 11,840 × 1,089 | 72,166 | — | 4.01e-13 | 0 |

Full 출력 희소성은 98.2076%였다. Full의 4+2 B 입력 payload 모델에서 replay 26,416,440 B와 connected bin당 한 번 읽는 23,677,512 B의 차이는 2,738,928 B(10.3683%)였다. 이 값은 지정한 payload 범위에서의 이론 상한이다.

[패치 지표](patch_3_2/patch_metrics.csv) · [분포](patch_3_2/distributions.csv) · [EXP-011 검증](patch_3_2/validation.json) · [EXP-002 회귀](patch_3_2/exp002.json) · [회귀 환경](patch_3_2/metadata.json)
