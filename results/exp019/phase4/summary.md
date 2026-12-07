# EXP-019 Phase 4 A/B/C 통합 검증

patch_3_2의 완전한 4개 세포 행과 전체 패치에서 각각 18/18을 검증했다. B/C는 각 범위 12조건을 실행했고, A 각 6조건은 Phase 3의 소스 및 원시 출력 근거를 유지했다. A/F18/B0/M1 분할 대조도 보존했다. 동일 정밀도에서는 모든 후보의 canonical CSR indptr, indices, A와 overflow 지문이 독립 정수 기준과 일치했다. 전체 출력과 residue 결과는 functional-validation.csv에 있다.

## 정책과 비용

B/C는 동일한 Host key-last sideband를 사용한다. F18은 550,199 B, F23은 550,375 B가 H2D와 장치 DRAM 순차 sideband 읽기에 추가된다. 두 폭은 64 B header와 유효 기여당 1 bit를 포함한다. Main에서 이 sideband의 해시가 같은 정밀도의 B/C, B0/C3, 5/8B 전 후보에서 일치했다.

B와 C는 F18에서 3,540,542개의 키를 최종 cell edge 이전에 해제했다. 이는 전체의 92.284%이며 해당 키들의 평균 차이는 8.593 edge다. B/C resident peak는 197슬롯, 3,152 B였다. 별도의 36,170 B 직접 lookup 테이블을 예약했고 전체 패치에서 428,252,800 B의 lookup 초기화를 SRAM 쓰기로 기록했다. 이 바이트는 외부 DRAM 장부와 별도다.

B/F18의 key stream은 46,038,928 B이고 A/C의 CSR은 30,787,368 B다. B의 Host post는 이번 순차 소프트웨어 실행에서 약 2.324~3.180초였다. 입출력 buffer와 Host 임시 배열의 추정 바이트는 별도다.

C는 819개 엔트리 고정 버퍼에서 피크 8,190 B, 누적 슬롯과의 동시 피크 11,258 B를 기록했다. 751개 셀이 행 spill을 사용했다. F18의 행 spill·초기화 쓰기 57,320,972 B, drain 읽기 54,327,340 B를 계상했다. 이 패치에서는 B/C의 키 부분합 spill은 0이고, 강제 1슬롯 fixture에서 폭별 spill/reload와 sticky overflow를 확인했다.

모든 메모리 예약은 65,536 B 경계 안이다. 전체 패치 최대 보수 피크는 A 31,561 B, B 56,394 B, C 64,016 B다. F23 5/8 B는 같은 내부 u64 상태 및 슬롯 할당을 사용하며 외부 바이트가 다르다. 공통 map probe를 포함한 확장 장부를 별도 제공한다.

## 실행 범위

이전 회귀 142개와 신규 8개를 포함해 150/150이 통과했다. A/F18/B0, B/F18/B0, C/F23/C3 5 B를 별도 프로세스로 대표 재실행해 3/3이 일치했다. C 대표에는 실제 행 spill이 포함됐다. 강제 spill fixture 6건도 양쪽에서 일치했다. 실제 Host 시간과 고정 Host 시간의 결정적 이벤트 검사는 구분했다. 본 실행 wall time은 611.33초, 대표 재실행은 501.67초이며, 로컬 소프트웨어 검증에 든 시간이다.

공유 1-slot 이벤트 연결은 nominal 처리율과 진단용 제어 프록시를 사용했다. 실제 RTL 일정, FPGA 처리율·자원·전력, 최종 분할은 후속 범위다. C4는 BLOCKED며 모든 정밀도·저장폭을 후보로 유지했다.

[정확성](functional-validation.csv) · [A/B/C 출력](abc-output-comparison.csv) · [메모리](memory-occupancy.csv) · [트래픽](traffic-ledger.csv) · [재실행](reproducibility.json) · [Phase 5 인수인계](handoff.md)
