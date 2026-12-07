# EXP-019 Phase 1-B PE 계약

## 보고서 근거와 지원 범위

입력 count는 u16(0~65,535), FP64 가중치는 유한한 [0,1]이다. 최근접 양자화의 유효 계수는 round(w × 2^F)다. 유효 계수가 2^F이면 우회하며 정확한 unity와 반올림 unity를 통계에서 구분한다. 비우회 q=0은 0 기여이고 우회는 x<<F다. 일반 곱은 x×q이고 F16/F18/F23에서 각각 32/34/39비트다. 우회 최대값도 같은 폭에 들어간다.

| F | I11의 A / 상태 폭 | I6의 A / 상태 폭 |
|---|---|---|
| 16 | 27 / 28 | 22 / 23 |
| 18 | 29 / 30 | 24 / 25 |
| 23 | 34 / 35 | 29 / 30 |

S=A+P를 충분한 폭에서 계산한다. A'=min(S, 2^(I+F)−1), ovf'=ovf OR (S>상한)이다. 상한 도달은 새 overflow를 일으키지 않는다. A를 실수로 해석할 때는 2^F로 나눈다.

F16 입력의 낮은 비트부터 x16, q16, bypass1, last1, addr30이다. F16/I11 출력은 A27, ovf1, zero6, addr30이며 외부 값은 하위 32비트다. F18 입력은 x16, q18, bypass1, last1, addr28이다. F18/I11 외부 값은 A29, ovf1, zero2다. F18 전체 출력 워드의 주소 배치는 미확인이다. F23 64비트 입력의 주소 여유는 최대 23비트다. 실제 주소 폭과 F23 입력 워드는 후속 계약에서 결정한다. 내부 워드와 B0/C3 외부 패킷의 필드는 별도 계층에 속한다.

## 이번 재현 규약과 가정

- Half-tie는 ties-to-even으로 설정한다. 우회 payload q는 0이다. 비우회 q는 F비트 범위이며 플래그는 bool이다. 원본 half-tie와 payload의 정확한 계약은 미확인이다.
- F23/I11 외부 후보는 little-endian 5 또는 8바이트이며 A[33:0], ovf[34], 나머지는 0이다. 8바이트 표현은 슬롯 stride 후보를 의미한다. 두 후보 모두 잘못된 padding을 거절한다. I6 spill은 내부 Python 상태 쌍을 사용한다.
- 역사적 G1-D1과 q=0 포함 스트림을 사용한다. Cell/gene key의 최종 기여를 커밋한 뒤 결과를 즉시 인계하고 슬롯을 0으로 초기화한다. 역사적 출력은 0 키를 포함하고 canonical CSR에서는 0을 제거한다.
- 활성 슬롯의 FIFO는 할당 순서다. resident 접근은 나이를 갱신하지 않는다. reload는 새 할당으로 FIFO 뒤에 들어간다. 해제한 주소는 LIFO로 재사용하고 미사용 주소는 오름차순으로 부여한다. spill에는 key와 (A, ovf)를 유지한다. 이전에 출력한 key의 재접근과 종료 시 남은 활성·spill 상태는 오류다.
- 실험 정렬은 geometry ordinal의 cell→bin→gene, 그 전체 역순, bin→cell→gene, gene→cell→bin, 고정 seed shuffle이다. 좌표 동률은 원래 입력 위치 순서를 유지한다. shuffle은 Python 3.11 Random, seed 1901이다. 원래 seed, 전체 역순 정의, 타이브레이크, FIFO 재할당 세부는 미확인이다.
- 실제 데이터 smoke는 patch_3_2의 완전한 행을 고른다. 최저 ordinal의 비어 있지 않은 행, 공유 및 정확 unity 기여가 있는 최저 ordinal 행, F23에서도 q=0인 기여가 있는 최저 ordinal 행, 기여 수 최대 행을 사용하며 중복 선택은 합친다. 슬롯 무제한과 8개, I11 및 세 정밀도를 검증한다.

이 계약은 순차 기능 검증에 사용한다. Cycle-level ready/valid, RAW·forwarding·backpressure, 합성 자원과 FPGA 처리율은 후속 검증 항목이다.

## 재현 명령

원본 경로는 실행 시 로컬에서 지정한다. 워드에는 정밀도 태그가 없으므로 호출자가 계약에 맞는 F를 명시해야 한다. 동일한 raw 값이 두 해석 모두에서 유효할 수 있다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host 'human_colorectal 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$run = "results/tmp/exp019-phase1b/$(Get-Date -Format yyyyMMdd-HHmmss)"
& $py -B -m experiments.exp019.phase1b --data-root $dataRoot --output "$run/first"
if ($LASTEXITCODE -ne 0) { throw 'Phase 1-B 검증 실패' }
& $py -B -m experiments.exp019.phase1b --data-root $dataRoot --output "$run/replay" --replay-of "$run/first" --publish "$run/summary"
if ($LASTEXITCODE -ne 0) { throw 'Phase 1-B 재실행 검증 실패' }
```
