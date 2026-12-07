# EXP-019 Phase 3 인수인계

공통 통합 계층의 구현 준비는 Phase 2-A의 bit-exact 제어 검증과 Phase 2-B의 G0-D0/G1-D1 감사 결과를 사용한다. G0-D0를 후속 통합 공통 입력으로 사용하고, B3의 cell last와 실제 contribution 순서에서 생성한 key last를 별도 유지한다.

F18과 F23은 양쪽 모두 후보로 유지한다. 최종 응용 정확성 판단에는 역사적 C4 규약 또는 연구팀이 검토한 별도 응용 검증이 필요하다. F23의 5/8바이트 저장 후보는 논리 바이트 비교를 제공한다. 주소, 경계 패딩 및 서비스 비용은 후속 단계의 실제 인터페이스에 맞춰 평가한다.

[C4 상태](c4-reproduction-status.md) · [정밀도별 결과](precision-summary.csv) · [F18/F23 비교](f18-f23-comparison.csv)
