# 실험 코드 및 재현 규칙

2026-11-30 기준 EXP-001~005는 patch_3_2 초기 분석/실험 및 Windows 로컬 재현 완료, EXP-010/011은 최종 재현성 검증 후 main 병합 완료, EXP-012는 명세 작성 완료·구현/실험 전이다. [EXP-001~005 재현 안내](reproduction.md), [EXP-010](exp010/README.md), [EXP-011](exp011/README.md), [EXP-012 작업 명세](https://github.com/MinJuTur/enact-fpga-accelerator/blob/exp/012-memory-traffic/experiments/exp012/README.md)를 참고한다. EXP-006~009 및 EXP-016~018은 팀원 공동 기록을 참조하며 코드는 합의 후 통합한다.

실험 구현 시 README에 목적, 가설, 입력 데이터/패치·유전자 집합·버전, 실행 명령, 의존성, 비교군·통제 조건, random seed(해당 시), 결과 파일과 검증 방법을 기록한다. 실제 실행 환경(CPU/RAM/OS/Python/라이브러리 버전, 스레드 수)과 Git commit SHA를 함께 남긴다.

동일 입력에서 float64 기준과 비교하고, 고정소수점 스케줄 검증은 합의된 정수 기준 및 누락·중복 검사를 사용한다. 실행하지 않은 실험은 완료 처리하지 않는다. 기존 수치를 재현하지 못하면 차이와 원인을 기록한다.

결과 파일은 results/expNNN/에 검토 후 저장하며 원본 데이터/대형 중간 결과는 로컬에만 보관한다.
