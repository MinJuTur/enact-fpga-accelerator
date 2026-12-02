# EXP-013 Phase 5 — 스케줄링 설계 결정

최종 스케줄링 후보는 **B3 Ordered direct Cell-cached**로 고정한다. 최종 경로는 cell ordinal 순서의 스케줄, packed linked X, 기존 X cache와 reserve, early finish, Ordered direct CSR을 사용한다. 최종 경로에서 Adaptive 탐색, 다중 세포 그룹화, 그룹별 fan-out 및 비연속 출력 재정렬을 제외한다. 기존 구현과 Phase 1~4 결과는 비교와 재현을 위해 보존한다. Held-out 결과는 Phase 6에서 확인한다. [고정 평가 프로토콜](evaluation-protocol.json)

## 독립 대조 결과

Phase 3·4 설정별 JSON 100개의 SHA-256을 목록과 대조했다. 결과 요약표의 집계를 재사용하지 않고 원본 JSON에서 policy·산술·예산별 조건을 재구성했다. 이벤트 payload와 metadata를 합산해 kernel DRAM을 검산했고, PCIe 및 DMA 항목은 각 경계에 남겼다. 패치·산술 모드 안에서 independent CSR 해시가 일치하고 기여 수, 최종 live state, 총용량 및 accumulator 한도가 충족됨을 확인했다. Support **88/88**과 F18 value **12/12**가 통과했으며, 기존 회귀 로그의 52개 통과를 확인했다. [감사 기록과 입력·소스 해시](development-audit.json) · [설정별 원본 위치와 SHA-256](../../results/exp013/phase4/evidence.json)

주 비교 단위는 개발 패치 4개 × 64/512 KiB × 11개 support 정책이다. Full 18,085 features, u16 count, packed linked X, F18 layout 및 canonical CSR 의미를 유지했다. B3와 그룹 후보의 캐시는 25%다. Row와 Tile32 대조군은 EXP-012의 캐시 0%와 임시 CSR 경로를 사용했다. F18 value 검증의 정수값과 overflow 결과는 각 산술 모드 내에서 비교했다. [개발 비교와 실행 기록](../../results/exp013/phase4/README.md)

| 개발 패치 | 64 KiB 최선 그룹 / B3 대비 증가 | 512 KiB 최선 그룹 / B3 대비 증가 |
| --- | --- | --- |
| `patch_3_2` | Fixed-16 / 60,946 B | Fixed-16 / 60,266 B |
| `patch_5_5` | Fixed-8 / 45,426 B | Fixed-16 / 38,090 B |
| `patch_3_5` | Fixed-16 / 26,012 B | Fixed-16 / 26,470 B |
| `patch_1_2` | Fixed-16 / 47,070 B | Fixed-16 / 49,744 B |

- **입력 재사용과 제어 비용.** 56개 그룹 조건 중 순절감은 0개였다. 연속 출력 32개 중 X를 절감한 15개 모두 기타 비용이 절감량 이상이었다. 공유율이 가장 높은 개발 패치 `patch_5_5`에서도 512 KiB의 Fixed-16은 X를 1,130 B 절감했고 총량은 38,090 B 늘었다.
- **순서와 fan-out.** 비연속 그룹 24개에서 임시 CSR 읽기·쓰기 비용이 X 절감량을 초과했다. 같은 그룹 스케줄에서 bin별 fan-out과 edge별 접근을 대조했을 때 추가 DRAM 절감은 56/56에서 0 B였다. 기존 staging/cache가 연속 접근을 흡수했다.
- **공유 가중 기준.** Shared-count와 Shared-byte는 8/8 조합에서 그룹 및 스케줄 해시와 트래픽이 일치했다. 관측된 동일성은 이 후보 탐색 범위와 개발 데이터에 한정한다.
- **Adaptive.** 8/8 B3 fallback으로 정적 비교 후보 내 oracle gap은 0 B였다. 직접 B3를 선택한 경우와 동일한 bytes였고, Phase 4의 6개 조건에서 host 탐색·예측 비용을 조건당 12.97–25.91초 사용했다. 최대 절대 예측 오차 12,415,728 B는 임시 CSR 비용 상계에서 발생했다. [예측과 관측 비교](../../results/exp013/phase4/prediction_accuracy.csv)

보수적인 spill-free 상계는 실제 점유량보다 커서 실행 가능한 그룹을 탐색 중 제외할 수 있다. 그룹 accumulator spill/reload와 그룹별 B3 전환은 미구현이다. 이번 결정은 탐색 범위 32, 그룹 크기 최대 16, 현재 캐시·용량·출력 경로, 개발 데이터와 논리 DRAM 모델에 적용한다. 다른 데이터나 출력 경로에서의 그룹화 가능성은 열린 연구 질문이다. FPGA 지연과 에너지는 측정 범위 밖이다.

## Phase 6 held-out 평가

패치는 `patch_6_0`, `patch_4_5`, `patch_5_0`, `patch_1_3`, `patch_2_4`다. 최초 네 패치는 EXP-011의 평가 목록과 일치한다. 42개 Full 행의 linked 공유율 순위를 다시 계산해 하위 14개를 재현했다. 기존 개발·평가·known 제외 및 두 최소 규모 조건을 적용했을 때 `patch_2_4`가 최저 공유율 후보였다. [EXP-013 선정 기록](selection.json) · [EXP-011 원본 선정 기록](../../results/exp011/all/selection.json)

