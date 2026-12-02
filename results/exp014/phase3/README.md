# EXP-014 Phase 3 — 구현 및 대표 패치 검증

`patch_3_2`와 `patch_3_5`에서 B0·C1~C7의 F18/F23 실제 패킷 **32/32 조건**이 독립 source audit와 Phase 2 packed 바이트 예측을 통과했다. 모든 조건의 예측 오차는 0 B였고, B0 네 조건의 SHA-256은 Phase 2 패킷과 일치했다. X linked map·pointer·gene·count, 모든 edge의 bin/cell·q·exact/rounded/last, 순서, 기여 수를 확인했다. Source 기준을 벗어난 누락·중복은 0건이었다. 실제 workload에서 좁은 필드 fallback은 발생하지 않았다. [패킷별 section·해시·정렬](packets.csv) · [wire 명세와 실행 명령](../../../experiments/exp014/phase3.md)

## 실제 입력 바이트와 소프트웨어 시간

F18/F23의 패킷 크기는 두 패치에서 같았다. 인코딩·복원은 같은 환경에서 패킷별 warm-up 1회와 측정 3회를 수행했다. 아래 시간은 F18의 중앙값이다.

| 형식 | patch_3_2 bytes | encode / decode ms | patch_3_5 bytes | encode / decode ms |
| --- | ---: | ---: | ---: | ---: |
| B0 | 27,549,540 | 46.0 / 37.5 | 7,665,474 | 18.2 / 14.4 |
| C1 X1 | 19,657,036 | 81.4 / 63.1 | 5,586,664 | 19.7 / 12.6 |
| C2 X3 | 26,937,816 | 43.6 / 36.7 | 7,439,802 | 17.7 / 12.5 |
| C3 X1+X3 | 19,045,312 | 75.4 / 42.5 | 5,360,992 | 22.9 / 17.6 |
| C4 S1 | 27,140,346 | 89.0 / 207.8 | 7,514,583 | 18.6 / 65.5 |
| C5 S2 | 26,965,328 | 80.7 / 256.2 | 7,456,362 | 17.8 / 77.9 |
| C6 S3 | 26,556,134 | 71.0 / 229.9 | 7,305,471 | 18.5 / 71.9 |
| C7 결합 | **18,051,906** | 79.2 / 238.9 | **5,000,989** | 26.3 / 143.1 |

C7의 packed H2D 절감은 각각 **34.47%, 34.76%**였다. Header는 64 B 유지, packed padding은 0 B다. C7의 linked map은 각각 611,720/225,668 B, directory는 611,724/225,672 B, X payload는 15,785,008/4,157,620 B, run header는 94,720/41,544 B, 그 외 schedule payload는 948,670/350,421 B였다. Section 16 B 정렬은 C7에 14/35 B를, 64 B 정렬은 126/163 B를 더한다. 전체 조건의 최대 64 B section padding은 214 B다. Phase 2의 directory 합산 시나리오와 달리 여기서는 map과 pointer를 별도 section으로 맞춘다.

패킷 준비 F18은 585.4/192.0 ms, F23은 423.7/244.6 ms였다. C7 F18의 단독 폭 검사 중앙값은 3.35/1.88 ms이며 encode에도 포함된다. RSS 표본 최대는 1,692,667,904 B였다. Python narrow 복원은 전체 배열을 확장하고 schedule parser는 Python에서 edge를 순회한다. 이 시간은 Phase 4에서 소프트웨어 준비 비용으로 비교할 값이며 FPGA 디코더 시간으로 환산할 수 없다. 파일 I/O는 측정 범위 밖이다. 재현 커맨드, 버전, 스레드, 입력·소스 해시, 반복별 시간·RSS는 실행 JSON에 있다. [실행 기록](run.json)

## 독립 CSR과 경계 테스트

`patch_3_2` F18 B0와 C7은 각각 복원된 X와 edge stream만으로 CSR을 계산했다. 독립 oracle, Phase 1 및 manifest SHA-256을 확인한 EXP-013의 64/512 KiB value 보존본과 indptr·indices·정수값·overflow 해시가 일치했다. 4,401,076개 활성 기여, 3,836,572 nnz, 각 오류 및 overflow 0건이었다. 다른 형식은 완전히 같은 canonical 입력으로 복원됨을 확인하고 CSR 반복 실행을 생략했다. `patch_3_5` 및 F23은 입력 정확성 범위다. [CSR 및 패킷 접근 검증](validation.json)

