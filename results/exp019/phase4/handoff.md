# EXP-019 Phase 5 인수인계

G0-D0, B3 edge 순서, Route B 및 whole-row LRU, F별 동일 정수 CSR, 64 KiB, 공유 1-slot을 공통 조건으로 유지한다. 동일 데이터·포맷·정밀도별 실제 B/C sideband, 공통 map, 출력과 재구성 비용을 함께 비교한다. 결과 장부는 기본 범위와 map을 포함한 범위를 각각 제공한다.

B의 dense lookup 초기화와 Host canonicalization, C의 행 버퍼와 두 상태의 동시 live peak, 외부 fallback의 초기화·쓰기·전체 스캔이 서로 다른 비용이다. B/C에 남아 있는 기존 B3 초기 index 예약·초기화는 보수적 공통 경로 비용으로 유지돼 있다. 후속 단계에서 이 초기화의 실제 필요성을 모델링할 경우 버전·증분으로 명시한다. C의 partition 및 fallback은 대표 기능 검증을 위한 고정 계약이다. 후속 분할 민감도는 여기서 관측한 결과에 맞춰 선택하지 않는다.

행 정렬 scratch, 직접 lookup 및 FIFO의 물리 RAM 포트·RAW, sideband backpressure, 외부 transaction과 II/clock은 후속 검증이 필요하다. 이벤트 모델의 B/C 및 F23 가정은 연결 진단용이다. C4는 BLOCKED이며 F18/F23과 F23 5/8 B는 후보로 유지한다.
