# EXP-011: Multi-patch workload characterization and input reuse bound

상태: 명세 작성 완료, 구현 및 로컬 측정 미실행. 기반: EXP-010 병합 a291c036. 공식 기록은 공동 실험 기록. AGENTS.md 준수.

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
