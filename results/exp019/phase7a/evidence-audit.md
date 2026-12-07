# Phase 7-A 근거 감사

이 단계는 Phase 6-B 결과를 본 뒤 발견한 비용 누락의 **사후 보완 연구**다. 봉인된 Phase 6-A/6-B 평가와 섞이지 않도록 새 코드, 새 프로토콜(`protocol.json`), 새 폴더(`results/exp019/phase7a/`)로 분리했다. 기존 평가에 처음부터 모든 비용이 포함돼 있었던 것처럼 읽히면 안 된다.

## 1. 기존 근거 보존

- 평가 프로토콜 `5e7bef30…daff79c`, 소스 manifest `68fea02c…917161c0`, Phase 5 프로토콜 `a1831a49…da00da83d`, PE 참고 명세 `9de1cd9b…1af84` 모두 일치(`regression-results.json`의 `integrity`).
- 봉인 소스 118개와 동결 artifact 6개가 `verify_seal`을 통과했다.
- Phase 6-B 원시 체크포인트(main 162, replay 7, reproducibility 1) 170개의 SHA-256이 Kiro 인수 기록과 같다(변경 0).
- Phase 7 산출물 32개의 SHA-256이 Phase 7 `manifest.json`과 같다(변경 0).
- Git: HEAD `4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132`, 신규는 untracked 파일뿐이며 staged 없음.
- 회귀 170/170 통과(기존 162 + 신규 8). 제거하거나 완화한 테스트는 없다.
- 신규 코드: `bounded_cell_drain.py`, `bounded_cell_index.py`, `cell_cost_audit.py`, `phase7a.py`, `phase7a_report.py`, `phase7a_cache_audit.py`, `test_bounded_cell.py`, `phase7a_protocol.json`. 봉인 manifest의 소스는 수정하지 않았다.

## 2. A 비용 누락의 원인과 코드 위치

| 누락 | 원인 | 위치 |
|---|---|---|
| gene → entry 검색과 삽입 | A의 cell 누적 행이 Python dict. 검색, 삽입은 연산이 아니라 언어 기능이라 장부에 항목이 없다 | `experiments/exp012/whole_cell.py:343`, `:354` |
| accumulate의 SRAM 읽기·쓰기 | A에는 SRAM 접근 장부가 없다(`known_sram_data_access_bytes`가 A는 None) | `experiments/exp019/summarize_heldout.py:89` |
| 색인 구조 공간 | `Layout.accumulator`는 entry(gene 32 b + 상태)와 행 descriptor 16 B만 용량으로 센다 | `experiments/exp012/formats.py:79` |
| cell 종료 후 초기화 | dict 항목을 버릴 뿐 | `experiments/exp012/whole_cell.py:393` |
| drain 정렬 | `sorted(row)`가 추상 연산 | `experiments/exp012/whole_cell.py:399` |

15개 항목의 분류(1 완전 계상, 2 일부, 3 용량 누락, 4 접근량 누락, 5 연산 수요 누락, 6 구현 미정)는 `missing-cost-inventory.csv`에 있다. 요약:

- **A에만 누락**: M01(검색·삽입, 6), M03(상태 SRAM 접근, 4), M05(색인 공간, 3), M07(초기화, 4), M09(drain 정렬, 5).
- **B/C는 이미 계상**: lookup 읽기/쓰기, slot 상태 읽기/쓰기, lookup 초기화 바이트(cell마다 36,170 B), C의 `sort_work`, B의 Host 정렬.
- **A, B, C 공통으로 누락**: M13 입력 cache의 tag 검색과 LRU 순서 관리(2, 일부). 용량은 row descriptor로 계상되지만 연산은 아니다. 이번 단계에서 바꾸지 않았고 한계로 둔다.
- **공통으로 이미 계상**: 외부 dense-row fallback, 패킷 map probe(DRAM), PE 곱·누적 서비스 시간(EXP-015 율).

중복 계상 방지: 신규 코드는 참조 커널을 그대로 실행하고 색인 쪽 접근만 새 카운터에 모은다. 36개 개발 조건에서 참조 Phase 5 A 기록과 다음이 일치했다(`baseline-cost-comparison.csv`, `functional-validation.csv`): `d`의 모든 DRAM, H2D, D2H 항목(peak 항목 제외), packet·출력·CSR 해시, 이벤트 장부와 cache 추적 해시(30조건). patch_3_2의 기준 6조건은 Phase 4에서 보존된 기록이라 이벤트 장부와 cache 해시가 없어 `d`, packet, 출력, CSR로만 비교했다. 시간 모델에서는 B/C가 쓰는 Phase 5의 `increment` 공식(연산 1 ns, 8 B/ns, lookup 율로 나눔)에 같은 규칙으로 연결했다. PE 곱·누적 서비스는 커널 시간에 이미 있어 다시 넣지 않았다.

## 3. Phase 7의 36,170 B / 73,011 B 추정 검증

`phase7-peak-estimate-check.csv`가 Phase 7의 수치를 재현한다(F18 73,011 B, F23/8B 74,660 B). 계산식은 `보류군 A의 최대 live peak + 36,170 B(직접 lookup) + 80 B(bitmap)`이며 가정은 다음과 같다.

1. A의 entry에 32 bit gene 필드가 그대로 남는다.
2. accumulator의 live 점유는 변하지 않는다.
3. B의 lookup 구조를 그대로 가져온다.

gene 필드를 없애고 존재 bitmap과 control을 더한 경우의 live peak는 F18 64,675 B, F23 66,324 B다. 그래서 "36 KB급 직접 lookup을 더하면 64 KiB를 넘는다"는 가정 1을 지킬 때만 맞는 문장이다. Phase 7 문서는 수정하지 않았고 이 정정은 여기에만 둔다.

## 4. 실행 방법의 경계 (구현 검증과 비용 투영)

- 신규 색인은 실제 계산을 한다. 곱, 포화 누적, sticky overflow를 수행하고, cell 종료 시 색인의 drain 결과로 출력 행이 만들어진다. 같은 기여 스트림을 받는 참조 dict와 모든 cell에서 비교해(불일치 시 중단) 구조 오류를 잡는다.
- 입력 cache, packet, spill, 출력 장부는 참조 커널이 계산한다. 즉 신규 구조는 누적 영역 안쪽만 대체하며 커널 전체를 재작성한 것은 아니다.
- 시간은 모델이다. 탐사 1회 = 1 ns 같은 프록시는 측정이 아니다.
- 대안 D와 S는 실행하지 않았다(D는 정확한 연산 수 도출, S는 카운터 투영).
