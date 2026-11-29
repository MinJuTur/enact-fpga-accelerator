# EXP-011: Multi-patch workload characterization and input reuse bound

상태: CLI 구현, 입력·경계 감사, 합성 테스트와 patch_3_2 회귀, 전체 42개 패치 reference/full 검증 및 EXP-013 후보 선정 완료. 결과는 검토 대기 중이다. 기반: EXP-010 병합 a291c036. 공식 기록은 공동 실험 기록. AGENTS.md 준수.

## 1. 목적
EXP-001/003을 동일 인간 대장암 조직의 전체 가용 패치로 확장한다. 공유 bin 및 발현량 분포가 메모리 제약 스케줄링(EXP-012/013)의 근거가 되는지 검증한다. EXP-010에서 최적화 CPU의 집계 비중이 매우 작았으므로 실제 재사용 여지와 출력 규모를 먼저 정량화한다. 다른 환자/조직에 대한 일반화, FPGA 실측, 압축/스케줄링 성능 검증은 범위 밖이다.

## 2. 환경 및 입력
- exp/011-workload에서 시작. git status/HEAD 확인 후 안전하게 동기화. EXP-010 Python 3.11.9 환경과 고정 의존성 재사용; 기존 환경 삭제/설치 변경 금지.
- human_colorectal 원본 H5, bins_gdf/cells_gdf/weighted_by_area/bin_to_cell_assign/cell_ix_lookup의 patch 목록 교집합·차집합 및 중복 확인. EXP-018의 42개 패치/317,101 세포/8,731,400 bin은 팀원 보고값으로만 대조하며 정의 차이 확인 전 강제 일치시키지 않는다.
- src/extract_counts.py, src/enact_data.py 및 EXP-010 C assignment/validation helper를 검토·재사용. H5의 feature ID와 위치 유지, duplicate gene symbol 보존. full 18,085 feature 주 분석, reference 1,089 별도 회귀/검증. 패치별 reference gene 목록 차이가 있으면 기록. 원본 읽기 전용, dense 전체 행렬 금지, 패치 순차 처리, 로컬 임시 NPZ/캐시 분리.
- geometry intersects, unique weight=1, shared intersection area/first connected bin area (EXP-010 upstream 규칙); 개별 bin 분모와 차이 확인. 0 면적 접촉 edge 보존. ID 정렬, finite/nonnegative, duplicate edge, 누락/미연결 셀 확인. reference와 lookup은 검증용. 기준에 없는 미연결 셀만 0행 허용. atol=1e-7, rtol=0, 오류 초과 0. 패치 경계의 bin/cell ID 중복과 좌표/geometry 일치 여부 감사; ID가 patch-local이면 global identity 확인 없이는 합치지 않음. patch 합계와 global unique 통계 구분.

