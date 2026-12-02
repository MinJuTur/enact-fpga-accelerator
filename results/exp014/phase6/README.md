# EXP-014 Phase 6 — 최종 감사 및 재현성

Phase 5의 기준 커밋은 `981692040211ac56a1ac1abf47e60e0eb0b917f4`다. EXP-013의 병합 커밋에서 시작한 Phase 1~5 직접 부모 관계와 변경 파일을 감사했다. 최종 설계는 B3 Ordered direct Cell-cached, C3, 압축 상태로 DRAM에 저장하는 경로 B, M1 독립 decoder state 96 B와 decoded 6 B X cache다. C7은 고정 비교 대안이다. F18/I11과 F23/I11은 팀 합의 전 후보다. [감사 결과와 커밋 이력](audit.json)

## 전체 근거

| 고유 조건 집계 | 개발 Phase 4 | 보류 Phase 5 | 합계 |
| --- | ---: | ---: | ---: |
| 실제 입력 패킷 | 64 | 30 | **94** |
| 복원 패킷 기반 직접 F18 CSR | 8 | 15 | **23** |
| 실제 관측 접근 trace | 16 | 20 | **36** |
| 경로 B trace 재계상 | 64 | 60 | **124** |
| 전체 value 모델 신규 실행 | 11 | 15 | **26** |
| 전체 value 모델 보존본 재사용 | 5 | 5 | **10** |

통합 manifest는 **547행**이다. Phase 1~3의 45행은 `historical_*`로 보존하고 위 합계에서 제외했다. Phase 3 패킷 32개의 해시는 Phase 4에서 모두 일치했다. 각 메모리 예산에서 같은 packet SHA를 참조한다. 패킷 실행, 전체 모델 실행·재사용, B 경로 재계상, A1/A2 가정 기반 비용과 F18 canonical 동일성 추론을 각각 기록했다. Phase 6 대표 재현도 위 합계와 분리했다. [조건 manifest](condition-manifest.csv)

고정 프로토콜 Git blob `33cfc842c1bbb5dd4702a27c9917eb08b5c14c70`과 SHA-256 `eaf357d086e70f4e771214b2e399248e3413ff72fed657b62cdcfbac78c85607`, Phase 4 개발 근거 12개와 EXP-013/011 의존 파일 61개를 대조했다. Phase 5에 기록된 패치와 조건 격자는 프로토콜과 일치했고 개발 패치와 겹치지 않았다. Phase 5의 시점과 사용 범위는 커밋 및 보존 실행 증거에서 확인됐다. 기록 밖의 로컬 실행 여부는 확인할 수 없다.

실행 당시 소스 기록 190행은 각 Phase의 소스 커밋과 대조했다. 10행의 원래 SHA는 CRLF로 재현됐다. 현행 파일과 LF 내용이 다른 세 기록은 Phase 2의 `wire.py`, Phase 3의 `wire.py`와 `compressed.py`다. 이들은 Phase 4에서 변경됐으며 원래 phase blob과 별도로 일치한다. 격리 체크아웃의 프로토콜 SHA 차이 역시 원래 blob을 CRLF로 변환해 정확히 재현했다. [소스 해시 및 차이](source-audit.csv)

## 정확성·형식·계상

9패치에서 원래 실행이 기록한 H5·네 CSV 지문을 EXP-011에 대조했다. Assignment C, Full 18,085 features, bin/cell/feature identity와 B3 permutation/last 해시는 원래 source audit에 연결된다. Serializer의 검증은 linked map, 단조 pointer, 정렬된 gene 및 count, 순서와 q/flag를 별도로 검사한다. 독립 q는 FP64 정수비에서 nearest-even으로 산출한다. CSR oracle은 원래 workload에서 직접 값을 계산하고, 피검증 집계는 복원 packet에서만 읽는다. 두 경로는 포화와 canonical CSR 규칙을 의도적으로 공유하며 같은 serializer나 packed q를 oracle에 공급하지 않는다. 입력 선택과 Assignment C를 공유하므로 이 감사가 교차 면적 알고리즘의 독립 재검증까지 제공하는 범위는 제한된다.

C3는 little-endian 64 B header, u32 map, u32 entry offset, u16 gene/u16 count의 4 B X entry와 12 B S0 edge다. Packed padding은 0이다. 각 packet의 section offset·길이·전체 크기를 검산했다. 개발 64개는 Phase 2 예측과 모두 0 B 차이였다. 보류 30개 round trip 및 CSR 직접 집계 15개가 통과했고 fallback·누락·중복은 0건이다. Gene과 pointer 폭의 fallback은 독립적이며 넓힌 뒤 주소 곱·합의 u64 범위를 검사한다. 패킷의 무손실 범위는 양자화된 q·flag와 X·기여다. 원래 FP64 값 및 q=0의 출처는 source audit에서 구분한다. 구조 검사로 발견되지 않는 payload 손상은 source audit나 해시 대조가 필요하다.

