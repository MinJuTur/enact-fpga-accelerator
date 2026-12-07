# EXP-019 Phase 3 공통 통합 계약

| 경계 | 형식·위치·수명 | 책임 |
|---|---|---|
| 원본 → Host | H5 u16 호환 count, CSV geometry, 18,085 feature ordinal. 패치별 입력 | EXP-015 로더 및 G0-D0 Assignment C |
| Host → Route B | 64 B header. linked bin map u32. B0 pointer u64, X gene u32/count u16. C3 offset u32, X gene u16/count u16. 공통 edge 12 B는 bin u32/cell u32/q u24/flags u8 | B3 순열 및 벡터 q. Exact/rounded bypass와 cell last는 기존 flags |
| Route B → 캐시 | 장치 DRAM의 원본 packet. Miss에서 map 탐색, pointer 두 개와 실제 row 범위 읽기. 캐시 및 staging의 복호화 X entry는 6 B | 기존 whole-row LRU, 직전 행 staging, oversized 행의 wire-backed streaming. Map probe는 기존 기본 장부와 별도로 기록 |
| 캐시 → PE | 모델은 gene ordinal와 u16 count, q 및 bypass를 scalar로 전달. 유효 기여의 64비트 내부 포트 수요는 조건부 계약. 외부 12 B edge와 별도 | q=0 비우회는 발행을 생략하고 cell last 소비는 유지 |
| PE → 누적 | 일반 곱 34/39비트, unity shift, 누적 29/34비트와 sticky flag. Gene u32를 함께 저장 | EXP-019 독립 product/accumulate를 B3 누적에 연결 |
| 누적 → spill | 기존 B3 행 저장 경로 및 폭별 값 직렬화. 현재 셀 행이 partition보다 큰 경우 그 셀의 상태를 외부 dense gene-indexed row로 옮긴다 | Dense row는 gene×width로 범위를 구한다. 초기화·spill 쓰기, 항목 RMW, 종료 스캔을 계상하며 단일 fragment scratch를 재사용 |
| 종료·출력 | Cell last 수신과 최종 유효 갱신 확정을 구분. 행 drain, 인계 후 행 해제. 빈 행을 포함하는 ordered CSR | A는 cell last를 사용한다. Key last와 조기 해제 비용을 요구하지 않는다 |
| CSR → Host | 64 B header, u64 indptr, u32 indices, F18 u32 상태. F23 header에 폭·정밀도, 5 B packed/8 B aligned little-endian 상태 | 8 B F23은 값 배열 시작을 8 B에 맞추며 홀수 nnz에서 4 B padding. Reserved bits를 검사하고 overflow를 별도 복원 |
| 시스템 이벤트 | Host prep → H2D → kernel → D2H → Host post 및 staging. 공유 단일 자원·단일 슬롯과 downstream 우선 | 실제 논리 바이트 및 작업량을 EXP-015 엔진에 제공. F23 속도는 미확정이며 빌린 처리율은 이벤트 구조 확인용 |

64 KiB 안의 기존 staging 1,024 B, FIFO 256 B, I/O 128 B, PE 64 B 및 기본 control 128 B를 유지한다. M1 decoder는 96 B를 추가한다. 이번 모델에는 cell ordinal/종료·commit·drain 및 외부 spill 모드 주소 상태를 위한 16 B를 control에 별도로 예약한다. Cache 분할을 유지하고 accumulator에서 16 B를 차감한다. 캐시 tag/행 descriptor, 누적 gene·상태, scratch에서의 순차 출력과 기존 단일 ingress +84 B의 경계를 검산한다. 이 계약의 정렬은 행 저장소에 대한 순차 정렬 읽기 모델이며 물리 정렬기나 병렬 포트가 필요한 경우 별도 계상이 필요하다.

시뮬레이터의 전체 bin 길이 배열은 이벤트 참조용이다. 장치 용량에 이 배열을 상주시키는 계약은 없다. Miss에서 길이는 두 pointer의 차로 확정하고 hit에서는 행 descriptor를 사용한다. Map probing은 기본 EXP-015 비교 장부와 분리하고 이를 포함한 합계를 함께 제공한다. 정렬 중에는 기존 64 B PE scratch를 순차 재사용하는 모델을 가정하며 별도 정렬 행의 복제는 없다.

후속 A/B/C 정책에는 edge consume, contribution commit, cell complete, drain/emit 및 release 경계를 연결한다. Key last, 주소 수명, 별도 행 버퍼와 정렬 비용은 해당 정책의 책임이다. 수치·패킷·캐시와 최종 canonical CSR 계약은 공통 경계다.
