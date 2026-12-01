# EXP-012 Phase 7 — 최종 재현성 검증

브랜치 exp/012-memory-traffic, 기준 HEAD 38ef093901eaecfe61838f0aeb1ff6b68f5a9c94. 구현과 검증 도구는 미커밋 상태다.

## 정정 및 provenance

- Phase 6 Summary의 관찰된 입력 절감량 하한을 1,701,326 B에서 **920,262 B**로 정정했다. 상한 3,567,902 B와 기존 CSV·그래프 수치는 유지했다. 정정 전 보고서는 phase6-Summary-before.md와 이전 ZIP에 바이트 단위로 보존했다.
- FP32 최초 실패 로그의 원본 SHA-256 앞 12자리는 38e3df047031, Phase 4 ZIP에 담긴 검토 로그는 b18ea77d1d07이다. 로컬 원본에서 CRLF를 LF로 바꾸고 traceback의 절대 경로 11개를 파일명으로 대체하니 ZIP의 파일과 완전히 일치했다. 보존 원본과 ZIP을 수정하지 않았다.
- EXP-011 patch_metrics.csv 작업 트리 SHA-256은 e0886f04ca14…, Git LF blob은 4ac88ed9fb3f…이다. LF blob을 CRLF로 변환하면 작업 트리 바이트와 일치했다. Assignment C 입력은 기존 H5 및 패치별 CSV 해시와 EXP-011 지표에 대조했다.
- 실행 전 해시를 기록한 이전 산출물 중 승인된 Phase 6 Summary 정정 1건을 제외한 **402개 파일**이 같았다. [정정 및 원본·검토본 해시](phase6-corrections.json) · [보존 해시](prior-artifact-hashes.json) · [EXP-011 기준](exp011-basis.json)

## 실제 데이터 재실행

**37개 조건을 실제로 실행했다.** 최신 B0 28개, Full support 6개, Full F18 value 3개다. B0의 Full 64/256/512 KiB 및 Reference 4/8/16/32 KiB에서 row·tile32·cell·cell-cache를 실행했다. Legacy 8 B entry, cache 조건에서 25%, finish=False를 사용했다. input_read, partial_read, partial_write, final_write, total은 Phase 1과 Phase 3A 각각 **140/140 일치**했다. [B0 실행 결과](b0-regression.json) · [두 기준 대조](b0-comparison.json)

| 조건 | 패치 | Kernel DRAM B | 결정적 결과 |
| --- | --- | ---: | --- |
| B3 Temp row support | patch_3_2 | 231,587,444 | 일치 |
| C FIFO row support | patch_3_2 | 201,566,240 | 일치 |
| B3 Ordered direct cell-cached support | patch_3_2 | 62,333,446 | 일치 |
| B3 Ordered direct cell-cached support | patch_3_5 | 17,444,148 | 일치 |
| B3 Ordered direct cell-cached support | patch_5_5 | 70,590,534 | 일치 |
| B3 Ordered direct cell-cached support | patch_1_2 | 47,951,670 | 일치 |
| B3 Temp row Full F18 value | patch_3_2 | 231,522,700 | 일치 |
| C FIFO row Full F18 value | patch_3_2 | 201,503,500 | 일치 |
| B3 Ordered direct cell-cached Full F18 value | patch_3_2 | 62,311,756 | 일치 |

아홉 신규 기록의 전체 이벤트 ledger, PCIe/DMA 경계, 설정, capacity peak, 입력·스케줄 지문과 검증 결과·CSR 해시를 기존 기록과 대조했다. Full value 세 조건에서 기존 Phase 5의 네 CSR 배열 해시와 **3,836,572 nnz**가 일치했다. 독립 정수값·overflow flag 불일치와 overflow 발생은 모두 0이었다. Host 시간과 sampled RSS는 별도 기록했다. [대표 조건 비교](representative-comparison.json) · [기존 대비 host profile](representative-profile-comparison.csv)

초기 실행 프로세스는 지원집합의 빈 output_audit 객체와 필드 부재를 서로 다르게 처리해 Ordered direct 3개 비교가 종료 코드 1이었다. 이 실패를 그대로 보존했다. 검증 도구에서 빈 감사의 두 표현만 정규화하고 다시 비교해 9개가 통과했다. Model B/C를 다시 실행하거나 모델 계산을 바꾸지 않았다. 비어 있지 않은 감사 값과 해시 차이를 잡는 회귀 테스트도 추가했다. 최초 기존 테스트 **38/38**, 변경 후 **39/39**가 모두 종료 코드 0이었다. [최초 테스트](tests.txt) · [최종 테스트](tests-final.txt) · [처음 실행의 종료 코드](worker-exits.json) · [최종 검산](verification.json)

## Phase 6 재생성

이전 Phase 4·5 결과와 EXP-011 통계에서 분석을 새 경로에 생성했다. 정상 완료 125개, 고유 설정 120개, 중복 4그룹, 개발 support 52개, Full value 3개를 확인했다. 모델별 baseline과 동률, 입력 절감 범위, format/ablation, CSV, SVG 5개, 동일 sharp 환경의 PNG 5개를 포함한 **20개 생성 파일 모두 바이트 단위로 일치**했다. [파일별 해시](phase6-regeneration-comparison.json)

## 재현과 다음 검토

기존 Python 3.11.9 환경을 사용했다. 재현 명령은 README.md와 worker-commands.json, 실행 당시 소스는 환경 metadata와 executed source snapshot에서 확인할 수 있다. Phase 7 신규 파일은 phase7.py와 test_phase7.py다. 기존 모델과 정책 소스는 그대로 유지했다. 저장소 반영 경로는 검토 후보이며 이번 단계에서 Git 반영, 평가 패치, EXP-013 또는 FPGA 실측을 진행하지 않았다. [실행 안내](README.md) · [저장소 후보](repository-candidates.md)
