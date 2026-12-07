# EXP-019 Phase 1-B 인수인계

Phase 1-A의 세 패치는 동일 파일과 인덱스에 대해 네 입력 규칙을 감사했다. [실행 방법](../../../experiments/exp019/README.md)과 [감사 결과](phase1a-summary.md)를 출발점으로 사용한다.

1. 역사적 모델의 첫 입력은 patch_3_2 G1-D1, F16/F18, q=0 포함 스트림으로 준비한다. 순차 PE를 시작하기 전에 geometry·count·정수 계수 지문을 대조한다. Phase 1-A의 스트림 지문은 유효 계수를 직렬화한 감사용 값이다. PE payload에는 별도로 정의한 wire 계약을 적용한다.
2. 손계산에서 q=0, 정확 및 반올림 unity, cap 도달과 초과, sticky overflow, last 및 주소 재사용, spill/reload를 검증한다. 독립 oracle과 후보의 양자화·제어를 분리한다.
3. 역사적 half-tie 규칙, bypass q payload, RNG·seed·정렬 tie-break·역순 범위, 0 출력 포함 여부, FIFO 재할당 세부 및 원본 fixture가 미확인이다. 검증 가정을 명시하고, 확인된 근거 범위 안에서만 역사적 재현을 판정한다.
4. 이후 통합 비교의 공통 기하 입력은 G0-D0를 권고한다. 0면적 접촉·빈 CSR 행을 보존한다. key last와 edge last, 정수 발행 스트림과 canonical 출력의 0 제거를 구분한다.
5. F23 최종 저장 형식, C1~C4 채택 정책, 마커 규칙 및 42패치와 60개 제어 조건 재현은 후속 범위에 남아 있다.
