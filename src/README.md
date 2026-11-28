# Shared modules

- `enact_data.py`: 패치 CSV 및 CSR NPZ를 읽고 ID 정렬, geometry 교차 관계, 면적 가중치, ENACT lookup 일치 여부를 검증한다. 반환값은 원본 X, 기준 유전자 X, W, bin degree, 연결 인덱스, 가중치, 기준 결과 순서다. 현재 patch_3_2 검증 범위이며 다른 패치는 별도 검증한다.
- `extract_counts.py`: 로컬 표준 10x H5에서 한 패치만 CSR NPZ로 추출한다. 합성 H5 테스트 통과; 실제 전체 H5 실행은 아직 미검증이다.

- `memory_model.py`: 공간 행/타일/세포별 순서, 활성 희소 누적 payload 및 외부 메모리 LRU 트래픽 모델. EXP-004~005에서 공유한다. 실제 FPGA 메모리 시스템 모델은 아니다.

[실행 방법 및 검증 범위](../experiments/reproduction.md)
