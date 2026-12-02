# EXP-014 Phase 2 — 개발 패치 결과

고정폭 기준 패킷을 개발 패치 4개의 F18/F23에서 실제 생성·복원했다. 8개 조건 모두 EXP-011 입력 지문과 full 통계, EXP-013 H2D X·schedule 크기, 독립 q/flag와 스케줄·행·기여 검산을 통과했다. Patch_3_2의 F18 decoded packet으로 계산한 CSR indptr, indices, 정수값과 overflow는 독립 oracle 및 Phase 1 해시와 일치했다. 구조·값·overflow 불일치는 각각 0, 출력은 3,836,572 nnz였다. 두 실행의 workload 상세 JSON과 패킷 해시가 바이트 단위로 일치했다. [검증과 분포](workload-details.json) · [실행 명세](../../../experiments/exp014/phase2.md)

## 측정된 기준 패킷과 workload

| Patch | 실제 H2D (X + schedule) B | Edge | Linked nnz | Cell run / 전체 cell | Exact unity edge / raw contribution |
| --- | ---: | ---: | ---: | ---: | ---: |
| patch_1_2 | 20,292,374 + 1,491,748 | 124,307 | 3,151,947 | 8,929 / 8,929 | 85.21% / 84.64% |
| patch_3_2 | 25,512,680 + 2,036,860 | 169,733 | 3,946,252 | 11,840 / 11,840 | 80.36% / 79.43% |
| patch_3_5 | 6,913,442 + 752,032 | 62,664 | 1,039,405 | 5,193 / 5,431 | 80.26% / 76.89% |
| patch_5_5 | 29,060,330 + 1,233,040 | 102,748 | 4,661,991 | 7,817 / 7,841 | 76.79% / 77.52% |

기준 크기는 F18/F23에서 같다. 원래 zero와 rounded unity는 8조건에서 모두 0이었다. 패치 순서대로 quantized zero edge는 F18에서 33/54/22/44개, F23에서 6/7/2/7개였다. Cell ordinal은 비감소하고 last 및 원래 edge permutation이 일치했다. Run 중앙값은 13/14/11/12, p95는 26/26/21/24, 최대는 73/95/50/49였다. 빈 cell 238개와 24개가 각각 patch_3_5와 patch_5_5에 포함됐다. [워크로드 CSV](workload.csv) · [가중치 유형과 run histogram](workload-details.json)

네 패치의 max gene은 18,084로 15 bit가 필요하다. Full count 최댓값은 122/236/205/106이며 count는 기존 u16을 유지한다. Row 내부 gene은 정렬돼 있고 8-bit 양수 delta로 표현 가능한 비율은 48.31/44.21/33.87/62.39%다. u16 delta는 관측 구간에서 100%다. 원래 bin ordinal은 18~19 bit, dense linked ordinal은 16~18 bit다. Run 내부 dense ID의 약 절반이 음수 delta이며, signed 8-bit로 표현되는 비율은 0.17~0.47%다. Linked row pointer의 최대는 4,661,991 entries, X0 entry 영역의 최대 크기는 27,971,946 B다. 데이터 규모에 따라 u32 entry offset과 u32 byte offset의 한계를 각각 검사해야 한다. [행·gene gap·count·주소 분포](workload-details.json)

Phase 2의 최종 측정은 Phase 1 HEAD `d57f2f2370dd159ade6a25f5b907b7692f969636`에서 식별된 Phase 2 소스의 작업 트리로 실행했다. Windows build 26200, 기존 Python 3.11.9, 1-thread OpenBLAS/MKL 설정이다. 패치별·정밀도별 세 반복을 합친 F18 중앙값은 encode 38.8 ms, decode 26.9 ms였고 F23은 39.4 ms, 24.3 ms였다. Prepare 중앙값은 각각 314.8/312.0 ms였으며 각 정밀도에서 패치당 한 번 측정했다. 표본 최대 RSS는 1,797,439,488 B였다. Decode는 검증 후 buffer view를 반환한다. 파일 I/O 및 FPGA 디코딩 시간은 측정 범위 밖이다. 최종 회귀 57개가 1.596초에 통과했다. AnnData 중복 observation name 경고 2개가 기록됐다. [버전·환경·코드 지문·반복별 시간/RSS](run.json)

## 압축 후보의 예측

아래 값은 F18 packed 전체 H2D 입력 대비 절감률이다. 패딩 민감도에서는 세 section 정렬 비용이 최대 165 B였다. 구현 이후 각 형식의 실제 header와 framing을 검산해야 한다.