최종 합성·회귀 테스트는 **63/63 통과, 실패 0**(1.893초)였다. AnnData fixture의 기존 중복 이름 경고가 2개 있었다. 초기 누락 테스트에서 유일한 bin edge를 지워 구조 검사가 먼저 실패했으며, 같은 bin의 다른 edge를 유지하도록 fixture를 수정해 구조를 통과하는 누락과 중복을 source audit에서 검증했다. Gene 65,536은 wide gene으로 packet fallback했고 u32 pointer 상한 및 u64 fallback은 대형 배열 없이 범위 선택과 주소 산술로 검증했다. 작은 schedule chunk가 run header나 record를 가르는 경우도 포함했다.

합성 fallback 시간은 `CompressedTest().fixture(18)`의 feature 차원을 65,537로 바꿔 `codec.encode(p, FORMATS["C7"])`와 `codec.choose(p, FORMATS["C7"])`를 측정했다. Pointer overflow는 `select_format(FORMATS["C7"], 65536, 65535, 2**32)`만 호출했다. 각 호출은 warm-up 1회 뒤 `timeit.repeat(number=1000, repeat=3)`의 호출당 중앙값이다. Gene fallback encode/선택은 189.88/3.04 μs, pointer 선택은 1.35 μs다. 실물 대형 pointer fallback의 encode 시간은 미측정이다. [합성 타이밍](fallback-timing.json)

## F18 경로 A/B와 동일 예산

| patch_3_2 C7 | 경로 A, 두 예산 | 경로 B, 64 KiB | 경로 B, 512 KiB |
| --- | ---: | ---: | ---: |
| PCIe H2D | 18,051,906 B | 18,051,906 B | 18,051,906 B |
| DMA preload | 27,549,540 B | 18,051,906 B | 18,051,906 B |
| 논리 kernel DRAM | 62,311,756 / 62,224,926 B | 51,163,206 B | 51,106,682 B |
| kernel 절감 | 0 B | 11,148,550 B | 11,118,244 B |

경로 A는 기존 형식 스트리밍 복원을 전제로 계상했다. 압축본이 DRAM을 먼저 거치면 C7에서 36,103,812 B의 추가 write/read와 45,601,446 B의 확장·압축 영역 합이 생긴다. 경로 B에서는 양쪽 예산의 B0/C7에서 실제 packet byte offset, row payload 복원, 순차 schedule과 기존 decoded-cache 정책을 재생했다. 64/512 KiB의 miss는 169,598/169,087, cache hit은 80/591, eviction은 168,336/167,079였다. Cache 행동 지문과 각 예산의 oversized active edge 118개가 두 형식에서 일치했다. 해당 조건의 D2H와 readback은 각각 30,787,368 B다.

기존 B3 가정에서 별도 부과하지 않는 linked map을 miss마다 binary search로 읽으면 B0와 C7에 같은 **11,049,144 B(64 KiB)** 또는 **11,015,688 B(512 KiB)**가 추가된다. 64 KiB의 kernel 절감 절대량은 그대로이고, map 포함 기준 대비 절감률은 15.20%다. 이 가정은 row-size control plane 또는 map cache 구현을 확정하지 않는다. `patch_3_5`의 기타 경로는 보존·투영 ledger에 형식 바이트를 적용했다. 512 KiB의 baseline은 기존 투영 결과다. F23은 입력 바이트만 기록했다. [A/B 경계별 비용](boundaries.csv)

대표 접근 재생은 기존 reserve 1,600 B와 64/512 KiB 총예산을 유지했다. 하드웨어 산정은 83 B 내외 상태와 단일 beat 기준 I/O 동시 사용 100 B다. 기존 control 공유가 성립하지 않는 경우 독립 상태 96 B를 추가해 같은 총예산에서 cache/accumulator를 재배정하는 안을 명세했다. 대표 누적 peak는 재배정 후에도 들어가며 새 cache 분할의 실제 접근 재생과 RTL 자원 검증은 후속 과제다.

Phase 4에는 **B0, C1, C3, C7**을 우선 가져가고 C2/C4~C6은 개별 기여의 대조군으로 유지한다. 나머지 개발 패치, 두 경로의 실제 주소·정렬 가정, host 준비 시간과 별도 reserve의 cache 효과를 검증한 뒤 형식을 고른다. X2는 Phase 2의 `patch_5_5` 근거를 보존했다. 보류 패치, 전체 FPGA 스트리밍·backpressure, 물리 DRAM 트랜잭션과 throughput, F23 kernel, 4 B cache는 이 단계에서 미검증이다. F18/F23은 팀 합의 전 후보다.
