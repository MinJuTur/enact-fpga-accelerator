# 개발 환경 및 ENACT 데이터

2026-11-28 사용자 로컬 터미널 로그 기준. 초기 환경 및 데이터 확인 기록과 후속 로컬 재현 검증 환경을 구분한다.

## 초기 분석 환경

- OS: Windows, PowerShell
- IDE: PyCharm 사용 예정 (IDE 인터프리터 설정 여부는 미확인)
- Python 3.14.3, 프로젝트 내부 .venv
- NumPy 2.5.5 / SciPy 1.18.1 / pandas 3.1.1 / psutil 7.2.2
- 설치된 간접 의존성: python-dateutil 4.0.0, tzdata 2026.6
- 초기 확인 시 가상환경 재생성 및 네 패키지 import 성공. 당시 데이터 로딩 및 실험은 미검증이었으며, 후속 검증 상태는 아래에 기록한다. ENACT 전체 실행 및 HLS는 미검증이다.
- 기존 가상환경에 CPython 3.13용 NumPy 바이너리와 3.14 인터프리터가 섞여 import 실패했으나, .venv 삭제 후 재생성 및 --no-cache-dir 재설치로 해결했다. 정확한 혼합 원인은 미확인.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -c "import sys, numpy, scipy, pandas, psutil; print(sys.executable); print('Environment OK')"
```

requirements.txt는 초기 분석용 비고정 의존성 목록이다. 위 설치 버전은 관측값이며 다른 기기에서의 동일 버전 설치나 ENACT 호환성을 보장하지 않는다.

## 후속 로컬 재현 검증 환경 (2026-11-28)

- Windows-11-10.0.26200-SP0, PowerShell, 프로젝트 .venv, Python 3.14.3.
- NumPy 2.5.5, SciPy 1.18.1, pandas 3.1.1, Shapely 2.2.0 (실험 JSON 로그 기준).
- h5py 3.16.0 및 Shapely 2.2.0 설치 성공 (pip 로그 기준). h5py를 사용하는 H5 재추출은 이번 재현에 포함되지 않았다.
- 기존 ENACT_sample의 patch_3_2 CSV 4개와 CSR NPZ를 재사용했다. 개인 절대 경로는 기록하지 않는다.
- EXP-001~005 실행 성공 및 기존 Linux 결과와 주요 수치 일치. 검증 대상 커밋: `755a2db59cc9593ec56af19ab0e3d600ec40ea1a`.
- CPU/RAM, 스레드 수 및 실행시간은 미기록. 다른 패치, 실제 원본 H5 추출, ENACT 전체 실행 및 FPGA/HLS는 이번 검증 범위 밖이다.

[상세 검증 기록](../experiments/reproduction.md)

## 로컬 데이터 구조

사용자 제공 tree 및 PowerShell 파일 목록에서 아래 구조를 확인했다. 원본 조직 이미지 파일 하나가 11,098,424,743 bytes이므로 압축 해제된 데이터는 적어도 이보다 크다. 전체 합계는 미측정이다. 주요 네 개 패치 폴더에는 각각 파일 42개가 있다. 전체 파일명 집합의 일치 여부 및 CSV 스키마는 아직 미확인이다.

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

위 트리는 핵심 폴더만 발췌했다. 연구 범위는 weighted_by_area 집계이며 다른 방식 및 downstream 결과는 필요한 경우에만 활용한다. input_files는 원본 입력 후보, bins_gdf/cells_gdf는 공간 geometry 후보, weighted_by_area/bin_to_cell_assign과 cell_ix_lookup은 기준 결과 및 인덱스 매핑 후보이다. 파일 내용을 확인한 뒤 역할을 확정한다.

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

실험 시작 시 patch_3_2의 네 파일 존재 여부와 전체 패치명 집합 일치 여부를 검사한다. H5 내부 희소 행렬 구조와 CSV 헤더, geometry 표현, bin/cell/gene ID 및 좌표계를 실제로 확인한 다음 로더를 작성한다. 원본 이미지 전체를 로딩하거나 segmentation을 다시 실행하는 것은 집계 커널 실험에는 우선 불필요할 것으로 판단하나, 전체 ENACT 파이프라인 프로파일링 범위는 별도로 결정한다. H5 및 Parquet용 의존성은 데이터 스키마 확인과 Python 호환성 확인 후 추가한다. 패치 파일 크기만으로 공유 bin 비율이나 계산량을 확정하지 않는다.

## 데이터 경로 규칙

원본 데이터는 저장소 외부에 그대로 유지한다. 각 실행 스크립트는 명시적 데이터 루트 경로를 받도록 설계한다. 공통 루트 후보는 public_data/human_colorectal 디렉터리다. 개인 사용자명, 절대 경로, 원본 데이터는 커밋하지 않는다. 공백이 포함된 Windows 경로는 따옴표로 감싼다.

## 실험 시작 전 확인

- 전체 패치 파일명 집합 일치 및 patch_3_2 존재 여부
- H5/CSV/Parquet 스키마, ID 매핑, geometry 및 설정 파일 내용 확인
- 실제 파일 형식 및 ENACT 버전/실행 환경 확인
- 기존 EXP-001~005의 입력·결과 재현: patch_3_2 Linux/Windows 완료, 다른 패치 검증 및 공동 기록 대조는 남아 있음

공식 실험 기록은 구글 드라이브 공동 실험 기록을 기준으로 한다.
