# EXP-001–005 재현 안내

기존 채팅의 결과와 실험 명세에 맞춰 새로 작성한 코드이며 당시 실행 코드 원본은 아니다. 2026-11-28 첨부된 실제 인간 대장암 patch_3_2 CSV 및 NPZ로 다섯 실행 스크립트를 검증했다. 공동 실험 기록 시트는 연결 오류로 직접 대조하지 못했다. 후속 Windows 로컬 재현 검증도 완료했다(아래 기록). 다른 패치는 미검증이다.

## 실행

저장소 루트에서 가상환경을 활성화한 뒤 PowerShell에서 실행한다.

~~~powershell
python -m pip install -r requirements.txt
$sample = "$HOME\Downloads\소융최기 Lab2 데이터\ENACT_sample"
python -m experiments.exp001.run --data-root "$sample"
python -m experiments.exp002.run --data-root "$sample"
python -m experiments.exp003.run --data-root "$sample"
python -m experiments.exp004.run --data-root "$sample"
python -m experiments.exp005.run --data-root "$sample"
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
python -m experiments.exp004.run --data-root "$root" --counts-npz "$npz"
python -m experiments.exp005.run --data-root "$root" --counts-npz "$npz"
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

## EXP-004/005 모델 재현 (2026-11-28)

동일 실제 patch_3_2 CSV/NPZ 및 위 Linux 라이브러리 환경으로 실행했다. 공간 순서는 (array_row, array_col), 타일은 전체 패치의 최소 row/col을 원점으로 하는 타일 행/열 순서와 타일 내부 공간 행 순서, 세포 중심은 lookup 순서의 cell index 및 내부 공간 행 순서다. 원본 코드가 없어서 명시적으로 재구성한 규칙이며 기존 채팅의 수치와 일치했다. 공동 실험 기록 시트는 직접 대조하지 못했다.

EXP-004는 세포의 마지막 연결을 처리한 직후 행을 해제하고, 해제 직전까지 포함한 활성 희소 (cell,gene) payload 최대치를 계산한다. 원소당 8 B. 최대 활성 세포 수와 최대 원소 수는 각각 독립적으로 집계한다.

| 순서 | 전체 유전자 peak B | 최대 활성 세포 | 기준 유전자 peak B |
| --- | ---: | ---: | ---: |
| 행 | 246576 | 94 | 3296 |
| 16×16 타일 | 206440 | 90 | 2928 |
| 32×32 타일 | 207432 | 91 | 2920 |
| 64×64 타일 | 222832 | 93 | 3416 |
| 세포별 | 14424 | 1 | 200 |

EXP-005는 기본적으로 조기 해제 없이 누적 행 전체를 LRU로 교체하고 마지막 외부 기록은 최종 출력으로 분류한다. 연속된 동일 bin은 한 번 읽으며, 캐시 조건은 예산의 25%를 입력 row 캐시에 할당한다. 현재 bin 임시 버퍼, 가중치/매핑/포인터, 제어 상태, 메타데이터, DMA 정렬, 전처리 및 재정렬 비용은 제외한다. 따라서 동일 예산은 논리 payload 모델 내에서만 동일하다. 양수 가중치와 비음수 발현값으로 support union을 계산하고 최종 출력 nnz를 SciPy와 검산한다. 부분 읽기/쓰기 바이트도 일치 여부를 확인한다. 실제 FPGA 속도·전력의 측정값이 아니다.

| 유전자 범위 | 예산 KiB | 행 B | 타일32 B | 세포별 B | 세포별+캐시 B |
| --- | ---: | ---: | ---: | ---: | ---: |
| 전체 | 64 | 176429880 | 68974904 | 65925400 | 65912096 |
| 전체 | 256 | 73146984 | 65859016 | 65925400 | 65871760 |
| 전체 | 512 | 62273576 | 65572584 | 65925400 | 65819272 |
| 기준 | 4 | 1616344 | 1612472 | 1657928 | 1657064 |
| 기준 | 8 | 1546680 | 1610952 | 1657928 | 1656288 |
| 기준 | 16 | 1546680 | 1609688 | 1657928 | 1654920 |
| 기준 | 32 | 1546680 | 1582760 | 1657928 | 1651960 |