## 3. 지표 정의
B 전체 bin, C geometry cell, G feature, E geometry 연결 집합, d_b=연결 세포 수, n_b=canonical CSR X 행의 nonzero count. W의 explicit zero 여부와 geometry edge를 분리.
- bin 연결률 count(d>0)/B, 공유 bin 비율 count(d>1)/count(d>0), 공유 edge 비율 sum(d for d>1)/|E|; 전체 bin 기준 비율도 별도 기록. d 분포(0/1/2/3+ 및 max), n 분포(전체/연결/공유), X nnz 및 density.
- contribution count M=sum(d_b*n_b); weight=0인 edge와 해당 contribution 수 별도 기록. 실제 float64 nonzero contribution 및 geometry stream count 구분. unity edge 비율 count(w==1)/|E|, unity contribution 비율 sum(n_b for unity edges)/M. exact unity 및 unique bypass 가능분 분리, near-unity tolerance가 필요하면 별도 지표.
- cell별 L_c=sum(n_b for incident edges), degree, output Y row nnz의 min/median/p90/p95/p99/max/mean 및 CV; 0 작업 셀 포함, empty 분모는 NA. Y=(W@X).tocsr() 후 explicit zero 제거, output density=nnz/(C*G). count 및 합계 보존 검산. patch_3_2 full 기존 169733 edge, 33363 shared edge, 4402740 contribution(팀원 보고), 3837945 output nnz를 정의 확인 후 대조.
- 재사용 이론: s_b=n_b*(gene index bytes+count bytes). 기본 payload 4B index+2B count (EXP-018의 u16 count 반영, 최종 포맷 확정 아님), 대안 4+4B 및 실제 CSR dtype 별도. connected bin payload once U=sum(s_b for d>0), edge replay R=sum(d_b*s_b), ideal saved R-U=sum((d_b-1)*s_b for d>0), saved/R 및 R/U. 헤더, W, output, partial, padding, DMA 제외임을 명시. 실제 cache/BRAM 절감이나 PCIe speedup으로 해석 금지.
- 공간 locality: 공유 bin에 연결된 셀 중심 간 Euclidean 거리(geometry 좌표 단위 명시), pair별 공유 bin 수 및 payload sum, 거리 quantiles와 공유 바이트 가중 분포; d>2에서 pair 중복 합은 전체 재사용 상한과 다르므로 별도. 대형 pair 자료는 로컬 전용.
- 출력 표현: dense float64/float32 및 sparse CSR 구조의 이론 바이트(실제 dtype/indptr 포함), output density. CSV 시간은 EXP-010 근거만 인용; 새 출력 시간 benchmark는 별도 실험.

## 4. 패치 선정 및 평가
patch_3_2로 개발, patch_4_0은 EXP-010에서 이미 정확성 검증에 사용된 known patch로 표시(완전 blind 아님). 전체 패치 특성만 계산한 뒤 공유 bin 비율과 M 또는 M/C의 저/중/고 strata를 고정된 quantile/순위 규칙으로 나누고 각 strata에서 개발/평가 후보를 분리. 동률은 patch ID 정렬, 결측/empty 별도. 작은 strata는 가능한 범위와 이유 기록. 후보 선정 기준/seed/patch 목록을 결과 보기 전(스케줄링 EXP-013 성능 결과 전) 동결. 특성 기반 선정이므로 완전히 미관측 데이터라는 주장 금지. 전체 패치 통계(합산 분자/분모 및 patch별 median/range 구별). 실패 패치는 누락하지 말고 reason/coverage 기록. 팀원 EXP-018은 이미 전체 패치를 사용했으므로 독립 조직 검증으로 표현하지 않는다.

## 5. 구현/검증 순서
1. 환경/파일 manifest, 스키마 및 경계 감사, 기존 helper 검토.
2. 손계산 synthetic (unconnected, shared d>2, zero edge, empty X row, unity, duplicate symbol)로 분모/작업량/재사용/거리 검산.
3. patch_3_2 reference/full 재현, EXP-002 회귀 및 EXP-010 C 기준 비교; 불일치 원인 해결 후 확대.
4. 전체 가용 패치 순차 처리, reference 정확성 확인(가능한 모든 패치), full sparse 통계 및 독립 직접 누적 표본 검산. 실패는 별도 기록하고 임의 보정 금지. 전체 dense CSV 생성 금지.
5. 선정 manifest 고정 및 결과 해석. EXP-012/013에 전달할 단위/포맷 가정 명시. 정밀도 C1~C4, F/I 재결정 및 PE 구현은 EXP-018/팀원 담당이며 수정 금지. F=18 제안과 F=23 대안은 아직 공동 합의 필요.

