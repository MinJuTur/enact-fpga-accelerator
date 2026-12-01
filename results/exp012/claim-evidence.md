# 논문 주장과 근거

| 후보 주장 | 수치와 실험 조건 | 해석 범위 | 근거 |
| --- | --- | --- | --- |
| Row의 X 재사용은 작은 예산에서 spill 비용으로 상쇄될 수 있다 | Full support 64 KiB의 네 패치에서 B3 Temp row partial은 3.60–123.30 MB이며 512 KiB에서는 모두 0 B | 측정 예산 및 F18 packed 조건. 정확한 문턱은 미측정 | [바이트 및 원본 ID](development-comparison.csv), [구간 비교](Summary.md#입력-재사용-partial-및-스케줄-교차) |
| Tile은 작은 예산의 whole-cell spill을 완화한다 | 64 KiB에서 tile32/64는 네 패치 모두 row보다 partial이 낮음. patch_5_5는 row 123,296,560 B, tile32 5,271,376 B, tile64 7,664,400 B | 타일 간 순위는 패치에 의존 | [Partial 그래프](figures/fig4-temp-partial.svg), [원단위](development-comparison.csv) |
| Key-slot이 partial을 줄여도 전체 트래픽은 커질 수 있다 | 64 KiB C FIFO row는 partial을 네 패치에서 줄였으나 kernel 변화율은 −12.96%, +48.04%, −9.04%, −1.13%. 512 KiB는 네 패치 모두 +64.19–68.41% | 비교에는 C contribution·directory 및 서로 다른 출력 경로 포함 | [Payload·metadata·PCIe](development-comparison.csv), [Stacked 그래프](figures/fig3-row-stack.svg) |
| Ordered direct cell-cached가 지정된 강한 baseline이다 | Full support, 64/512 KiB의 8/8 개발 조합에서 최저. 각 최저 B3 Temp 대비 48.25–50.53% 감소 | 지정 행렬 내부의 비교. C LRU와 중간 예산의 범위는 제한적 | [최저 및 동률 ID](baseline-selection.json), [기여당 B 그래프](figures/fig2-development-normalized.svg) |
| 추가 입력 재사용의 예산은 한정돼 있다 | 64 KiB Ordered direct 대비 관찰된 X 항목 차이 3.55–5.28%, 이상적 두 접근 모델에서 3.59–7.86% | 고정 출력과 기타 비용 가정. 그룹화의 구현 이득은 미검증 | [가정·분모](exp013-design-conditions.md), [입력 그래프](figures/fig5-input-headroom.svg), [정확한 B](input-reuse-headroom.csv) |
| Full F18 value의 세 모델이 같은 결과를 낸다 | patch_3_2, 64 KiB, nnz 3,836,572, support 감소 1,373, 추가 0, 독립 정수값·overflow flag 불일치 0 | 이 수치 정책 및 패치 기준. 생물학적 정확도, EXP-018 동일성, 타 패치 일반화는 미검증 | [원본 ID·CSR 해시·트래픽 변화](full-f18-value.json) |
| 표현과 최종화 선택도 트래픽을 바꾼다 | Phase 4 cell direct 고정 support F18/F23/FP32 62.35/77.70/63.03 MB. Row early false/true 299.72/231.59 MB | B1/B2는 합성 계상으로 별도 표기. FPGA 실측과 구분 | [Phase 4 ablation 및 민감도](format-ablation.csv) |
