# 실험 계획 및 현재 상태

공식 상태 및 결과는 구글 드라이브 공동 실험 기록을 기준으로 한다. 아래는 2026-12-03 기준 코드 관리용 요약이며 신규 측정 결과가 아니다. [공동 실험 기록](https://docs.google.com/spreadsheets/d/1h_ajsqVRgZDUoHta6z5Ul9aXK-RNBIIt4lev2ZhBpJU/edit)의 상태와 검증 범위를 구분한다.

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
| EXP-013 | 메모리 제약 기반 세포 그룹 스케줄링 | 완료; [PR #7](https://github.com/MinJuTur/enact-fpga-accelerator/pull/7) main 병합(f81caf0). B3 Ordered direct Cell-cached 선택. [결과](../results/exp013/README.md) |
| EXP-014 | 하드웨어 친화적 직렬화 및 무손실 압축 | 완료; [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). B3 + C3 + 경로 B + M1, 실제 packed H2D 31.36%, 논리 kernel DRAM 15.96~16.69% 절감. [최종 결과](../results/exp014/final-summary.md) |
| EXP-015 | 비동기 스트리밍 및 전체 성능 모델 | 완료. [PR #9](https://github.com/MinJuTur/enact-fpga-accelerator/pull/9) main 병합 (e8fe1594). 병합 커밋의 clean checkout에서 원본 데이터 없이 재현 확인. [최종 요약](../results/exp015/final/summary.md) · [재현](../results/exp015/final/handoff.md) |
| EXP-016~018 | 팀원 데이터 형식, 슬롯 제어, 다중 패치 정밀도 | 공동 기록상 초기 실험 완료; 코드 통합 및 최종 형식 합의 별도 |
| EXP-019 | 정밀도·PE 인터페이스 통합, A/B/C 비교, 유한 색인 A 검증 | 소프트웨어 기능 모델·조건부 모델 기준 Phase 0~8-B 종료. 실험 브랜치 `experiment/exp019-integration`에서 검토 중이며 main 병합 전, 공동 기록 미반영. HLS/RTL/FPGA 미수행, 독립 C4 BLOCKED. [최종 보고서](../results/exp019/phase8b/final-research-report.md) · [아키텍처 명세](../results/exp019/phase8b/final-architecture-spec.md) · [배포 감사](../results/exp019/phase9a/summary.md) |

EXP-001~005 로컬 재현 검증 결과: [PR #1 코멘트](https://github.com/MinJuTur/enact-fpga-accelerator/pull/1#issuecomment-7240983805).

## 설계 결정 순서

EXP-010~015를 완료했다. EXP-010은 단일 패치 CPU 성능과 정확성 근거를 제공하고, EXP-011은 동일 조직 42개 패치의 특성과 선정 근거를 제공한다. EXP-012는 논리 트래픽을 분해·검증해 B3 Ordered direct Cell-cached를 확립했다. EXP-013은 개발 4개와 held-out 5개 패치에서 비교·검증했고, 완전 비교의 결과와 용량 상계 제외를 구분해 B3를 선택했다. EXP-014는 후보 양자화 표현의 무손실 복원과 동일 총예산의 논리 트래픽을 검증해 C3(4 B X entry, u32 entry offset, 고정폭 edge) + 경로 B + M1을 선택했다. EXP-015는 개발·보류 패치의 Host·CPU 실측과 동기·비동기 FPGA 조건부 모델을 비교하고, B0/B/M0를 처리량 기준으로, C3/B/M1을 메모리 제약 대안으로 선정했다. [EXP-013 결과](../results/exp013/README.md) · [EXP-014 결과](../results/exp014/final-summary.md) · [EXP-015 최종 인수인계](../results/exp015/final/handoff.md)

그룹화·압축·비동기 설계는 관측 이득에 따라 제외하거나 단순화한다. 정밀도 및 PE 제어는 팀원 담당이며 인터페이스는 공동 합의한다. EXP-011에서 전체 42개 패치, H5 barcode 8,731,400개, 입력 CSV 168개, 경계 ID 중복 0을 확인했다. EXP-013은 EXP-011 선정의 60셀 평가 패치 `patch_6_0`과 추가 저공유율 패치 `patch_2_4`를 포함한 평가 목록을 실행 전에 고정했다. F18/I11 및 F23은 팀 최종 합의 전 후보이며, FPGA 성능과 타 조직 일반화는 미검증이다. [EXP-011 선정](../results/exp011/all/selection.json) · [EXP-013 선정](../experiments/exp013/selection.json)

EXP-019는 위 계획의 EXP-006~009·016~018(팀원 담당)과 EXP-010~015(통합 구조)를 하나의 입출력 계약으로 잇는 통합 연구다. 계획 대비 실제 종료 상태는 다음과 같다. 정밀도(F18/F23)·입력 형식·저장폭은 계획대로 조건부 매개변수로 남겼고, 인터페이스는 A(cell-level)를 현재 연구 범위의 기술적 권고로 정했다. 이 권고는 평가한 B/C 구현과 동일 조직 10패치(개발 4, 보류 6)의 기능 모델·조건부 모델에 한정되며, 팀 공식 합의 기록이나 FPGA 구현 결과가 아니다. 독립 C4, 실제 FPGA 합성·성능·전력, B/C compact index, 독립 환자 데이터 검증은 후속 과제다. 기존 계획과 EXP-001~018의 기록은 바꾸지 않았다. [최종 보고서](../results/exp019/phase8b/final-research-report.md) · [후속 하드웨어 검증 계획](../results/exp019/phase8b/hardware-validation-roadmap.md) · [Phase 9-A 인수인계](../results/exp019/phase9a/handoff.md)