## 6. 산출물
experiments/exp011/ 내 CLI, 테스트, 실행 README 갱신. CLI는 --data-root, --patch(또는 all), --gene-mode, --output-root를 명시적으로 제공(실제 구현 옵션 문서화). results/exp011/에 소형 patch_manifest.csv, patch_metrics.csv, distributions.csv, selection.json, validation.json, metadata.json, summary.md 또는 README, 공유율/작업량/재사용/거리 그래프. 원본, NPZ, per-cell/bin 자료, 개인 경로는 커밋 금지. Git SHA, 입력 fingerprint, Python/package/CPU/RAM, 실행 명령, 실패와 범위, 단위 및 계산 공식 기록. 결과가 가설과 다르면 그대로 보고. 승인 후 branch commit/push; main 병합과 공동 기록 갱신은 ChatGPT에서 검토 후 수행.

완료 기준: manifest 및 coverage, synthetic/회귀, patch별 정확성/정의 대조, 재사용 산술 검산, 선정 규칙과 목록, 재현 가능한 요약이 모두 기록됨. 실제 미실행은 완료 처리하지 않는다.

## 7. 로컬 실행

저장소 루트에서 EXP-010 Python 3.11.9 가상환경의 실행 파일을 `$python`으로, supporting files의 `human_colorectal` 디렉터리를 `$dataRoot`로 지정한다. 출력은 데이터 루트 밖의 새 디렉터리에 기록한다.

```powershell
& $python -B -m experiments.exp011.run --data-root $dataRoot --audit-only --output-root results/tmp/exp011-input-audit
& $python -B -m unittest experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp011.run --data-root $dataRoot --patch patch_3_2 --gene-mode both --output-root results/tmp/exp011-patch_3_2-regression
```

입력 감사는 네 CSV 폴더의 파일 집합·헤더·SHA-256, patch별 bin·cell·lookup ID, lookup과 기준 CSV의 행 인덱스 집합을 확인한다. 패치 전체 bin ID를 H5 barcode 위치에 대조한다. 파일 간 중복 ID가 있으면 그 ID의 CSV 좌표와 WKT geometry를 비교한다. 감사 모드에서는 H5 count 값과 집계 결과를 계산하지 않는다.

`both`는 canonical count CSR과 EXP-010 C의 full float64 집계를 한 번 준비하고 기준 feature 열을 선택한다. `reference` 및 `full` 단독 모드도 제공한다. 기준 CSV는 256행씩 읽고 검증한다. 기준이 생략한 geometry 셀은 연결이 없을 때만 0행으로 처리한다. 전체 출력 검산은 개발 패치에서 모든 셀을 독립 직접 누적하고, 다른 패치에서는 geometry 행 순서에 균등 배치한 최대 64개 셀을 역방향 공간 조회와 직접 누적으로 검산한다.

전체 실행은 아래 명령을 사용한다.

```powershell
& $python -B -m experiments.exp011.run --data-root $dataRoot --patch all --gene-mode both --output-root results/tmp/exp011-all
```

선정은 유효한 full 결과의 공유 bin 비율과 `M/C`를 각각 오름차순 정렬한 뒤 패치 ID로 동률을 해소하고 순위를 3등분한다. 두 기준을 명세 순서로, 각 기준의 strata는 저·중·고 순서로 처리한다. 각 strata에서 기존 지정 후보를 우선 재사용한다. 신규 개발 후보는 가용 최하위 순위, 신규 평가 후보는 가용 최상위 순위를 선택한다. 이미 개발·평가에 지정된 패치는 서로 겹치지 않게 하고, 알려진 두 패치는 평가 후보에서 제외한다. 빈 패치, 결측, 후보 부족과 검증 실패는 산출물에 기록한다.

거리 단위는 원본 geometry 좌표 단위로 기록하고 물리 단위 환산은 보류한다. 거리는 polygon centroid 간 값이며 바이트 가중 quantile은 셀 쌍을 거리 순으로 정렬한 뒤 누적 payload가 해당 비율에 처음 도달하는 값이다. 일반 quantile은 선형 보간, CV는 모집단 표준편차를 평균으로 나눈 값이다. 분모가 0이면 CSV는 빈 값, JSON은 null로 기록한다.

[전체 결과와 EXP-013 후보](../../results/exp011/README.md)
