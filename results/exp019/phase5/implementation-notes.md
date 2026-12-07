# Phase 5 구현과 비용의 범위

## B/C lookup

Phase 4의 u16 직접 lookup 예약은 18,085 × 2 = 36,170 B다. 이번 variant는 테이블 폭을 유지하고, 32개 gene 블록당 더티 비트 1개로 기존 reset을 바꾼다. 566개 블록의 실제 bitmap은 71 B이며 80 B를 예약한다. 초기 테이블 지우기, lookup 변경의 bitmap 읽기와 쓰기, cell 완료 때 bitmap 순회, dirty 블록의 실제 초기화와 bitmap 갱신을 모두 계상한다. 마지막 불완전 블록은 실제 길이만 쓴다. DONE sentinel이 같은 cell의 중복·잘못된 last 감지를 유지한다.

각 gene에 u8 generation을 별도로 추가하면 18,085 B가 필요하다. 이 증분은 M0/M1의 직접 lookup과 기존 cache 예약을 유지한 두 B/C 분할의 가용 공간을 초과한다. 더 작은 tag에도 wraparound 초기화 및 stale-entry 검증이 필요하다. Sparse active-key lookup은 희박한 resident key에는 적합할 수 있다. 다만 이미 완료한 key와 spill 상태를 구분하는 장치 상태, 충돌·삭제·최악 탐색 비용이 있어 별도 후보로 남긴다. Python mapping을 무료 장치 자원으로 계산하지 않는다.

## B의 key stream

이번 B variant는 Phase 4의 8B 좌표와 동일한 wire를 사용한다. Host는 cell/gene을 하나의 u64 좌표로 묶어 순서를 정하고, 중복·패딩·범위를 검증한 뒤 원래 cell 수대로 CSR 포인터를 생성한다. 순차 측정에서 두 정렬 경로의 속도와 임시 배열 용량을 각각 비교한다.

향후 압축 후보는 u16 gene과 4·5·8B 상태를 key 완료 때 바로 쓰고, `0xffff`를 행 종료로 사용한다. 원래 cell 수대로 빈 행도 종료 마커를 내보내야 한다. 이 안의 64B 헤더, cell당 2B, key당 `2 + state_width` 비용을 투영한다. 실제 직렬화, 종료 제어, padding 정책, 장치 서비스 및 Host 파싱은 별도 검증이 필요하다.

## C의 두 행 용량

기준 819 엔트리와 variant 896 엔트리를 모두 동일한 총예산에서 사용한다. 77개 엔트리는 770 B이며 lookup bitmap과 함께 남은 누적 슬롯 수를 줄인다. 내부 entry는 두 F에서 gene u16과 상태 u64를 사용한다. 외부 폭은 행 spill 또는 drain에서 사용되므로 값 폭 변경이 DRAM과 D2H를 바꾼다. 행 fallback은 외부 dense 상태 초기화, 기존 값 복사, 후속 상태 쓰기, 출력 단계의 전체 스캔이 필요하다.

## 비교와 모델

비용의 기본 단위는 각 패치에서 실제 생성한 패킷, 정수 출력, 논리 접근 바이트다. 확장 kernel DRAM은 Phase 4 범위에 공통 map read를 포함하고, 장치 전체 외부 바이트는 별도로 ingress 및 readback을 합산한다. PCIe 바이트는 별도 열이다. 물리 64B 접근 추정은 X의 실제 패킷 경계, 연속 전송, 그리고 isolated key record의 주소 경계를 적용한다. Dense 상태의 접근 주소가 저장되지 않은 경로는 전체 물리 접근량을 확정할 수 없다.

장치 명목 서비스율은 EXP-015의 조건부 수치다. Lookup/row 적용율은 실측으로 교정되지 않았으므로 변동 시나리오를 유지한다. 공급되지 않은 메모리 포트, RAW, FPGA packer 및 HLS 데이터는 정량 판정의 한계다.
