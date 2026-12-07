# 비용 검산 범위

Phase 5 기준 13번의 PARTIAL은 주소가 필요한 DRAM transaction과 실제 SRAM 포트 배치의 정보 부족에서 발생했다. 입력·출력 packet 바이트는 생성된 wire의 길이와 지문으로 검증했다. 기능 모델의 DRAM 및 SRAM 장부는 논리 작업량이다. 장치의 transaction 수와 서비스율은 별도 조건부 추정이다.

Phase 6-A에는 동일 기능 경로에 관측 계층을 추가했다. 외부 배열의 주소는 각 영역에서 gene ordinal × state width다. 초기화와 drain은 모델의 전체 구간 요청이며, 복사·spill·reload·clear는 모델이 접근한 개별 항목의 순서로 기록했다. B는 실제 append 이전 레코드 offset과 header·D2H 읽기를 기록했다. 전체 trace 대신 offset과 길이의 순서 SHA-256, 첫 12개 요청, 바이트와 경계 교차 카운터를 남겼다.

64B 정렬 영역을 가정했다. Isolated는 요청마다 포함된 granule 수를 더한다. Adjacent는 기록 범위에서 동일 접근 종류의 연속 인접 요청이 공유한 한 granule을 한 번만 계산한다. 두 수치는 서로 다른 발행 가정이다. 일반적인 물리 장치의 엄밀한 상하한이나 burst 재생이 아니다. 별도 metadata의 16B 논리 비용은 기존 장부에 남고 물리 주소 추정 범위에서 빠진다.

| 실제 개발 사례 | 논리 B | Isolated 64B | 인접 병합 추정 B | 교차 수 |
|---|---:|---:|---:|---:|
| patch_3_5 B/F23/C3/5B key record write | 13,680,628 | 79,979,008 | 13,680,640 | 197,316 |
| patch_5_5 C/F23/C3/5B row copy 및 write | 11,042,765 | 149,960,192 | 148,964,416 | 134,575 |
| patch_5_5 C/F23/C3/8B row copy 및 write | 17,668,424 | 141,347,392 | 140,464,448 | 0 |

patch_5_5의 두 표현은 key spill/reload 각각 3,677건, 행 fallback 2,008건이었다. 5B 행 전체 drain은 논리 181,573,400 B, 8B는 290,517,440 B다. 5B는 전체 스캔 바이트를 크게 줄이지만 sparse point write에 병합이 거의 없으면 경계 교차로 8B보다 더 많은 granule을 요구할 수 있다.

B/C lookup reset, bitmap, 상태 읽기와 쓰기, FIFO/free 연산은 방향별 논리 카운터다. Slot 설치 및 victim 상태 조회를 작업 수로 분리했다. 고정 SRAM 예약에 관련 필드가 포함된다. FPGA SRAM port 간 배치, read-during-write, bank 충돌, BRAM packing 및 A의 전체 내부 SRAM trace는 미확인이다. 실측 장치 bandwidth 및 final ranking에는 이 수치를 직접 적용할 수 없다. Phase 6-B는 동결된 논리 장부와 조건부 성능 비교를 진행할 수 있다. 물리 성능의 유일한 승자 판정은 보류한다.

[비용 검산](cost-audit.csv) · [주소 계측 범위](physical-access-coverage.csv)