정책은 B3, Fixed-8, Fixed-16, Shared-count 및 Shared-byte로 고정한다. Fixed-8과 Fixed-16은 개발 8개 조합에서 관측된 최선 그룹을 모두 포함한다. 두 공유 기반 정책은 개발 데이터에서 일치했던 탐색 가설을 평가 데이터에서 대조한다. 정확히 50개 support 조건의 ID와 실행 설정은 프로토콜에 열거했다. F18 value 기본 계획은 패치당 support 차이가 가장 작은 실행 가능 그룹과 동일 예산 B3 한 쌍이다. support 승리 그룹과 대응 B3의 F18 value를 추가하고 중복 설정은 한 번만 실행한다. [50개 비교 조건과 F18 선택 규칙](evaluation-protocol.json)

B3가 모든 완전한 비교에서 최저 또는 공동 최저이면 기본 선택을 지지한다. 양의 순절감은 독립 정확성, 전체 ledger, capacity를 확인한 후 같은 후보와 B3를 새 캐시 상태에서 재실행한다. 재현된 이득은 반례나 적용 범위의 한계로 기록한다. F18 value의 트래픽과 양자화에 따른 nnz 변화는 따로 기록한다. 평가 결과가 나온 뒤 패치, 예산, 탐색 범위, 정책과 임계값을 고정한 채 해석한다. 변경된 설계는 후속 탐색 실험으로 분리한다.

### Phase 6 실행 계획

다음 명령은 평가 단계에서 사용한다. Phase 5는 평가 데이터 로딩과 모델 실행 없이 종료한다.

```powershell
# $python은 검증된 Python 3.11.9, $dataRoot는 로컬 human_colorectal 경로
# $out은 새 로컬 결과 디렉터리
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$protocol = Get-Content experiments/exp013/evaluation-protocol.json -Raw | ConvertFrom-Json
foreach ($patch in $protocol.evaluation_patches) {
    $policies = @($protocol.policies)
    & $python -B -m experiments.exp013.run --data-root $dataRoot --patch $patch --output (Join-Path $out "$patch-support.json") --policies $policies --budget-kib 64 512 --arithmetic support --lookahead 32 --max-group 16
    if ($LASTEXITCODE -ne 0) { throw "Support validation failed for $patch" }
}
# support 기록의 B3 유효성·독립 CSR·ledger·capacity를 확인한 뒤 실행
# $patch, $budget, $group은 고정 프로토콜의 value 선택 규칙으로 결정
$valuePolicies = @('cell_cached')
if ($group) { $valuePolicies += $group }
& $python -B -m experiments.exp013.run --data-root $dataRoot --patch $patch --output (Join-Path $out "$patch-value-$budget-$group.json") --policies $valuePolicies --budget-kib $budget --arithmetic value --lookahead 32 --max-group 16
if ($LASTEXITCODE -ne 0) { throw "F18 value validation failed for $patch" }
```

평가 전에 protocol과 감사 기록의 해시, 저장된 코드 해시, Phase 1~4 기록, EXP-011 선택 및 입력 지문을 확인한다. support JSON을 패치별로 확인하고 온칩 용량 위반, 불균형한 ledger, CSR 또는 기여 수 불일치가 있으면 승리 판정과 value 후보 확정을 보류한다. 재현 확인은 새 출력 경로에 저장한다. feasibility 실패와 검증 실패를 조건 목록에서 유지한다.

## EXP-014 및 EXP-015 전달 조건

- **EXP-014.** B3의 cell-ordered schedule, packed linked X, 기존 cache/reserve 및 Ordered direct CSR을 형식 대조 기준으로 삼는다. 반복 가중치, unity payload, edge metadata와 전송 인코딩의 증가·절감분을 각 PCIe/DMA/kernel DRAM 경계에서 계산한다. EXP-012/013에서 이미 계상한 linked X, cache 및 직접 CSR 절감은 다시 더하지 않는다.
- **정밀도.** F18/I11은 팀 합의 전 후보이며 F23/I11은 별도 대안이다. F18 누적은 29비트와 overflow 1비트이며 출력/partial value는 4 B다. F23은 누적 34비트와 overflow 1비트이며 저장 폭은 8 B다. 더 세밀한 F23 양자화가 정확도에 미치는 효과와 저장 폭의 트래픽 효과는 별도 조건으로 검증한다. EXP-013의 12개 value 검증은 F18 조건이다. [EXP-012 포맷과 정밀도 후보](../exp012/README.md)
- **EXP-015.** 선택 경로의 실제 host 입력 변환·cell 스케줄 생성·검증 경계를 측정한다. 기본 경로의 host 합계에는 B3를 준비하는 비용을 포함한다. Adaptive를 비교할 때는 후보 탐색·예측 비용 및 RSS를 함께 기록한다. 생산 경로의 B3는 기존 `experiments.exp012.run`에서 `--stage B3 --schedule cell_cached --finalization ordered_direct_csr --finish-early`로 지정할 수 있다.
