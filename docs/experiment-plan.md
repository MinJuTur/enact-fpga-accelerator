# 실험 계획 및 현재 상태

공식 상태 및 결과는 구글 드라이브 공동 실험 기록을 기준으로 한다. 아래는 2026-11-30 기준 코드 관리용 요약이며 신규 측정 결과가 아니다. [공동 실험 기록](https://docs.google.com/spreadsheets/d/1h_ajsqVRgZDUoHta6z5Ul9aXK-RNBIIt4lev2ZhBpJU/edit)의 상태와 검증 범위를 구분한다.

| ID | 목표 | 상태 |
| --- | --- | --- |
| EXP-001 | 데이터 특성/희소성 | 재작성 및 patch_3_2 Windows 로컬 재현 완료; 공동 기록 초기 분석/실험 완료 |
| EXP-002 | ENACT W@X 재현 | 재작성 및 patch_3_2 Windows 로컬 재현 완료; 공동 기록 초기 분석/실험 완료 |
| EXP-003 | 가중치 1 비율 | 재작성 및 patch_3_2 Windows 로컬 재현 완료; 공동 기록 초기 분석/실험 완료 |
| EXP-004 | 최대 활성 누적 메모리 | 재작성 및 patch_3_2 Windows 로컬 모델 재현 완료, 공동 기록 대조 필요 |
| EXP-005 | 외부 메모리 트래픽 | 재작성 및 patch_3_2 Windows 로컬 모델 재현 완료, 공동 기록 대조 필요 |
| EXP-006~009 | 수치 정밀도, 누적 폭, 순서 의존성, 비트 정확성 | 팀원 공동 기록상 EXP-006~008 초기 실험 완료, EXP-009 완료; 코드 미통합 |
| EXP-010 | ENACT 단계별 병목 및 최적화 CPU 기준 | 완료; [결과](../results/exp010/README.md), [최종 검증](../results/exp010/reproducibility/README.md), PR #2 병합 |
| EXP-011 | 다중 패치 특성 및 재사용 상한 | 완료; [결과](../results/exp011/README.md), [최종 검증](../results/exp011/reproducibility/README.md), PR #3 병합 |
| EXP-012 | 메모리 계층별 트래픽 모델 및 검산 | 완료; [실험 안내](../experiments/exp012/README.md), [결과](../results/exp012/README.md), [최종 검증](../results/exp012/reproducibility/README.md), PR #6 main 병합(667af4f) |
| EXP-013 | 메모리 제약 기반 세포 그룹 스케줄링 | 예정 |
| EXP-014 | 하드웨어 친화적 직렬화 및 무손실 압축 | 예정 |
| EXP-015 | 비동기 스트리밍 및 전체 성능 모델 | 예정 |
| EXP-016~018 | 팀원 데이터 형식, 슬롯 제어, 다중 패치 정밀도 | 공동 기록상 초기 실험 완료; 코드 통합 및 최종 형식 합의 별도 |

EXP-001~005 로컬 재현 검증 결과: [PR #1 코멘트](https://github.com/MinJuTur/enact-fpga-accelerator/pull/1#issuecomment-7240983805).

## 설계 결정 순서

010, 011, 012를 완료했다. EXP-010은 단일 패치 CPU 성능 및 추가 패치 정확성 근거를 제공하고, EXP-011은 동일 조직 42개 패치의 특성 및 선정 근거를 제공한다. 012는 논리 트래픽을 분해·검증하여 개발 4패치의 강한 baseline(B3 Ordered direct cell-cached)을 확립했다. 013은 동일 총 메모리 예산에서 bin 중심, cell 중심+캐시, 타일, 세포 그룹 후보를 비교하되, 012의 강한 baseline 및 [설계 조건](../results/exp012/exp013-design-conditions.md)을 사용한다. 평가 패치는 별도 보류 상태다. 014는 합의된 양자화 기여를 그대로 복원하는 형식을 비교한다. 015는 측정한 CPU 시간과 바이트, 팀원 PE 수치/가정을 통합한다.

그룹화·압축·비동기 설계는 실제 이득이 없으면 제외하거나 단순화한다. 정밀도 및 PE 제어는 팀원 담당이며 인터페이스는 공동 합의한다. EXP-011에서 전체 42개 패치, H5 barcode 8,731,400개, 입력 CSV 168개, 경계 ID 중복 0을 확인했다. 개발/평가 패치는 [selection.json](../results/exp011/all/selection.json)으로 고정했으며 평가 패치는 튜닝에 사용하지 않는다. patch_6_0은 60셀의 소형 평가 후보이며 충분히 큰 저공유율 후보 추가 선정은 EXP-013 전에 검토한다. F=18/I=11 및 F=23은 팀원 결과에 기반한 후보이며 최종 합의 전이다. 실제 FPGA 성능 및 타 조직 일반화는 미검증이다.
