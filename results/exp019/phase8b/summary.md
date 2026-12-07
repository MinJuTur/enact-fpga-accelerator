# EXP-019 Phase 8-B 요약: 최종 결과 확정, 재현성 감사, 문서화

이 단계는 신규 실험 없이 Phase 0~8-A의 근거를 감사하고 최종 문서를 만들었다. EXP-019의 소프트웨어 기능 검증과 논리 아키텍처 비교는 이 문서 묶음으로 종료할 수 있다. HLS/RTL/FPGA 구현이 끝났다는 뜻은 아니다.

## 결론

- 권고 구조: 인터페이스 A(cell-level 완료·출력·해제) + 4,096 slot 유한 해시 누적기(활성 한도 3,072) + bitmap scan canonical CSR drain. 기본 A/F18/B0/M0/4B (51,320 B), 대체 A/F18/C3/M1/4B (51,392 B), A/F23/B0/M0/8B (53,880 B), A/F23/C3/M1/5B (53,952 B).
- 근거: 정밀도 42패치 714조건(F18이 C1~C3 최소), 봉인 보류 162조건, 유한 A 개발 36 + 보류 사후 54조건이 모두 bit-exact. 평가한 B/C보다 SRAM·확장 DRAM이 작고, 봉인 8개 시나리오의 조건부 모델 makespan 1위.
- 남는 것: Phase 7 #6 PARTIAL(B/C compact index 미구현, 독립 검증 없음), 실데이터 spill 미발생, C4 BLOCKED, cache tag/LRU 비용 미계상, 물리 구현 없음.

## 이번 단계의 확인과 발견

- 봉인·원시 결과 무결성: 전부 일치 (`integrity-audit.json`, `reproducibility-audit.md`).
- 회귀 173/173 (`regression-results.json`).
- 새 정정 R09: Phase 8-A의 pooled lookup 수(F18 63.6 M, F23 127.3 M)는 같은 스트림을 3배·6배 센 값이다. 고유 기여는 F18 21,213,199, F23 21,220,017. 분포 통계는 그대로다.
- 공개 준비: `results/exp019/phase2b/error-cases.csv`(95.7 MB)는 공개에서 빼야 한다. 개인 경로·토큰·비공개 명세 원문은 공개 후보에서 검출되지 않았다.
- 원본 데이터 없는 코드 복사본에서 151 tests 통과, 3 모듈은 공개 결과 파일 또는 `results/tmp/` 폴더가 필요하다.

## 판정

`acceptance.csv`: 20개 중 PASS 19, PARTIAL 1 (#13 기여 정리: 김예지 기여는 보고서 기반 근거만 있고 두 연구자 검토와 공식 승인 기록이 없음).

## 파일 안내

| 용도 | 파일 |
|---|---|
| 최종 보고서 | `final-research-report.md` |
| 요약 | `executive-summary-ko.md`, `abstract-en.md` |
| 구조 명세 (단일 기준) | `final-architecture-spec.md` |
| 설계 결정 | `final-design-decision.md` |
| 후보·정밀도 표 | `final-candidate-comparison.csv`, `final-precision-comparison.csv`, `probe-histogram-unique-streams.json` |
| 이력·판정 추적·정정 | `experiment-history.csv`, `acceptance-traceability.csv`, `correction-history.md` |
| 주장 추적 | `final-claims-and-evidence.csv` |
| 기여·한계·후속 | `contributions.md`, `research-limitations.md`, `hardware-validation-roadmap.md` |
| 재현 | `reproducibility-guide.md`, `reproducibility-audit.md`, `integrity-audit.json`, `regression-results.json` |
| 공개 준비 | `public-file-inventory.csv`, `excluded-file-inventory.csv`, `github-readme-draft.md` |
| 공동 기록 초안 | `experiment-record-draft.md`, `joint-research-document-draft.md` |
| 그림 | `figures/fig01`~`fig14` (SVG) |
| 판정·인수인계 | `acceptance.csv`, `manifest.json`, `handoff.md` |

신규 코드: `experiments/exp019/phase8b_audit.py`(감사), `experiments/exp019/phase8b_report.py`(표·그림). 기존 계산·제어·모델 코드와 이전 단계 결과는 수정하지 않았다.
