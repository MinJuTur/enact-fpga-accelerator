# EXP-001–003 재현 안내

기존 채팅의 결과와 실험 명세에 맞춰 새로 작성한 코드이며 당시 실행 코드 원본은 아니다. 2026-11-28 첨부된 실제 인간 대장암 patch_3_2 CSV 및 NPZ로 세 실행 스크립트를 검증했다. 공동 실험 기록 시트는 연결 오류로 직접 대조하지 못했다. 사용자 Windows 환경 및 다른 패치는 미검증이다.

## 실행

저장소 루트에서 가상환경을 활성화한 뒤 PowerShell에서 실행한다.

~~~powershell
python -m pip install -r requirements.txt
$sample = "$HOME\Downloads\ENACT_sample"
python -m experiments.exp001.run --data-root "$sample"
python -m experiments.exp002.run --data-root "$sample"
python -m experiments.exp003.run --data-root "$sample"
~~~

샘플 폴더에는 bins_patch_3_2.csv, cells_patch_3_2.csv, area_lookup_patch_3_2.csv, area_assign_patch_3_2.csv, patch_3_2_raw_counts.npz가 필요하다. 데이터는 커밋하지 않는다. --output 옵션은 로컬 JSON 요약을 기록한다.

전체 압축 해제 데이터에서는 human_colorectal 폴더를 --data-root로 지정한다. NPZ가 별도 위치에 있다면 --counts-npz로 지정한다. NPZ를 새로 추출하는 방법(표준 10x H5, 실제 H5 미검증):

~~~powershell
$root = "D:\path\to\public_data\human_colorectal"
$npz = "$HOME\Downloads\ENACT_sample\patch_3_2_raw_counts.npz"
python -m src.extract_counts --data-root "$root" --patch patch_3_2 --output "$npz"
python -m experiments.exp001.run --data-root "$root" --counts-npz "$npz"
python -m experiments.exp002.run --data-root "$root" --counts-npz "$npz"
python -m experiments.exp003.run --data-root "$root" --counts-npz "$npz"
~~~

실제 경로로 바꿔 사용한다. 입력의 행/열 ID를 명시적으로 정렬하며, 누락·중복 barcode, 기준 유전자의 모호한 이름, geometry/lookup 불일치 시 중단한다. 원본 18,085개 feature에는 중복 gene symbol 3종이 있어 전체 열은 원본 위치로 유지하고 기준 1,089개 유전자만 이름으로 매핑한다. 단일 세포 bin의 가중치는 1, 공유 bin은 교차 면적 / bin 면적이다. 임의 정규화하지 않는다.

## 검증 결과 (실제 patch_3_2, 재작성 코드)

Linux Python 3.13.5, NumPy 2.3.5, SciPy 1.17.0, pandas 2.2.3, Shapely 2.1.2에서 실행했다. 스레드 수 미통제; 속도 측정 목적이 아니다. 난수 사용 없음.

| 실험 | 주요 결과 |
| --- | --- |
| EXP-001 | bin 300,206; cell 11,840; 연결 169,733; 공유 bin 16,560 (연결된 bin 중 10.8285%); 전체 유전자 집계 nnz 3,837,945, 희소성 98.2076%; 기준 유전자 집계 nnz 72,166, 희소성 99.4403% |
| EXP-002 | shape 11,840 × 1,089; 기준/재현 nnz 72,166; 최대 절대 오차 4.014566457044566e-13; atol 1e-7 초과 0 |
| EXP-003 | 기준 유전자 연결별 발현 연산 135,075; 단일 세포 bin 연산 107,462 (79.5573%); 정확히 weight=1인 연산 107,499; 전체 유전자 단일 세포 bin 연산 3,496,031 / 4,402,740 (79.4058%) |

단일 세포 bin 비율과 정확히 가중치 1인 연산의 비율은 구분한다. 일부 공유 bin도 가중치가 정확히 1이다. 이 수치는 연산 생략 기회이지 FPGA 성능이나 에너지 절감 실측이 아니다. EXP-002는 기준 유전자 부분집합의 float64 수치 재현만 검증한다. 원본 H5 추출기는 소형 합성 H5에서만 테스트했다. 기존 결과와 차이가 있다면 실행 로그와 환경을 남기고 원인을 확인한다.
