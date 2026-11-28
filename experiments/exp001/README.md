# EXP-001: 데이터 특성 및 희소성

실제 geometry 연결 수, 공유 bin 비율, 원본/기준 유전자 집계 행렬의 nnz 및 희소성을 계산한다.

당시 코드는 미확보 상태이며 재작성한 실행 코드를 실제 patch_3_2 첨부 데이터로 검증했다. Windows 로컬에서도 기존 주요 수치를 재현했다. 공동 실험 기록과의 직접 대조는 남아 있다.

저장소 루트에서 `python -m experiments.exp001.run --data-root <ENACT_sample 경로>` 실행. 입력·의존성·PowerShell 명령·실제 검증 결과는 [재현 안내](../reproduction.md) 참고.
