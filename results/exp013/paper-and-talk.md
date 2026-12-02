# EXP-013 — IEEE paper and talk material

## Results

We evaluated B3 Ordered direct Cell-cached against memory-constrained grouping on full 18,085-feature workloads at 64 and 512 KiB. The development matrix comprised four patches and 11 policies. The frozen held-out matrix comprised five patches and five policies. All 130 executable support-model conditions and all 22 selected F18 value conditions passed validation against independent CSR references. Eight held-out support settings were excluded by the conservative group memory bound. F18 value comparisons checked canonical row pointers, column indices, integer values, and overflow flags.

B3 attained the minimum modeled kernel DRAM traffic in all eight development patch–budget combinations. Adaptive selected the same B3 path in every combination and consequently tied B3 with zero regret within the compared policy set. B3 was the unique minimum in all eight complete held-out comparisons. In the other two held-out comparisons, at 64 KiB for `patch_6_0` and `patch_5_0`, the frozen group policies were excluded. Those cases establish feasibility for B3 under the tested model, with no executed group comparator.

## Discussion

Some group schedules reduced X reads, but schedule/control and output costs offset their savings. In the 88 executed grouped support conditions, bin-level fan-out eliminated zero additional DRAM bytes relative to an edge-by-edge replay of the same schedule. The existing staging and cache handled this reuse at the modeled DRAM boundary. Nonordinal groups incurred temporary CSR traffic, and the adaptive search added host preprocessing without reducing traffic beyond direct B3 selection on development patches. These results support using B3 without adaptive search or multi-cell grouping in the selected execution path.

The comparison covers patches from one tissue and a fixed candidate set. Group admission uses a conservative row-support bound and can exclude workloads that a finer implementation could accommodate. Group spill/reload and per-group switching to B3 remain unimplemented. The reported traffic is logical DRAM traffic. FPGA latency and energy were outside the measurement scope. Future work can test tighter bounds, canonical output strategies with lower writeback cost, and the workload and hardware conditions under which additional reuse would pay for its control cost.

## Figure and table notes

- Use the [condition and validation table](README.md) for totals and the [patch–budget table](final/context-summary.csv) for complete versus capacity-excluded comparisons.
- The two [development](final/development-change.svg) and [held-out](final/held-out-change.svg) figures use matched B3 denominators. Positive percentages indicate more bytes. Capacity exclusions are marked **E**.
- The [cost decomposition](final/cost-decomposition.svg) shows the smallest-traffic executable group for each context and the smallest-traffic temporary-CSR group separately. The panels have different scales. For each group, net savings equal X-read savings minus the schedule/directory increase and the CSR/partial increase.

## 발표용 핵심 결과

1. 개발에서는 B3와 동일 경로를 고른 Adaptive가 8개 조합에서 공동 최저였고, held-out 완전 비교 8개에서는 B3가 단독 최저였다.
2. X 읽기를 줄인 그룹도 추가 제어·출력 비용을 상쇄하지 못했다. 같은 스케줄에서 fan-out을 추가해 줄인 DRAM 바이트는 실행된 그룹 88개 모두 0이었다.
3. Held-out 64 KiB의 두 조합에서는 그룹 상계 때문에 그룹 비교 조건 8개가 제외됐다. 이들은 모델의 용량 판정으로 별도 보고한다.
4. 최종 경로는 Adaptive 탐색과 다중 세포 그룹화를 제외한 B3다. 이 결론의 범위는 동일 조직의 논리 DRAM 모델이다.
