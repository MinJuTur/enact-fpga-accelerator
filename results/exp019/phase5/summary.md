# EXP-019 Phase 5 개발군 결과

개발 패치 patch_3_2, patch_3_5, patch_5_5, patch_1_2에서 기준 72조건, B0/M1 대조 36조건, 최적화 12조건이 모두 PASS다. 기준 중 18조건은 patch_3_2의 Phase 4 근거이고, 102조건은 신규 실행이다. 신규 조건은 독립 정수 CSR을 전수 대조했고, 입력 및 oracle 지문을 Phase 2-B와 확인했다. 종료 잔류 및 I11 overflow는 0이다. 154개 회귀와 대표 재실행 4조건이 통과했다.

## 기준 F18/B0/M0

| 인터페이스 | 최대 논리 SRAM B | 확장 kernel DRAM B | H2D B | D2H B |
|---|---:|---:|---:|---:|
| A | 34,586 | 227,285,354 | 87,292,506 | 98,847,504 |
| B | 58,812 | 277,541,211 | 89,073,743 | 147,862,588 |
| C | 64,966 | 783,770,051 | 89,073,743 | 98,847,504 |

SRAM은 네 패치의 보수적 live 최대치, DRAM과 PCIe는 네 패치 합이다. 고정 예약은 모두 65,536 B를 준수했다. B/C의 조기 슬롯 해제에도 직접 lookup과 C의 행 상태가 추가되어 총 live SRAM은 A보다 높았다. B의 직접 lookup SRAM 접근은 기준 1,299,569,544 B에서 더티 블록 적용 후 613,837,251 B로 52.77% 줄었다. 해당 B의 전송 레코드, 확장 논리 DRAM 및 PCIe payload는 기준과 같았다.

## C 행 버퍼

F18/B0의 896엔트리 variant는 행 fallback을 3,699건에서 2,811건으로 줄였고, 확장 kernel DRAM은 783,770,051 B에서 663,424,143 B로 15.35% 감소했다. 슬롯이 감소하면서 patch_5_5의 키 spill이 11,025건 발생했다. 해당 variant의 보수 피크는 65,080 B다. Dirty reset만 적용한 C는 행 fallback 3,699건을 유지했고, 슬롯 감소로 확장 논리 DRAM이 295,136 B 증가했다.

## 입력 형식, 폭, 비용 경계

동일 분할 A/F18/M1에서 C3는 B0 대비 H2D 31.23%, 확장 kernel DRAM 14.15%를 바이트 합산 기준으로 줄였다. B의 F18 key stream은 A/C CSR보다 49,015,084 B 크다. B의 packed-coordinate Host 변환은 동일 key wire의 별도 decoder 후보이며, 작은 gene 태그를 이용한 압축 wire는 가정된 바이트 투영으로 보존했다.

F23 5B/8B는 동일 정수 상태를 복원했다. A/C B0의 D2H 합은 111,201,513 B와 148,177,816 B다. C에서는 행 상태 초기화와 drain 때문에 폭에 따른 추가 DRAM 차이가 크다. 64B 물리 접근 열은 패킷 주소 및 모델 가정으로 계산한 접근 범위다. Dense 상태의 전체 주소 trace와 물리 포트 성능은 미확보다.

## Host 실측과 조건부 시스템

Host 측정은 개발군 실행 종료 후 진행했다. Prepared는 1회 워밍업과 5회 실측, raw는 1회 워밍업과 2회 실측이다. Last 생성 시간에는 독립 last 검사 시간이 포함되지 않는다. B의 복원 payload는 실제 조건 체크포인트의 SHA-256으로 확인했다. F18의 기존 B decode는 패치별 중앙값 304~2,660 ms였고, packed 좌표 정렬은 92~500 ms였다. 패치별 3.30~5.58배의 복원 개선과 함께 추정 임시 배열은 약 1.56배 증가했다. CPU FP64의 네 패치 중앙값 합은 prepared 0.878초, raw 93.751초다. 원본 파일 준비 중앙값 합은 92.847초였다.

공유 1-slot 조건부 nominal의 네 패치 prepared makespan은 A/F18/B0 0.797초, 기준 B/F18/B0 7.833초, 개선 B/F18/B0 2.694초다. 개선 C/F18/B0는 기본 행 용량 1.682초, 896엔트리 1.684초였다. 기준 18개 중 가장 낮은 명목 makespan은 A/F23/B0/8B의 prepared 0.748초, raw 93.595초였다. 같은 후보가 사전 고정 8개 시나리오에서 앞섰고 Host worker가 가장 높은 이용률을 보였다. Raw 값은 별도 구간 측정 중앙값을 연결한 추정이다.

F23 A/C의 5B 복원 중앙값 합은 0.224초, 8B는 0.163초였다. Nominal prepared 모델에서 5B는 8B보다 빨라지는 양의 추가 pack penalty가 없었다. 같은 모델의 별도 DRAM 대역폭 탐색에서 C의 5B/8B 순위 전환은 4~8 GB/s 구간, A/B0의 전환은 1~2 GB/s 구간에 있었다. 실제 장치 packer 처리율이 확보될 때까지 두 폭의 결과를 함께 유지한다.

같은 F 안에서 확장 장치 DRAM, PCIe, 피크 SRAM을 기준으로 A/B0와 A/C3가 기준군 Pareto 전면에 남았다. F18/B0 고정 최적화 대조에서도 A가 세 variant를 지배했다. 이 관계는 구현된 wire·lookup·행 정책의 범위에 해당한다.

## 재현성과 한계

프로토콜 SHA-256은 a1831a4941421558ed438a7c3529f88c57ac9c64df0e4785db4a845da00da83d다. 개발 실행의 manifest 작성부터 마지막 조건 체크포인트까지 약 1,957초였다. 신규 검증의 최대 개별 프로세스 working set은 1,732,808,704 B였다. 대표 A/F18/B0, B/F18/B0, C/F23/C3/5B, C-wide/F18/B0의 출력·장부·고정 Host 이벤트 지문을 재실행으로 검증했다.

별도 serial Host·CPU 계측은 패치별 wall time 합 634초, 최대 working set 1,757,327,360 B였다. 24개 기준 중 23개가 PASS이고 13번 비용 검산은 PARTIAL이다. 운영 SRAM 포트별 완전한 접근 trace와 dense 외부 상태의 물리 주소 열은 확보하지 못했다.

기존 C1~C3의 F18/F23 근거를 유지한다. C4는 역사적 채점 정의 미확보로 BLOCKED다. 장치 시간은 물리 자원·클록·memory port·II를 교정하지 않은 조건부 모델이다. Phase 6 보류군 및 최종 인터페이스·정밀도·저장폭은 고정할 평가 절차를 제안하는 상태다.

[후보 전수 결과](functional-validation.csv) · [메모리 및 논리 장부](traffic-ledger.csv) · [대역폭 시나리오](bandwidth-sensitivity.csv) · [통과 기준](acceptance.csv) · [재실행](reproducibility.json) · [재현 명령](reproduction.md)
