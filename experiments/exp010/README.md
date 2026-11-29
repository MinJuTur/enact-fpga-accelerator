# EXP-010: ENACT 단계별 병목 분석 및 최적화 CPU 비교군 확립

상태: 설계 명세 작성, 환경 및 구현/측정 미검증 (2026-11-29). 이 문서는 실행 지시서이며 결과가 아니다.
상위 계획: [실험 계획](../../docs/experiment-plan.md), [공통 지침](../../AGENTS.md), [재현 안내](../reproduction.md).

## 1. 목적과 가설

ENACT weighted-by-area의 patch 단위 집계에서 어느 단계가 시간·메모리를 소비하는지 측정한다. 원본의 불필요한 unique bin 면적 계산 및 edge별 AnnData 확장/가중 곱셈/셀별 누적의 비용을 확인하고, FPGA와 비교할 강한 CPU 기준을 확보한다. FPGA로 옮길 집계 비용이 작다면 가속 범위 및 기대 이득을 제한한다. 본 실험은 segmentation, HVG 선정, cell annotation 등 전체 ENACT가 아닌 이미 생성된 geometry와 동일 count 입력에서의 assignment 벤치마크다.

## 2. 원본 근거 및 비교군

Upstream ENACT commit 5cf6f2a3612589cecdfabaafd682005c5166f8f1:
- [pipeline.py](https://github.com/Sanofi-Public/enact-pipeline/blob/5cf6f2a3612589cecdfabaafd682005c5166f8f1/src/enact/pipeline.py): convert_adata_to_cell_by_gene (733–771), assign_bins_to_cells (792–960).
- [weight_by_area.py](https://github.com/Sanofi-Public/enact-pipeline/blob/5cf6f2a3612589cecdfabaafd682005c5166f8f1/src/enact/assignment_methods/weight_by_area.py): 면적 계산 및 sparse multiply.
- [requirements.txt](https://github.com/Sanofi-Public/enact-pipeline/blob/5cf6f2a3612589cecdfabaafd682005c5166f8f1/requirements.txt): shapely 2.0.5, geopandas 1.0.1, anndata 0.10.8 등. 공식 Makefile은 Python 3.10.

A (ENACT reference path): 원본 assignment 연산 순서를 유지한 독립 patch benchmark adapter. CSV/WKT 로드, GeoPandas left sjoin(intersects), 미연결 제거, unique 판별, expanded AnnData 및 filtered AnnData 복사/원본 join 복사, 모든 연결의 row-wise intersection area, 첫 연결 bin 면적 기준 나눗셈 및 unique=1 덮어쓰기, sparse broadcast multiply, groupby(id) 및 LIL 행별 sum→CSR, 출력 변환/저장. 원본의 불필요한 복사도 유지한다. 패치 count 준비 및 출력 ID 정렬 등의 공통 adapter 변경은 별도로 기록한다. 원본 전체 CLI 실행이라고 부르지 않는다. 원본 코드를 가져올 경우 라이선스와 출처를 확인한다.

B (ENACT area-skip): A에서 unique bin에 대한 intersection 면적 계산만 생략하고 weight=1을 직접 설정한다. 공유 bin에 대해 동일 row-wise 계산/분모, 나머지 로직과 자료형/출력은 A와 동일하다. B에서 벡터화나 AnnData 복사 제거를 동시에 하지 않는다.

C (SciPy W@X): EXP-002 기반. vectorized Shapely WKT/STRtree intersects, degree 및 unique 판별, 공유 bin 면적 계산(동일 분모 규칙 검증), COO→CSR W 생성, Y=(W@X).tocsr(), zero 제거. 불필요한 expanded AnnData 없이 직접 집계. 기존 src/enact_data.py의 load_patch는 여러 단계와 기준 결과 검증까지 함께 수행하므로 통째로 타이밍하지 않는다. 필요 시 호환 가능한 helper를 분리하고 기존 EXP-002 회귀를 확인한다. A→B는 area-skip 단독 효과, B→C는 복합 최적화 효과이며 SpMM만의 인과 효과라고 주장하지 않는다.

## 3. 단계 0: 로컬 환경 설정 (현재 첫 작업)

- git status/branch/HEAD와 remote 확인. 이 명세는 origin/exp/010-profiling에 위치한다. 로컬 동일 이름 브랜치가 있으면 분기 및 변경 확인 후 fast-forward만 허용. 없으면 remote tracking branch로 전환한다. main 직접 변경 금지.
- 기존 프로젝트 .venv(Python 3.14.3) 보존. 2026-11-29 터미널에서 Python 3.11은 py -0p에 표시되나 실행 실패, LOCALAPPDATA 아래 python.exe Test-Path=False. 한글 경로 문제인지 설치 누락인지 단정하지 않는다. Get-Command, py -0p, 실제 파일 존재 및 실행 가능 여부를 진단한다. Python 3.13도 설치 목록에 있으나 호환성 미검증.
- 공식 Python 3.10 또는 호환성이 확인된 3.11 별도 환경을 우선 검토. 필요 시 공식 설치 경로/방법 및 변경 영향을 제시하고 사용자 승인 후 설치한다. 후보 가상환경은 저장소 외부 C:/dev/venvs/enact-exp010. 기존 환경 삭제/레지스트리 변경 금지.
- 후보 고정 버전: numpy 1.26.4, scipy 1.13.1, pandas 2.2.2, shapely 2.0.5, geopandas 1.0.1, anndata 0.10.8, h5py 3.11.0, psutil 7.2.2. upstream 전체 lock이 아닌 제안이며 설치/import/pip check로 검증할 것. 변경 시 이유 기록. threadpoolctl 등 필요한 측정 의존성도 승인 후 추가. TensorFlow/StarDist/Scanpy는 이 adapter에 필요하지 않으면 설치하지 않는다. A/B/C 동일 환경 사용.
- CPU 사용자 확인: Intel Core i7-1360P, 12 cores / 16 logical processors, RAM 31.57 GiB. OS 및 실제 인터프리터, pip freeze(개인 경로 제거), GEOS 및 BLAS 설정을 확인.
- 환경 단계의 완료 조건: 독립 venv의 python.exe 실행, pip check, 모든 필요 라이브러리 import 성공, 버전 및 실행 명령 기록. 환경 오류가 남으면 본 실험 중단. **첫 Codex 작업은 환경 진단/구성까지만 진행하며 코드 구현은 사용자 승인 후 시작한다.**

## 4. 데이터 및 정확성 통제

- 시작 patch_3_2, human_colorectal 루트 또는 기존 ENACT_sample. 원본 H5에서 추출한 patch_3_2_raw_counts.npz 사용. 필요 시 기존 python -m src.extract_counts --data-root ... --patch patch_3_2 --output ... 재사용. H5→NPZ 추출은 공통 사전 처리이며 별도 기록(assignment 타이밍 제외).
- 먼저 paper reference의 1089 gene 집합을 사용하고 성공 후 full 18085 feature stress test를 별도 수행한다. 전체 feature에는 중복 gene symbol 3종이 있으므로 위치 기준 유지; upstream 출력의 중복 열 제거와 다른 조건은 명시하고 동일 feature output에 맞춘 별도 비교만 한다. full feature에 1089 reference 전체 일치를 주장하지 않는다.
- barcode/cell ID/feature index를 정렬·대조, 동일 X (CSR float64, duplicates 합산, explicit zero 제거), geometry, 연결 집합, dtype, 출력 순서 및 형식을 사용한다. lookup 및 reference를 검증용으로만 사용하고 결과를 계산하기 위한 정답 입력으로 사용하지 않는다(공통 gene 목록/ID 매핑은 허용). A/B/C 연결 집합 및 per-cell unique/shared counts, weight 일치 확인.
- upstream은 첫 연결 bin 면적을 모든 shared weight의 분모로 사용하지만 기존 EXP-002는 각 bin 면적을 사용한다. 면적 양수/유한 여부 및 동일 면적 여부(편차와 허용 기준 명시), 실제 weight 차이를 확인한다. 다르면 A/B/C 비교에는 동일한 upstream 규칙을 유지하고 EXP-002 규칙은 별도 변형으로 검증하며 차이 원인을 보고한다. 기준 불일치를 숨기거나 강제로 수정하지 않는다. 면적 0인 접촉 edge는 원본 규칙에 맞게 보존한다. empty patch/invalid polygon/duplicate ID 등은 명시적으로 처리한다.
- 정렬 후 float64 절대 오차 atol=1e-7, rtol=0을 기본 통과 기준으로 설정(기존 EXP-002와 동일). nonfinite, shape, ID/feature, max abs error, errors above atol, nnz(수치 허용 오차와 exact zero 차이 구분), total sum 확인. A/B/C 상호 비교 및 1089 reference 비교 모두 통과해야 성능 비교 가능. full feature는 A/B/C 및 독립 검산 기준으로 검증. 전체 dense 변환 시 메모리 예산 확인(11840×18085 float64 약 1.6 GiB, 복사 추가). 필요 시 행 단위 검증, OOM 방지, 실패 기록. 원본 파일 수정 금지.

## 5. 측정 설계

- 단계별 perf_counter_ns wall time: geometry/count load 및 공통 feature 준비, WKT decode, spatial join/edge 구축 및 unique 판별, AnnData expansion/복사(A/B), area+weight, sparse multiply(A/B), groupby accumulation(A/B), W build(C), W@X(C), output alignment/dense conversion, CSV 저장(동일 저장 형식과 index/feature/cell lookup 범위). 실제 upstream cell lookup 저장까지 포함하면 A/B/C 동일 의미의 lookup을 생성하고 별도 timing; 구현하지 않으면 모든 군에서 제외하고 assignment+gene-output 범위라고 명시한다. N/A와 0초를 구별한다. 중복 측정 없이 stage 합계와 total 차이를 확인한다.
- 집계 커널 시간은 이미 계산된 동일 X, edge/weight에서 시작하여 A/B expansion/필요 복사+multiply+sum, C W build+W@X를 포함하는 비교를 주 지표로 한다. 미리 준비된 W@X 단독 시간은 별도 지표로 표시한다. 전체 patch assignment 시간은 공통 NPZ 입력/geometry 로드부터 동일 출력 완료까지(검증/로그/실험 orchestration 제외); output 제외 시간도 기록한다. kernel 비중과 speedup의 분모/범위를 명확히 한다.
- 각 군·patch·gene mode별 독립 프로세스 실행(동일 warmup/cache 정책). warmup 1회 이상, 측정 최소 3회 권장 5회. 워밍업 제외, 반복별 기록 및 median/min/max; 가능하면 IQR. 실행 순서 교차/고정 seed로 섞기, 실패/재실행 정책 사전 명시. benchmark worker에 스레드 제한(OMP_NUM_THREADS, OPENBLAS_NUM_THREADS, MKL_NUM_THREADS 등 import 전 설정) 기본 1, 실제 threadpool 설정 확인. 최적 CPU 다중 스레드 조건 추가 시 별도 표시. 전원 상태/다른 작업/캐시 영향 통제 및 기록.
- peak RSS: worker process peak working set(Windows 지원 확인) 또는 parent sampler(psutil, 간격 예 10 ms)로 worker 전체 peak와 시작 RSS 기록. sampler 사용 시 관측 peak이며 실제 peak 하한임을 명시; 단계별 peak는 동일 정의, sampling 간격과 오버헤드 기록. Python tracemalloc만으로 native sparse memory를 대표하지 않는다.
- 원본 output cache skip 동작을 제거하고 반복마다 별도 로컬 output 경로 사용. 동일 디스크/저장 방식. OS cache를 강제 삭제하지 않고 정책 기록.
- 검증용 reference 로딩, 비교, graph 생성은 타이밍 외부. 최초 synthetic test → patch_3_2 1089 정확성 검증 → 반복 측정 → full feature(메모리 허용 시) → EXP-011 연계 추가 patch 검증. 추가 patch는 workload 근거로 선택하고 held-out 구분; 아직 선정되지 않았으며 파일 크기만으로 대표성 주장 금지.

## 6. 구현·산출물 및 검토

제안 구조(구현 시 기존 규칙에 맞춰 확정):
- experiments/exp010/run.py: CLI/orchestrator, 방법·patch·gene mode·warmup·repeats·output-root 옵션, 독립 worker.
- experiments/exp010/ 내 adapter/worker/test 파일 및 실험 전용 의존성 목록(검증 후 확정); 필요 시 src/ helper의 최소 변경.
- 기존 EXP-002 실행 및 synthetic fixture 회귀 검증. 합성 데이터 결과는 실제 patch 결과와 구분.
- results/exp010/ 아래 소형 timing_runs.csv (method, patch, gene_mode, run_id, stage, elapsed_s, RSS 정의에 따른 필드), summary.csv (median/min/max, n, speedup, kernel/assignment), validation.json (정확성·edge·weight·feature), metadata.json (환경·버전·SHA·입력 fingerprint·조건), 단계별 시간/메모리 그래프, README 또는 report.md(실행 명령 및 해석). 구현 시 schema를 문서화. 전체 cell×gene CSV와 intermediate는 별도 로컬 경로에 저장하고 커밋 금지.
- 구현/측정 이후 이 문서의 실행 예시와 실제 검증 범위를 갱신한다. 실제로 실행한 명령만 성공으로 기록.
- 분석: A→B area 이득, B→C 복합 이득, C 기준 kernel 비중과 메모리, Amdahl 상한 1/(1-f) (동일 범위, 전송 오버헤드 없는 이상적 상한). EXP-015는 실제 C CPU 시간과 별도 전송/FPGA 모델을 사용. CPU 측정치를 FPGA 실측으로 표현하지 않는다. 결과가 예상과 다르면 그대로 보고.
- 완료 기준: 동일 입력/출력 조건 및 정확성 확인, 반복별 측정/환경/코드 SHA 및 실행 명령 재현 가능, 병목 및 한계 분석. 추가 patch/full feature 미실행이면 범위를 명확히 표시하고 전체 검증 완료라고 주장하지 않는다. 승인 후 branch commit/push, ChatGPT 검토 및 공동 기록 반영. main 병합은 별도 승인.

## 7. 현재 인수인계

첫 작업은 단계 0이다. 환경 확인 및 설치 방안을 사용자에게 제시하고 승인 범위에서 실행한다. 기존 .venv 및 데이터 보존. 환경 검증 결과, 정확한 실행 명령, 변경 사항/실패 원인, 다음 단계 권고를 보고하고 중단한다. 실험 코드와 측정 결과는 아직 없다.
