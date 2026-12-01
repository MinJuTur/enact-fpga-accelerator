# EXP-012 결과와 재현 근거

실험·최종 재현성 검증 완료, [PR #6](https://github.com/MinJuTur/enact-fpga-accelerator/pull/6) main 병합 완료(667af4f)이다. **125개 완료 기록과 120개 고유 설정**을 보존한다. 완료 기록 중 **121개**는 명시적 kernel ledger이고 **4개**는 B1/B2 합성 계상이다. Phase 5가 인용한 Phase 4 support 13개와 Phase 7 재실행 37개는 새로운 연구 설정으로 집계하지 않았다.

| 근거 | 위치 |
| --- | --- |
| 통합 결과 및 traffic breakdown | [integrated-results.csv](integrated-results.csv). 이벤트별 B·횟수·entry, PCIe/DMA, kernel payload/metadata, 케이스와 원본 해시 |
| Capacity, format, 산술 및 정확성 | [unique-settings.json](unique-settings.json)에 실제 적용 설정. [format 정의](../../experiments/exp012/formats.json)와 [evidence 목록](evidence/README.md)의 case JSON에 capacity partition/peak, format, validation, CSR 해시 |
| 패치 특성·baseline·비교 | [워크로드](development-workloads.csv), [패치별 비교](development-comparison.csv), [baseline 및 동률](baseline-selection.json) |
| 포맷·정량 검증 및 legacy | [ablation](format-ablation.csv), [Full F18 value](full-f18-value.json), [B0 실제 대조](reproducibility/b0-comparison.json) |
| 논문 및 다음 설계 | [통합 분석](Summary.md), [주장과 근거](claim-evidence.md), [EXP-013 설계 조건](exp013-design-conditions.md), [SVG](figures/fig2-development-normalized.svg) |
| 환경 및 최종 검증 | [Phase 7 보고서](reproducibility/Summary.md), [환경·소스 해시](reproducibility/preflight-metadata.json), [정정 및 로그 출처](reproducibility/phase6-corrections.json), [최종 테스트](reproducibility/tests-final.txt) |

## 소형 근거에서 분석 재생성

    & $python -B -m experiments.exp012.phase6 --evidence results/exp012/evidence --output $freshDirectory

저장소 루트의 Python 3.11.9 실험 환경에서 새 출력 경로를 지정한다. 원본 데이터, 이전 검토 ZIP 및 results/tmp는 필요하지 않다. 통합 CSV·manifest에 있는 results/tmp 상대경로는 역사적 ID다. 실제 근거 위치는 index가 가리킨다. 125개 정상 case JSON의 원본 바이트와 SHA-256을 보존한다. Git의 -text 속성으로 줄바꿈 자동 변환을 막았다.

[source-hashes.json](source-hashes.json)은 Phase 6 역사적 provenance다. 새 실행의 provenance에는 읽은 로그 사본과 현재 분석 코드의 해시를 기록한다. 기존 ZIP 해시는 index의 historical_archives에 있다. EXP-011 patch_metrics.csv는 실행 당시 CRLF를 보존했다. FP32 최초 저장 실패의 부분 JSON은 보존하며, 실패 로그는 경로를 제거한 검토 사본만 담았다. 변환 규칙과 양쪽 해시는 Phase 7 정정 기록에 있다. PNG 바이트 검산은 Phase 7 기록을 참조하며 저장소에는 SVG 5종을 둔다.

결과는 네 개발 패치와 실제 실행한 모델·순서·예산의 논리 트래픽에 해당한다. FPGA 속도·전력·물리 자원 및 42개 패치 전체 일반화는 검증하지 않았다.
