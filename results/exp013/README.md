# EXP-013 — Memory-constrained adaptive cell grouping

최종 스케줄링 경로는 **B3 Ordered direct Cell-cached**다. 개발의 완전 비교 8개에서 B3와 Adaptive가 공동 최저였으며, Adaptive는 모두 동일 B3 경로를 선택했다. Held-out 완전 비교 8개에서 B3가 단독 최저였다. 나머지 두 held-out 조합에서는 64 KiB 용량 상계로 그룹 조건 네 개씩이 제외됐다.

| 구분 | 패치 × 예산 × support 정책 | Support 통과 / 예정 | 용량 제외 | F18 value 통과 |
| --- | --- | ---: | ---: | ---: |
| 개발 | 4 × 2 × 11 | 88/88 | 0 | 12/12 |
| Held-out | 5 × 2 × 5 | 42/50 | 8 | 10/10 |
| 통합 | 위 두 행의 합계 | 130/138 | 8 | 22/22 |

- [최종 결과와 재현 명령](final-summary.md)
- [전체 조건 manifest](final/condition-manifest.csv) · [비교 및 용량 제외 요약표](final/context-summary.csv) · [최종 감사 및 재현 근거](final/final-audit.json)
- [개발 트래픽 변화율](final/development-change.svg) · [held-out 트래픽 변화율](final/held-out-change.svg) · [입력 절감과 추가 비용](final/cost-decomposition.svg)
- [IEEE 논문 영문 초안과 발표 핵심 문장](paper-and-talk.md) · [EXP-014/015 전달 조건](handoff.md)
- [Phase 3](phase3/README.md) · [Phase 4](phase4/README.md) · [Phase 5 설계 결정](../../experiments/exp013/design-decision.md) · [Phase 6](phase6/README.md)

논리 DRAM 트래픽을 비교한 동일 조직 내 실험이다. FPGA 지연·에너지는 미측정이며 그룹 accumulator spill/reload 및 그룹별 B3 전환은 미구현이다.
