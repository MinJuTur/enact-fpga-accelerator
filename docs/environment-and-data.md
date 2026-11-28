# 개발 환경 및 ENACT 데이터

2026-11-28 사용자 로컬 터미널 로그 기준. 신규 실험 실행 결과가 아니라 개발 환경 확인 기록이다.

## 초기 분석 환경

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

## 로컬 데이터 구조

사용자가 보유한 ENACT supporting files는 약 7GB 이상으로 알려져 있다. 사용자 제공 tree 출력에서 아래 디렉터리 구조를 확인했다. 실제 파일명, 확장자, 크기, 패치 개수와 일치 여부는 아직 확인하지 않았다.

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

## 데이터 경로 규칙

원본 데이터는 저장소 외부에 그대로 유지한다. 각 실행 스크립트는 명시적 데이터 루트 경로를 받도록 설계한다. 공통 루트 후보는 public_data/human_colorectal 디렉터리다. 개인 사용자명, 절대 경로, 원본 데이터는 커밋하지 않는다. 공백이 포함된 Windows 경로는 따옴표로 감싼다.

## 실험 시작 전 확인

- config_files 및 input_files의 파일명·크기
- bins_gdf, cells_gdf, weighted_by_area/bin_to_cell_assign, cell_ix_lookup의 파일 수, 확장자, 대표 파일명 및 patch_3_2 존재 여부
- 실제 파일 형식 및 ENACT 버전/실행 환경 확인
- 기존 EXP-001~005의 입력·결과 재현 또는 차이 원인 기록

공식 실험 기록은 구글 드라이브 공동 실험 기록을 기준으로 한다.
