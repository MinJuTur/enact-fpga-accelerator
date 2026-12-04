# 개발 환경 및 ENACT 데이터

2026-12-04 상태 갱신. 아래 환경 및 데이터 감사의 원래 근거는 EXP-010/011이며 2026-11-28 초기 환경 및 파일 목록은 이력으로 보존한다. EXP-012~015는 동일 Windows Python 3.11.9 환경을 재사용해 최종 감사 및 main 병합을 완료했다. [EXP-014 재현 안내](../results/exp014/reproducibility/README.md) · [EXP-015 최종 재현](../results/exp015/final/handoff.md).

## 현재 검증 환경 (EXP-010/011)

- Windows x64, Python 3.11.9 전용 가상환경, Intel Core i7-1360P, RAM 31.57 GiB. 기존 EXP-001~005용 Python 3.14.3 `.venv`는 보존한다.
- 직접 의존성: NumPy 1.26.4, SciPy 1.13.1, pandas 2.2.2, Shapely 2.0.5, GeoPandas 1.0.1, AnnData 0.10.8, h5py 3.11.0, psutil 7.2.2, threadpoolctl 3.6.0. [고정 목록](../experiments/exp010/requirements.txt). GEOS 3.11.4 (EXP-010 기록).
- EXP-010: BLAS 1스레드, patch_3_2 성능 측정 및 patch_4_0 정확성 검증. EXP-011: threadpool limit=1, 42개 패치 분석. [EXP-010 환경](../results/exp010/full/metadata.json), [EXP-011 환경](../results/exp011/all/metadata.json).
- 최종 재현성 검증: [EXP-010](../results/exp010/reproducibility/README.md), [EXP-011](../results/exp011/reproducibility/README.md). 실제 데이터 성능/전체 42패치 재실행을 각각 수행한 것은 아니다. EXP-012~015는 동일 Python 3.11.9 환경을 재사용했다. EXP-015는 CPU/Host 실측 및 1/2/4 spawn worker 배치(각 BLAS 1스레드), 개발 4·보류 5패치의 조건부 FPGA 모델을 평가했다. 병합 커밋의 원본 없는 clean checkout에서 회귀 108/108 및 보존 근거 기반 재현을 확인했다. [최종 요약](../results/exp015/final/summary.md). 후속 실행 전 버전/경로를 다시 확인한다. 전체 ENACT CLI, HLS/FPGA 실행은 미검증.

## 최신 데이터 감사 (EXP-011)

- `public_data/human_colorectal`의 네 CSV 폴더 파일 집합 일치, 각각 42개, 총 168개. 원본 H5 및 모든 CSV SHA-256 확인 완료.
- H5는 10x 희소 형식, feature×barcode 18,085×8,731,400, 저장 원소 250,543,220개. 원본 count int32, indices int64. Canonical count 최대 439로 u16 후보가 필요하며 u8 단독 저장은 불가.
- 패치 간 bin/cell ID 중복 0. Geometry cell 320,887개 중 기준 출력/lookup 317,101개; 차이 3,786개는 미연결 셀이다. Reference 1,089개 gene 및 full 18,085 feature를 구분하며 중복 gene symbol 3종은 원본 feature 위치로 유지한다.
- [입력 manifest](../results/exp011/all/patch_manifest.csv), [경계 감사](../results/exp011/all/boundary_audit.json), [전체 결과](../results/exp011/README.md). 같은 조직의 패치이며 여러 환자/조직 검증은 아니다.

## 초기 분석 환경 (2026-11-28 이력)

- OS: Windows, PowerShell
- IDE: PyCharm 사용 예정 (IDE 인터프리터 설정 여부는 미확인)
- Python 3.14.3, 프로젝트 내부 .venv
- NumPy 2.5.5 / SciPy 1.18.1 / pandas 3.1.1 / psutil 7.2.2
- 설치된 간접 의존성: python-dateutil 4.0.0, tzdata 2026.6
- 가상환경 재생성 및 네 패키지 import 성공. ENACT 및 HLS 실행, 데이터 로딩, 실제 실험은 미검증.
- 기존 가상환경에 CPython 3.13용 NumPy 바이너리와 3.14 인터프리터가 섞여 import 실패했으나, .venv 삭제 후 재생성 및 --no-cache-dir 재설치로 해결했다. 정확한 혼합 원인은 미확인.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -c "import sys, numpy, scipy, pandas, psutil; print(sys.executable); print('Environment OK')"
```

requirements.txt는 초기 분석용 비고정 의존성 목록이다. 위 설치 버전은 관측값이며 다른 기기에서의 동일 버전 설치나 ENACT 호환성을 보장하지 않는다.

## 로컬 데이터 구조 (초기 목록 및 현재 역할)

사용자 제공 tree 및 PowerShell 파일 목록에서 아래 구조를 확인했다. 원본 조직 이미지 파일 하나가 11,098,424,743 bytes이므로 압축 해제된 데이터는 적어도 이보다 크다. 전체 합계는 미측정이다. 주요 네 개 패치 폴더에는 각각 파일 42개가 있으며 EXP-011에서 파일 집합과 연구에 필요한 스키마를 확인했다.

```text
ENACT_supporting_files/
  ENACT_supporting_files/
    public_data/
      human_colorectal/
        config_files/
        input_files/
        paper_results/
          chunks/
            bins_gdf/
            cells_gdf/
            naive/
            weighted_by_area/
              bin_to_cell_assign/
              cell_ix_lookup/
              cellassign_results/
              celltypist_results/
              sargent_results/
            weighted_by_cluster/
            weighted_by_gene/
          eval_plots/