전체 value ledger의 kernel 항목과 PCIe/DMA 경계를 검산했다. A1은 원래 형식 preload를 기록한다. A2는 압축본 write/read를 각각 한 번 추가한다. B에서 X payload와 pointer를 실제 field 폭 및 관측 miss trace로 재계상하고 schedule/header는 실제 패킷 섹션을 적용한다. D2H·readback은 F18 canonical CSR 비용이다. Map은 B0/후보에 동일한 miss-only sorted lookup 비용을 적용한 별도 민감도다. M0/M1의 cache·accumulator 분할과 peak, 단일 beat I/O bound를 대조했다. F23 결과에는 kernel/CSR 비용을 붙이지 않았다.

## 대표 재현과 격리 검증

- 개발 `patch_3_2`, F18, 64 KiB M1에서 전체 B3 value를 한 번 실행했다. B0/C3/C7의 패킷 해시와 직접 decoded CSR, 접근 trace, 경로 B 세부 ledger가 Phase 4 기록과 일치했다.
- 보류 `patch_6_0`은 Phase 5 커밋의 격리 Git 체크아웃에서 기존 Phase 5 러너로 재현했다. 패킷·traffic·alignment·validation 파일 4개가 원래 raw와 byte-identical이었다. 타이밍과 실행 환경 메타데이터는 실행별 관측값이다.
- 같은 격리 체크아웃의 테스트는 63개 통과했다. 첫 시도에서 기존 테스트가 비어 있는 `results/tmp` 디렉터리를 요구해 오류 1건이 발생했고, 디렉터리 생성 후 재실행했다. 기존 AnnData fixture의 중복 관측 이름 경고 2개가 있었다.
- 원본 데이터 없이 동일 커밋에 Phase 6 감사 코드 세 파일만 복사하고 증거 ZIP을 읽었다. 547행 manifest는 byte-identical이었고, 190개 소스 기록이 checkout reconciliation 표기 외에 일치했다. 감사 JSON의 차이는 검증된 프로토콜 LF/CRLF 작업 트리 SHA와 Phase 2 전체 로컬 histogram의 존재 여부였다.

직접 로컬 clone은 Windows 소유권 검사에서 실패해 로컬 Git bundle로 격리 체크아웃을 구성했다. 검증 대상 커밋과 내용은 같았으며 공유 저장소의 Git 설정은 변경하지 않았다. [증거 ZIP](evidence.zip) · [ZIP 및 62개 member 해시](evidence-manifest.json)

증거 ZIP에는 소형 CSV/JSON 62개를 기존 바이트로 보존했다. ENACT 원본, 실제 packet binary, 대형 ordinal histogram, 가상환경은 로컬 또는 입력 경로에 유지한다. Packet binary는 기존 단계에서 메모리에서 생성 후 해시를 남겼으며, 대표 조건에서 재생성했다. Phase 2 전체 histogram은 원래 workspace에서 SHA를 검증했고 격리 오프라인 감사에는 커밋된 compact 요약을 사용했다.

`evidence.zip`은 검토한 소형 감사 근거만 포함한다. 오프라인 검증에는 이 ZIP과 옆의 manifest가 함께 필요하다.

[Phase 6-B 보완](supplement/README.md)에 추가 대표 재현, host 시간 경계, 9패치 통합 집계와 최종 체크아웃 재현 절차가 있다.

## 재현 명령

Windows Python 3.11.9 환경을 `$python`에 지정한다. 다음 명령은 읽기 전용 원본을 사용하며 매 실행의 출력 경로를 새로 지정한다.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
New-Item -ItemType Directory -Force -Path results/tmp | Out-Null
$modules = Get-ChildItem experiments/exp012/test_*.py | ForEach-Object { "experiments.exp012.$($_.BaseName)" }
& $python -B -m unittest experiments.exp014.test_wire experiments.exp014.test_compressed experiments.exp013.test_phase4 experiments.exp013.test_grouping $modules experiments.exp011.test_workload experiments.exp010.test_assignment
& $python -B -m experiments.exp014.phase6 --archive results/exp014/phase6/evidence.zip --output results/tmp/exp014-phase6-audit-new
& $python -B -m experiments.exp014.phase6_replay --data-root $dataRoot --output results/tmp/exp014-phase6-dev-new
& $python -B -m experiments.exp014.phase5 --data-root $dataRoot --output results/tmp/exp014-phase6-held-new --patch patch_6_0
```

마지막 두 명령은 ENACT 원본 루트 `$dataRoot`가 필요하다. 증거 ZIP 감사에는 원본 루트가 필요 없다. 새 output의 시간과 따로 기록된 작업 트리 상태를 원본 해시에 덮어쓰지 않는다.

## 논문·발표 및 EXP-015에 전달할 범위

보류 C3의 실제 H2D 절감은 29.64~32.14%, 경로 B/M1의 legacy 주소 가정 논리 kernel 절감은 64 KiB 16.10~16.69%, 512 KiB 15.96~16.62%다. Miss-only map 모델을 적용하면 13.18~15.62%다. 단일 ingress beat 모델의 용량 근거, 실제 인코딩과 host 준비 시간, H2D/preload/kernel/readback/D2H를 분리해 사용한다. C7의 Python encode 및 조건부 손익분기는 하드웨어 시간으로 환산하지 않는다. 보류는 동일 인간 대장암 조직 안에서의 평가다. 실제 FPGA 처리량·에너지, arbitration, 물리 DRAM 트랜잭션 및 F23 kernel은 미검증이다. [개발 결과](../phase4/README.md) · [보류 결과](../phase5/README.md)
