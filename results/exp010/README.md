# EXP-010 로컬 검증 및 성능 측정

기준 입력은 인간 대장암 `patch_3_2`다. A는 ENACT 연산 경로의 패치 adapter, B는 단일 연결 bin의 교차 면적 계산을 생략한 A, C는 Shapely STRtree와 SciPy `W @ X`를 사용한 CPU 비교군이다. 측정 범위는 패치 입력 로드부터 결과 CSV 저장까지다.

## 기준 유전자 1,089개

| 방법 | 전체 중앙값 (초) | 전체 최소–최대 (초) | 출력 제외 (초) | 집계 커널 (초) | 면적·가중치 (초) | peak working set (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 28.785 | 26.983–30.942 | 24.067 | 2.639 | 13.256 | 687.7 |
| B | 17.051 | 16.204–17.748 | 12.438 | 2.450 | 2.338 | 613.2 |
| C | 11.976 | 10.136–12.244 | 7.464 | 0.013 | 1.189 | 482.3 |

전체 중앙값 기준 A→B는 1.69배, B→C는 1.42배, A→C는 2.40배였다. B는 교차 면적 계산을 136,370회 생략했다. B→C에는 WKT 벡터화, 공간 인덱스 조회 방식, 집계 표현 및 연산 변화가 함께 포함된다. C의 집계 커널 중앙값은 전체의 0.110%였다. 이 비율에 Amdahl 법칙을 적용하면 전송비를 0으로 두고 커널만 무한히 가속하는 경우 전체 시간의 이상적 상한은 약 1.0011배다.

A/B/C의 출력 및 가중치가 일치했고 논문 기준 결과와 비교한 최대 절대 오차는 5.68e-14였다. 워밍업을 포함해 18개 worker가 저장한 CSV도 바이트 단위로 일치했다.

[단계별 그래프](reference/timing-memory.svg) · [반복별 기록](reference/timing_runs.csv) · [요약](reference/summary.csv) · [정확성 검증](reference/validation.json) · [환경 및 입력 fingerprint](reference/metadata.json)

## 전체 feature 18,085개

| 방법 | 전체 중앙값 (초) | 전체 최소–최대 (초) | 출력 제외 (초) | 집계 커널 (초) | CSV 저장 (초) | peak working set (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 112.265 | 106.927–112.438 | 31.570 | 8.986 | 79.222 | 3,092.2 |
| B | 95.822 | 94.329–101.330 | 20.494 | 8.896 | 75.367 | 3,077.7 |
| C | 89.628 | 87.673–91.988 | 7.5068 | 0.130 | 81.691 | 2,913.4 |

전체 중앙값 기준 A→B는 1.17배, B→C는 1.07배, A→C는 1.25배였다. 저장을 제외하면 A→C는 4.21배였다. C에서는 CSV 저장 중앙값이 전체 중앙값의 약 91%였고, 집계 커널은 약 0.145%였다. 같은 범위에서 커널만 제거하는 이상적 가속 상한은 약 1.00145배다.

A/B/C의 출력 및 가중치가 일치했고, 셀별 직접 누적과의 최대 절대 오차는 5.68e-14였다. 중복 유전자 기호는 원래 feature 위치로 보존했다. 워밍업을 포함해 12개 worker의 CSV가 바이트 단위로 일치했다.

[단계별 그래프](full/timing-memory.svg) · [반복별 기록](full/timing_runs.csv) · [요약](full/summary.csv) · [정확성 검증](full/validation.json) · [환경 및 입력 fingerprint](full/metadata.json)

## 추가 패치 정확성 검증

기준 패치 셀 수의 50~150%에 해당하는 후보 26개에서 공유 연결 비율 차이가 가장 큰 `patch_4_0`을 선택했다. 공유 연결 비율은 `patch_3_2` 19.66%, `patch_4_0` 27.39%였다. 원본 H5에서 `src.extract_counts`로 bin 190,845개의 NPZ를 추출했다.

처음에는 geometry의 9,182개 셀과 기준 출력의 9,177개 셀 간 ID 차이로 검증이 중단됐다. 빠진 5개 셀에 공간 연결이 없음을 확인한 뒤, 검증기가 이 셀의 기준 행을 0으로 정렬하도록 수정했다. 연결이 있는 셀의 누락은 여전히 오류로 처리한다. A/B/C의 113,745개 연결과 가중치 및 발현 출력이 일치했다. 기준 유전자 1,089개에서 논문 기준 대비 최대 절대 오차는 1.42e-14였다. 추가 패치는 정확성 검증에 사용했다.

[선정 기준](held-out/selection.json) · [정확성 검증](held-out/validation.json) · [입력 fingerprint](held-out/metadata.json)

## 재현 조건

- Windows, Python 3.11.9 x64, Intel Core i7-1360P, 12코어·16논리 프로세서, RAM 31.57 GiB. 측정 도중 전원 확인 시 AC 연결 및 Windows 균형 조정 계획이었다.
- 각 worker는 독립 프로세스에서 BLAS 1스레드로 실행했다. 순서 seed는 0이다. 운영체제 파일 캐시는 유지했다. 방법당 워밍업 1회 후 기준 모드 5회, 전체 feature 모드 3회를 본 측정했다.
- 메모리는 Windows 프로세스 전체의 peak working set이며 각 단계의 독립 peak는 측정하지 않았다. CSV 결과는 로컬 임시 경로에 저장했다.
- 측정은 `exp/010-profiling`의 `80ed826` 위 미커밋 트리에서 실행했다. [측정 소스 SHA-256](source-sha256.json)과 측정 뒤 변경된 [기준행 검증 코드 SHA-256](held-out/validation-source-sha256.json)을 기록했다.
- [실행 명령과 옵션](../../experiments/exp010/README.md)을 참고해 새 출력 디렉터리에서 실행한다.

~~~powershell
& $python -m experiments.exp010.run --data-root $dataRoot --counts-npz $countsNpz --gene-mode reference --output-root results/tmp/exp010-patch_3_2-reference-benchmark --measure --warmup 1 --repeats 5
& $python -m experiments.exp010.run --data-root $dataRoot --counts-npz $countsNpz --gene-mode full --output-root results/tmp/exp010-patch_3_2-full-benchmark --measure --warmup 1 --repeats 3
& $python -m src.extract_counts --data-root $dataRoot --patch patch_4_0 --output results/tmp/exp010-held-out/patch_4_0_raw_counts.npz
& $python -m experiments.exp010.run --data-root $dataRoot --patch patch_4_0 --counts-npz results/tmp/exp010-held-out/patch_4_0_raw_counts.npz --gene-mode reference --output-root results/tmp/exp010-patch_4_0-held-out-aligned
~~~
