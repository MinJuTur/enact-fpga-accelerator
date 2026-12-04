# Results

검토된 소형 집계 CSV, 그래프, 실험 설정 및 재현 메타데이터만 커밋한다. 원본 환자 데이터, 개별 발현 행렬, 대형 중간 결과는 업로드하지 않는다. 측정값/모델값/예측값을 구분하고 입력 범위·단위·커밋 SHA를 기록한다. 

## 완료된 주요 실험 결과 (2026-12-04)

- [EXP-010: CPU 기준 및 병목](exp010/README.md)
- [EXP-011: 다중 패치 workload](exp011/README.md)
- [EXP-012: 논리 메모리 트래픽](exp012/README.md)
- [EXP-013: 스케줄 선택](exp013/README.md)
- [EXP-014: 입력 직렬화 및 압축](exp014/final-summary.md)
- [EXP-015: 시스템 성능 및 비동기 모델](exp015/final/summary.md), [설계 결정](exp015/final/design-decision.md), [주장과 근거](exp015/final/claims-and-evidence.md), [재현 절차](exp015/final/handoff.md). CPU/Host 실측 및 FPGA 조건부 모델을 구분한다. 원본 없는 clean checkout 검증과 PR #9 main 병합 완료. 실제 FPGA 성능은 미측정이다.
