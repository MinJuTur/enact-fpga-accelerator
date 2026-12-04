# EXP-015 Phase 3 동기 모델

## 입력과 경계

개발 패치 `patch_3_2`, `patch_3_5`, `patch_5_5`, `patch_1_2` × 64/512 KiB × B0/B/M0, B0/B/M1, C3/B/M1의 F18 조건 24개를 사용한다. 공통 구조는 B3 Ordered direct Cell-cached, Full 18,085 features, u16 count, canonical ordered direct CSR이다. F18/I11은 후보 정밀도다. [Phase 2C 기록](README.md#phase-2c--후보-채택-기준) · [EXP-014 장부](../../results/exp014/handoff.md)

| 경계 | 사용 방법 |
| --- | --- |
| 장치 상주 kernel | 장치 DRAM의 입력에서 장치 CSR 쓰기까지 `device-services.csv`의 `kernel_ns`를 사용한다. 이 경계에서는 CPU와의 가속률을 산출하지 않는다. |
| Prepared input | Phase 2C의 같은 블록 CPU 전용 처리, vector Host 준비, F18 Host 출력 복원에 모델 장치 시간을 적용한다. 기존 CPU와 canonicalization 후보를 모두 비교한다. |
| 원본 파일 | Phase 2C의 기존 CPU와 C3 Host의 원본 H5/geometry부터 canonical CSR까지의 블록을 사용한다. CPU 후보의 이 경계는 미측정이다. Phase 2B adapter A는 별도 실측 참고값이다. |
| 공통 준비 고정 전체 | Prepared 비교의 양쪽에 패치별 Phase 2C CPU 파일 경계 공통 준비 중앙값을 같은 비용으로 추가한다. 시간 허용량은 Prepared와 같고 가속률은 전체 시간으로 계산한다. |

B0의 CPU와 나란히 측정한 전체 Host 블록은 없다. B0 투영은 C3 Host 준비에서 별개 B0/C3 전용 준비 실험의 **C3−B0 paired 차이 중앙값**을 뺀다. 원시 C3 블록, 고정 보정량, 적용 결과를 별도 열로 저장한다. Encoder-only 차이는 전용 준비에 이미 포함되므로 다시 더하지 않는다. B0/B/M0와 B0/B/M1은 같은 Host 근거를 사용한다. CSV 실측은 Phase 2A의 역사적 맥락에 남긴다. 사전 인코딩을 가정할 때 필요한 재사용 횟수와 amortization은 이번 결과에 적용하지 않았다.

## 자원 서비스

1. **DMA**. Decimal GB/s는 B/ns와 수치상 같다. 방향별 링크 시간은 링크 바이트를 해당 대역폭으로 나눈다. 입·출력 DRAM 시간은 각각 ingress 장부와 readback 장부에서 계산한다. Streaming은 두 서비스의 최댓값, serial은 합계다. 여기에 방향별 startup, `ceil(link_bytes/descriptor_bytes) × descriptor_ns`와 별도 Host staging 가정을 더한다. 대역폭 가정은 명시한 고정 비용을 포함하지 않는다. Descriptor 크기는 논리 DMA chunk이며 물리 transaction 관측값은 없다.
2. **Kernel**. DRAM 서비스는 kernel service bytes를 대역폭으로 나눈다. Decoder는 모든 schedule edge, 외부 X entry와 pointer 읽기, cache miss 처리, oversized streamed edge를 단일 공유 자원 수요로 합한다. Map 시나리오에는 miss 기반 map probe 서비스도 포함한다. q=0 edge의 schedule과 `last`는 유지된다. Accumulator는 active 기여, spill/reload 이벤트 및 출력 행 종료 서비스를 합한다. 행 종료 수요는 빈 행도 포함한 cell 수를 보수적 대리값으로 쓴다. CSR emit은 nnz, 모든 행 포인터와 header를 계상한다.
3. **Issue**. Nonunity의 조건부 처리율은 `PE lanes × clock / II × issue_utilization`이다. 공유 issue에서 unity와 nonunity 서비스 시간을 더한다. Ideal 설정의 independent unity에서는 두 서비스의 최댓값을 사용한다. Issue utilization을 적용한 뒤 별도 issue stall 계수는 추가하지 않는다. Accumulator rate는 PE 수와 별도로 유지한다.
4. **결합**. Kernel은 자원 독립 가정에서 다섯 서비스의 최댓값, serial 가정에서 서비스 합에 fill/drain을 추가한다. Serial 결과도 미모델링 stall의 상한을 보장하지 않는다. 패치 단계의 ingress → kernel → egress는 순차다. Kernel output write와 egress readback은 각각 결합한다. Python 복원 또는 oracle 시간은 장치 kernel 시간에 넣지 않는다.

`T_budget = T_CPU − T_host_prep − T_host_post` 및 `T_sync = T_host_prep + T_ingress + T_kernel + T_egress + T_host_post`를 각 블록에 적용한다. 호스트 예산이 0 이하인 경우와, 양수여도 특정 자원을 무한히 빠르게 했을 때 다른 고정 비용으로 달성 불가능한 경우를 구분한다. 양수 조건의 경계는 링크 양 방향을 동일 비율로 변경하거나, 전체 DRAM 대역폭 또는 양쪽 issue 처리율을 한 축씩 조정해 **동률이 되는 조건**을 계산한다. 이때 다른 단계의 rate·descriptor·startup은 고정한다. Issue 경계는 유효 처리율 조건으로 사용한다.

## 가정과 민감도

[고정 설정 JSON](phase3_assumptions.json)에 수치·단위·출처·근거 수준을 기록한다. 8 GB/s PCIe 및 16 GB/s DRAM은 EXP-014의 조건부 기준점을 재사용한다. Ideal은 이 대역폭에서 낮은 고정 비용과 자원 독립을 가정한 하한이며, 임의의 하드웨어에 대한 보편적 하한이 아니다. Nominal은 4 lanes, 200 MHz, II 1, shared issue, 유효 issue 0.8, 방향별 DMA 4 µs, 1 MiB chunk당 100 ns, fill/drain 5 µs를 가정한다. Restricted는 4/8 GB/s, 2 lanes, 150 MHz, II 2, issue 0.6, DMA/내부 서비스 serial 및 더 낮은 처리율을 비교한다. 실제 자원 구현 가능성과 FPGA timing closure는 미확인이다.

Nominal의 논리 기본, map, packed/section 16/64 B를 따로 평가한다. Map은 probe 비용을 한 번 추가하고, 독립 요청 모델은 X payload와 pointer를 대체한 뒤 실제 schedule span을 반올림한다. Section padding을 Host 링크에 합치지 않는다. 추가로 링크·DRAM·issue를 각각 0.5×/2×로 바꾼 제한적 비교를 수행한다. 물리 DRAM counter와 물리 transaction 측정치는 없다.

96개 공개 민감도 행을 재현하고, 24개 조건의 M0/M1 분할 및 단일 ingress beat 보수 여유를 대조한다. M1 reserve 1,696 B에는 decoder 상태 96 B가 포함된다. 추가 lane/bank/FIFO의 배치와 자원 동시 사용 상태는 미확인으로 표시한다. `precision_pe/`에는 README가 있으며 팀원 PE/HLS 또는 실측 장치 자료는 현재 통합돼 있지 않다.

## 실측과 모델의 기록

Host는 관측, 장치 항목은 조건부 서비스 추정으로 구분한다. 블록마다 CPU 및 FPGA Host route 시간을 유지하고 64/512 KiB는 동일한 패치 Host 관측 ID를 사용한다. 서로 다른 장치 설정이나 예산에서 재사용한 블록을 독립 실험 반복으로 합산하지 않는다. Path component의 중앙값을 조합한 추정치와 블록 차이 및 가속률의 중앙값을 모두 기록한다. 관측 범위는 신뢰구간이나 모집단 승률로 해석하지 않는다.
