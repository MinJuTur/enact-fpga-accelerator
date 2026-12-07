# EXP-019 Phase 6-A 완료

Phase 5의 120조건과 대표 재실행 4건을 기존 근거와 대조했다. 기존 회귀 154/154, 신규 포함 158/158이 통과했다. Windows Python 3.11.9와 BLAS 1스레드 설정을 유지했다. Git main의 HEAD는 4fe6f4016cef8a950e23b0f6fb8a36f6e2a97132이며 staged 변경은 없었다. PE 참고 명세 SHA-256이 일치했고 .git/info/exclude 상태를 확인했다.

## 개발군 확장 및 비용

patch_3_5에서 B/C 최적화의 나머지 정밀도·입력 wire·분할 16조건이 bit-exact로 통과했다. A 기준을 유지한다. B는 32-gene 더티 lookup과 packed-coordinate Host 복원을 결합해 기존 key wire를 사용한다. C는 더티 lookup과 819-entry 행 버퍼를 사용한다. 896-entry는 Phase 5 F18/B0의 별도 개발 근거로 유지한다. 896-entry의 DRAM 절감과 함께 슬롯 spill 및 65,080 B worst-case 피크가 나타났고, 명목 시간 차이는 약 2ms였다. 미구현 B 압축 wire는 전송량에서 제외한다.

합성 fixture 9조건에서 A/B/C와 4/5/8B의 강제 spill를 검산했고, 기존 두 개발 패치의 세 조건에서 주소 기반 검산을 추가했다. 이전 Phase 5의 부분 검산을 보완했다. 물리 포트, banking, 전 DRAM 주소 및 실제 burst·처리율은 미확보다. 이 범위에서 논리 비용과 조건부 모델의 비교는 가능하다.

## 봉인한 평가

신규 보류 패치 및 실행 순서는 patch_1_5, patch_2_2, patch_6_3, patch_2_1, patch_6_1, patch_5_1이다. 보존된 workload 정보로만 여섯 층을 채웠으며 원본 H5와 패치별 CSV의 SHA-256을 읽기 전용으로 대조했다. 신규 보류 통합 kernel 실행은 0회다.

72개 주 조건, 36개 F23/5B 민감도, 54개 B0/M1 대조를 합쳐 162개 계획 행으로 봉인했다. 주 비교는 F18/4B와 F23/8B를 사용한다. A/B/C M0 및 M1의 SRAM 예약은 각각 65,536 B다. Host의 prepared/raw 반복, CPU FP64 경계, 모델 8시나리오와 별도 rate probe, 정확성, 동률, 실패 및 재실행 규약도 봉인했다. C1–C3 기술적 평가를 수행할 수 있으며 독립 C4는 BLOCKED다.

- 평가 프로토콜 SHA-256은 5e7bef306a06b230caf33d5eaaa397f4b86913888a746169541c2ca78daff79c다.
- 소스 manifest SHA-256은 68fea02cb7eeeea1610fb551fc9122018871475fa93b0b173620a1ec917161c0이다.
- 20개 기준 중 19 PASS, 1 PARTIAL이다. 4번 주소 기반 물리 검산의 남은 범위를 명시했다.

[비용 검산](cost-audit-limitations.md) · [후보 확장](variant-validation.csv) · [평가 매트릭스](evaluation-matrix.csv) · [통과 기준](acceptance.csv) · [인수인계](handoff.md)