| Patch | S1 unity | S2 cell run | S3 결합 | X1 u16 gene | X2 gene delta + byte directory | X3 u32 pointer | S3+X1+X3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| patch_1_2 | 1.46% | 1.95% | 3.41% | 28.94% | 30.58% | 2.11% | 34.46% |
| patch_3_2 | 1.49% | 2.12% | 3.61% | 28.65% | 29.27% | 2.22% | 34.47% |
| patch_3_5 | 1.97% | 2.73% | 4.70% | 27.12% | 25.92% | 2.94% | 34.76% |
| patch_5_5 | 0.78% | 1.15% | 1.93% | 30.78% | 35.72% | 1.20% | 33.91% |

X2는 X0보다 네 패치에서 작다. X1 단독보다 patch_3_5에서 크고, 같은 u32 pointer를 적용한 X1+X3와 비교하면 patch_5_5에서만 1,132,813 B 작다. X3에서 map을 유지한 u32 pointer의 독립 절감은 225,672~611,724 B다. Map을 u24로 좁히는 별도 후보는 linked row당 1 B를 더 줄인다. Dense linked ID는 map을 남긴 채 102,748~169,733 B의 edge 절감을 제공한다. Cell run을 적용한 조건에서 S4 delta는 모든 패치에서 고정폭 dense ID보다 크다. 원본 ID 조회 보존이나 cache key 변경 비용을 구현에서 확인한다.

Unity 생략 후 상위 16개 q의 coverage는 F18 0.99~1.12%, F23 0.20~0.33%다. 동일 nonunity q의 cell 내부 연속 run은 관측상 모두 길이 1이다. Dictionary16과 RLE는 S1 대비 커졌다. Bin/group 표현은 순서 복원 전부터 schedule보다 컸다. 고정 contribution stream은 전체 기준 H2D의 약 1.84~2.08배로 확장된다. 이 수치에는 host symbolic 준비나 reorder 버퍼의 실행 비용이 포함되지 않는다. [후보별 payload·metadata·padding](candidates.csv) · [기여·bin 단위 비교](alternate-streams.csv)

## 전송 경계와 Phase 3 권고

경로 A에서는 압축본이 H2D를 줄이고, preload와 kernel은 기준 형식을 사용한다. 압축본을 DRAM에서 staging한 뒤 풀면 압축 패킷 길이의 두 배가 추가 DRAM I/O가 된다. 경로 B의 F18 논리 kernel DRAM 절감 예상은 X1 13.44~14.89%, S3+X1+X3 16.87~18.42%다. Patch_3_2 64 KiB에서 결합 후보의 H2D는 18,051,906 B, kernel DRAM은 51,163,206 B다. 같은 후보의 A kernel은 기준 62,311,756 B다. D2H와 DMA readback은 같은 canonical CSR을 사용한다.

Cache replay는 기존 6 B decoded entry, 같은 1,600 B reserve 및 온칩 분할로 양쪽 예산의 X read를 재생했다. 보존된 5개 F18 patch/budget의 X payload, pointer 및 합계가 일치했다. F18 보존본이 없는 나머지 3개는 반대 예산의 일정한 schedule/index/CSR 항목과 동일 조건의 X replay를 결합한 투영이다. 모든 패치의 관측 accumulator peak가 64 KiB 분할 안에 있고 기존 spill/reorder가 0임을 확인했다. F23의 kernel/D2H 성능은 별도 F23 value 기준이 필요하다. [전송 경계 표](boundaries.csv) · [캐시 재생 근거](cache-replay.json)

Phase 3의 우선순위는 **X1 기준 → X1+X3 → S1·S2 개별 및 S3 결합**이다. X2는 patch_5_5에서 X1+X3 대비 H2D 1,132,813 B, 64 KiB 논리 kernel DRAM 1,263,697 B의 추가 이득이 있어, row decoder와 랜덤 접근 비용을 검증하는 조건부 후보다. S4의 고정폭 dense ID는 map·cache key 검증 후 추가할 수 있다. S4 delta, dictionary/RLE 및 bin/group·contribution stream은 이번 분포와 예상 비용으로 우선 구현에서 제외한다.

Phase 3 전에 u32 offset fallback, 압축 DRAM의 row directory와 원본 bin 조회, decoder/FIFO의 기존 scratch 공유 여부와 동일 예산 배치, A/B 비교에 사용할 alignment를 결정한다. 압축 후보의 실제 byte stream·round trip·CPU 비용, 4 B cache의 hit 변화, 물리 DRAM 트랜잭션, FPGA throughput 및 보류 패치는 미검증이다. F18/F23 산술과 인터페이스는 팀 최종 합의 전이다.
