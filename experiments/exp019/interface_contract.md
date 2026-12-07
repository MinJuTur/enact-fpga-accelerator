# EXP-019 Phase 4 인터페이스 계약

A는 Phase 3 보존 실행을 사용한다. B/C는 같은 G0-D0, B3 순열, B0/C3, Route B packet-backed LRU 및 독립 PE 산술을 사용한다. 셀 완료와 key 완료는 별도다. 비우회 q=0은 발행하지 않는다.

## Last와 입력 수명

Host는 실제 발행 순서에서 cell-local gene 마지막 위치를 계산하고, 유효 기여당 1 bit를 little-bit-order로 별도 sideband에 둔다. Header는 64 B이며 magic, 기여 수 및 완료 키 수, zero padding을 담는다. 전체 배치는 H2D로 함께 전달해 장치 DRAM에 상주시킨다. 순차 읽기 시 byte 하나를 staging에 유지하는 논리 모델이다. 독립 검사에서 decoded X의 기여 좌표와 안정 정렬 기준 마지막 위치를 검사한다. 장치 컨트롤러는 기여를 실제 소비할 때만 bit를 읽는다. EXP-012 KeyPlan은 기여당 u64 위치·last word 및 canonical 위치 준비를 제공하는 별도 비용 후보로 유지한다.

## 슬롯, 행, 출력

- B/C는 현재 cell의 gene ordinal로 u16 직접 lookup을 수행한다. 세 sentinel은 미할당·spill·완료다. Cell 종료 후 lookup 전체를 초기화하며 쓰기 바이트를 계상한다. 슬롯당 논리 16 B는 누적 상태 u64, gene u16, FIFO prev/next 각 u16, free-list u16 주소를 포함한다. FIFO는 allocation age이며 재접근은 순서를 유지한다. Reload는 FIFO 뒤에 추가한다. 소프트웨어의 OrderedDict/list는 이 유료 상태의 구현 프록시다.
- 할당 공간이 없으면 FIFO victim을 외부 dense row의 gene×state width 위치에 저장한다. 초기화, spill, reload, 복원 후 항목 초기화 비용을 기록한다. 출력 인계 이후에만 슬롯을 0 상태로 돌리고 free list에 넣는다.
- B는 bounded FIFO를 통해 append-only DRAM에 cell u32/gene u32/값 4·5·8 B 레코드를 기록한다. Header 64 B와 동일 폭 D2H를 적용한다. Host는 정렬, 중복 검사, 빈 행 포함 포인터 생성과 CSR 복원을 수행한다.
- C는 별도 8,190 B 행 영역에 819개의 gene u16+상태 u64를 수용한다. 누적 슬롯이 해제되기 전 인계 순간의 동시 피크를 계상한다. 행이 가득 차면 외부 dense row로 전환해 초기화·복사·쓰기·전체 스캔을 계상한다. DRAM fallback은 행 종료 대기를 이용한 교착을 피한다. 온칩 행은 순차 정렬·drain을 모델링하며 기존 scratch와 추가 제어 예약을 사용한다. 정렬 작업 수는 n×ceil(log2 n) 진단치다.

## SRAM과 시스템 경계

기존 A cache 분할을 유지한다. B/C는 기존 reserve에 lookup 전체, 추가 64 B 제어와 slot 폭 미만의 잔여 바이트를 더하고, C는 고정 row 예약을 추가한다. 남는 SRAM을 16 B 슬롯으로 분할한다. 실제 peak와 전체 예약을 별도 기록한다. 64 B는 sideband cursor/byte, FIFO와 free 상태 포인터, 외부 영역 base 및 정렬 제어를 위한 논리 예약이다. 기존 단일 ingress 84 B 상한을 동일 적용한다. 외부 디렉터리는 현재 cell의 dense 주소이며 유효/완료 상태는 lookup의 sentinel로 판정한다.

기존 map 별도 논리 장부와 map 포함 확장 장부를 함께 제공한다. B/C의 sideband, spill, 중간 출력/행 이동은 각각 비용을 분리한다. 논리 슬롯·lookup·행의 SRAM 활동과 DRAM payload를 혼동하지 않는다. EXP-015의 공유 한 슬롯 정책으로 이벤트를 검증한다. F23 및 B/C의 장치율은 미확정이며 nominal 및 신규 1 ns/연산·8 B/ns 프록시는 단순 연결 진단에만 사용한다.
