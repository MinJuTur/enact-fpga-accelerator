# EXP-019 연구 한계

각 항목은 결론에 미치는 영향과 근거 파일을 함께 적는다. 후속 검증 방법은 `hardware-validation-roadmap.md`.

## 비교 범위

| 한계 | 영향 | 근거 |
|---|---|---|
| B/C compact index 미구현 | B/C의 36 KB 직접 lookup을 8 KB 해시 색인으로 바꾸면 peak 하한이 30.8–37.1 KB로 A(51.3–54.0 KB)보다 낮다. SRAM 지배는 평가한 B/C 구현 한정이다. B/C의 직접 lookup 비용은 그 구현의 비용이며 모든 key-level 설계의 필연적 비용이 아니다 | `phase7a/bc-index-sensitivity.csv` |
| C 행 버퍼 재분할 미평가 | 색인 SRAM을 줄여 C의 행 버퍼를 키우면 C의 fallback DRAM이 줄 수 있다 | `phase7a/selection-limitations.md` |
| B/C Host 비용 | 시간 우위는 key-last sideband 준비와 B 복원의 Host 비용에서 온다. 이 비용을 줄이는 구현은 평가하지 않았다 | `phase6b/host-benchmark.csv` |
| 가능한 모든 구조의 최적성 | 증명하지 않았다. 결론은 평가한 A/B/C 변형에 대한 권고다 | - |

## 데이터와 검증 설계

| 한계 | 영향 | 근거 |
|---|---|---|
| 동일 조직 | 42패치(정밀도)와 10패치(아키텍처)는 모두 같은 Visium HD human colorectal 데이터다. 독립 환자·조직 일반화 근거가 없다 | `phase6a/selection-policy.md` |
| 유한 A 보류 실행은 사후 검증 | Phase 6-B 결과를 본 뒤 구조를 정했다. 실행 전 프로토콜을 고정했지만 독립 검증이 아니다 | `phase8a/protocol.json` |
| 조건 수는 독립 시료가 아님 | 유한 A 90조건은 10패치의 반복 구성이고 같은 패치·정밀도의 조건은 같은 기여 스트림을 공유한다 | `integrity-audit.json` `probe_stream_identity` |
| 실데이터 spill 미발생 | 90조건 모두 spill 0. spill·flush 정확성과 비용 카운터는 강제 fixture에서만 확인 | `phase8a/forced-fixtures.csv` |
| 실데이터 overflow 미발생 | overflow 0. sticky overflow는 합성 입력과 fixture에서만 실행 | `phase8a/functional-validation.csv` |
| 한도 3,072의 여유 | 관측 최대 2,638 (여유 434, 14.1%). 다른 데이터에서 유지된다는 보증이 없다 | `phase8a/memory-occupancy.csv` |
| 역사적 비트 재현 | 역사적 무작위 seed, 원본 stream 지문, C4 채점 규약을 확보하지 못했다 | `phase2a/summary.md`, `phase2b/c4-reproduction-status.md` |

## 정확성

| 한계 | 영향 |
|---|---|
| 독립 C4 BLOCKED | 마커 그룹, ordinal 매핑, 점수식, 정규화, 동점, 대상 세포 범위가 없다. C4가 필요한 응용의 F18/F23 적격성은 미확정이다. 역사적 보고값(F18 38/42, F23 42/42)은 재현값이 아니다 |
| 수치 오차 평가만 수행 | 유전자 발현 분석 결과나 임상 성능의 동등성은 평가하지 않았다 |
| 반올림 규약 | ties-to-even을 썼다. 원본 half-tie와 payload 계약은 미확인이다 |

## 비용 모델

| 한계 | 영향 |
|---|---|
| cache tag·LRU 관리 비용 | A/B/C 모두 장부에 없다(용량은 계상). hit 비율이 0.016–0.23%라 영향은 작을 것으로 보이나 계산하지 않았다 |
| 시작 시 테이블 초기화 | 4,096 slot과 283 word의 1회 초기화는 장부에 없다 |
| 탐사 시간 | 1 ns/탐사, 1 ns/8 B 대리 비용을 kernel 시간에 직렬로 더한다. 사이클당 탐사 수, PE와의 중첩, 포트 충돌을 반영하지 않는다 |
| 최악 탐사 | 관측 최대 31(보류), 23(개발)은 표본 값이다. 이론 최악은 활성 entry 수 수준이며 stall 정책이 필요하다 |
| 물리 메모리 | 논리 바이트 장부다. BRAM/URAM 배치, 포트, banking, burst, 전체 DRAM 주소 trace가 없다(Phase 5 #13, Phase 6-A #4 PARTIAL) |
| 장치 처리율 | 200 MHz, II=1, 4 lane, PCIe 8 GB/s, DRAM 16 GB/s는 가정이다. C3 decoder와 5 B packer 처리율은 측정하지 않았다 |

## 시간 측정

| 한계 | 영향 |
|---|---|
| Host/CPU 측정 환경 | 단일 Windows PC(16 logical cores, Python 3.11.9, BLAS 1스레드), warm cache, 직렬. envelope는 min–max 합이며 신뢰구간이 아니다 |
| CPU와 모델의 경계 | CPU는 FP64 W@X 단독, 모델은 Host 준비·전송·kernel·복원의 makespan이다. 정밀도도 다르다(FP64 대 고정소수점). CPU 패치별 중앙값의 합은 배치 makespan이 아니다 |
| 선택적 CPU 병렬 계측 | 봉인 규약상 not scheduled로 수행하지 않았다 |
| FPGA 성능·에너지 | 측정하지 않았다. 가속 배수와 에너지 절감률을 주장할 수 없다 |