```

위 트리는 핵심 폴더만 발췌했다. 연구 범위는 weighted_by_area 집계이며 다른 방식 및 downstream 결과는 필요한 경우에만 활용한다. input_files의 H5는 원본 count 입력, bins_gdf/cells_gdf는 공간 geometry, weighted_by_area/bin_to_cell_assign과 cell_ix_lookup은 기준 결과 및 인덱스 매핑이다. EXP-010/011에서 해당 역할을 검증했다.

## 파일 목록 확인 결과

2026-11-28 사용자 로컬 파일 목록 기준. 바이트 단위는 PowerShell Length 값 그대로 기록한다.

| 폴더 / 파일 | 개수 또는 크기(bytes) |
| --- | ---: |
| config_files/ | 8 files |
| input_files/ | 3 files |
| filtered_feature_bc_matrix.h5 | 460412254 |
| tissue_positions.parquet | 169709102 |
| Visium_HD_Human_Colon_Cancer_tissue_image.btf | 11098424743 |
| paper_results/chunks/bins_gdf/ | 42 files |
| paper_results/chunks/cells_gdf/ | 42 files |
| paper_results/chunks/weighted_by_area/bin_to_cell_assign/ | 42 files |
| paper_results/chunks/weighted_by_area/cell_ix_lookup/ | 42 files |

각 패치 폴더의 첫 5개 파일은 patch_0_0.csv ~ patch_0_4.csv였다. 대표 파일 크기:

| 패치 | bins_gdf | cells_gdf | bin_to_cell_assign | cell_ix_lookup |
| --- | ---: | ---: | ---: | ---: |
| patch_0_0.csv | 627877 | 16430 | 64365 | 1178 |
| patch_0_1.csv | 77359018 | 12575264 | 43697250 | 862430 |
| patch_0_2.csv | 86866746 | 15568148 | 52664641 | 1016747 |
| patch_0_3.csv | 88857881 | 12321447 | 41172491 | 820195 |
| patch_0_4.csv | 84564886 | 10263192 | 34553155 | 660515 |

확인된 설정 파일 예: weighted_by_area-cellassign.yaml, weighted_by_area-celltypist.yaml, naive-cellassign.yaml, naive-celltypist.yaml, weighted_by_cluster-cellassign.yaml.

EXP-011에서 위 파일 집합과 H5/CSV 집계 입력 및 ID 매핑을 검증했다. 후속 실험은 기존 `src/extract_counts.py`의 CountSource 및 EXP-010/011 입력 로더를 재사용하고 fingerprint를 확인한다. 원본 이미지 재로딩 및 segmentation은 집계 실험 범위 밖이다. Parquet/이미지 전체 파이프라인 검증은 수행하지 않았다. Geometry 거리의 물리 단위 환산은 미검증이다. 패치 파일 크기만으로 공유 bin 비율이나 계산량을 확정하지 않는다.

## 데이터 경로 규칙

원본 데이터는 저장소 외부에 그대로 유지한다. 각 실행 스크립트는 명시적 데이터 루트 경로를 받도록 설계한다. 공통 루트는 public_data/human_colorectal 디렉터리다. 개인 사용자명, 절대 경로, 원본 데이터는 커밋하지 않는다. 공백이 포함된 Windows 경로는 따옴표로 감싼다.

## 실험 시작 전 확인

- 작업 브랜치, HEAD, 기존 로컬 변경 보존 및 Python 3.11.9 인터프리터/의존성 확인
- 입력 경로 및 기존 manifest/H5 fingerprint 대조, 변경 시 원인 확인
- 실험별 README의 데이터/정밀도/모델 가정과 검증 범위 확인
- EXP-012는 EXP-004/005의 legacy 회귀 및 EXP-011 개발 패치 재사용; 평가 패치는 튜닝 제외

공식 실험 기록은 구글 드라이브 공동 실험 기록을 기준으로 한다.