28개 조건이 이전 채팅의 결과와 바이트 단위로 일치했다. 위 두 실험은 완료 세포 해제 가정이 다르므로 EXP-004의 peak와 EXP-005의 LRU spill을 직접 혼동하지 않는다. EXP-005의 `--finish-early`는 별도 모델 옵션으로 추가했으나 이번 실제 데이터 재현에는 사용하지 않았다. 다른 패치는 미검증이며 Windows 기본 조건은 아래 후속 기록에서 검증했다.

## Windows 로컬 재현 검증 (2026-11-28)

사용자가 로컬 PowerShell에서 EXP-001~005를 각각 실행하고 공유한 JSON 출력으로 확인했다. 원본 실험 코드와의 동일성 검증이 아니라, 재작성된 실행 코드의 동일 입력·모델 조건에 대한 교차 환경 재현 검증이다. 실행 코드는 수정하지 않았다.

- 검증 대상 Git commit: `755a2db59cc9593ec56af19ab0e3d600ec40ea1a` (PR #1의 병합 전 head; main에 포함됨).
- OS: Windows-11-10.0.26200-SP0; Python 3.14.3 (.venv); NumPy 2.5.5; SciPy 1.18.1; pandas 3.1.1; Shapely 2.2.0. h5py 3.16.0 설치 확인.
- 데이터: 실제 human_colorectal patch_3_2, 기존 ENACT_sample CSV/CSR NPZ 재사용. 입력 파일 해시, CPU/RAM, 스레드 수, 실행시간은 미기록. 속도 벤치마크가 아님.
- 실행 명령: 위 ENACT_sample 방식으로 EXP-001~005 순차 실행. EXP-002 atol=1e-7, EXP-004/005 bytes_per_entry=8, EXP-005 finish_early=false.

| 실험 | Windows 검증 결과 | 기존 Linux 결과 대조 |
| --- | --- | --- |
| EXP-001 | bins 300206; cells 11840; connections 169733; degree histogram [147276, 136370, 16317, 243]; linked 152930; shared 16560; 원본 input nnz 6791791; 전체/기준 output nnz 3837945/72166 | 주요 수치 일치 |
| EXP-002 | shape 11840×1089; reference/reproduced nnz 72166/72166; reference sum 326366.3900023815; reproduced sum 326366.3900023816; max abs error 4.014566457044566e-13; errors above atol 0; passed=true | 최대 절대 오차까지 일치 |
| EXP-003 | 전체/기준 expanded nnz 4402740/135075; unique-bin ops 3496031/107462; exact-unit ops 3496897/107499; unique-bin bypass fraction 0.7940580184158047/0.7955728299093097 | 주요 수치 일치 |
| EXP-004 | 전체 및 기준 유전자 5개 순서의 peak bytes, peak cells가 위 표와 모두 일치 | 10개 조건 일치 |
| EXP-005 | 전체 12개 및 기준 16개 조건의 total bytes가 위 표와 모두 일치. 각 조건의 partial_read=partial_write; final_write는 전체 30703560 B, 기준 577328 B | 28개 조건 일치 |

판정: EXP-001~005의 Windows 로컬 재현 검증 완료(5/5). 이 결과는 해당 패치 및 명시된 모델 조건의 재현성을 뒷받침한다. 원래 구현과의 동일성, 타 패치 일반화, H5 추출기 실제 원본 실행, 물리 BRAM 사용량, 실제 FPGA 성능/에너지 또는 고정소수점 정확성은 검증하지 않았다. 공동 실험 기록 시트의 직접 대조는 아직 남아 있다.
