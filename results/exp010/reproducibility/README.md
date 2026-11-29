# EXP-010 최종 재현성 검증

GitHub와 로컬의 `exp/010-profiling`이 모두 `4b48396420f32d515fcf830efc86b320453327e8`임을 확인하고 깨끗한 작업 트리에서 재검증했다. 측정 당시 기록한 `assignment.py`, `run.py`, `src/enact_data.py`의 파일 SHA-256이 일치했다. `validation.py`는 추가 패치의 미연결 셀 정렬 검증 뒤 기록한 별도 SHA-256과 일치했다. 두 실제 입력 모드의 입력 fingerprint와 패키지 버전도 측정 당시 기록과 일치했다.

| 재검증 | 결과 |
| --- | --- |
| 합성 데이터 테스트 | 3개 통과 |
| EXP-002 `patch_3_2` | 논문 기준과 최대 절대 오차 4.01e-13 |
| EXP-010 `patch_3_2`, 기준 유전자 1,089개 | A/B/C 상호 일치, 논문 기준과 최대 절대 오차 5.68e-14 |
| EXP-010 `patch_3_2`, 전체 feature 18,085개 | A/B/C 상호 일치, 독립 집계와 최대 절대 오차 5.68e-14 |

모든 수치 비교에서 1e-7 초과 오차는 0건이었다. [재검증 JSON](baseline-verification.json)

## 측정 CSV 무결성

기존 로컬 CSV를 보존된 반복별 기록의 worker ID와 대조하고 SHA-256을 다시 계산했다. 기준 모드 18개, 전체 feature 모드 12개가 각 모드 내에서 바이트 단위로 일치했다. 각각 워밍업 3개를 포함한다. [기준 모드 해시](reference-historical-assignment-hashes.json) · [전체 feature 모드 해시](full-historical-assignment-hashes.json)

변경 후 측정 CLI는 마지막 worker가 끝난 뒤 `assignment_hashes.json`을 생성한다. 워밍업을 포함해 각 CSV의 SHA-256, 실행 번호, 방법, 첫 실행과의 일치 여부를 기록한다. 바이트 불일치는 경고하며 수치 정확성 결과는 별도로 해석한다. 합성 테스트 4개와 별도 프로세스 12회 실행에서 해시 생성 및 실제 CSV 바이트와의 대조를 확인했다.

CSV 해시 계산은 모든 반복의 시간 및 peak working set 수집 후 부모 프로세스에서 수행한다. 따라서 이번 보완은 worker의 집계·CSV 저장·측정 경계와 반복 사이의 파일 캐시에 영향을 주지 않는다. 해시 계산 시간은 CLI 전체 실행 시간에 추가된다. 기존 성능 결과는 보존했고 실데이터 성능은 다시 측정하지 않았다.

## 재현 명령

저장소 루트에서 전용 Python 경로와 로컬 입력 경로를 지정한다. `$out`에는 새 로컬 결과 디렉터리를 사용한다.

~~~powershell
& $python -m unittest experiments.exp010.test_assignment -v
& $python -m experiments.exp002.run --data-root $dataRoot --counts-npz $countsNpz --output "$out/exp002.json"
& $python -m experiments.exp010.run --data-root $dataRoot --counts-npz $countsNpz --gene-mode reference --output-root "$out/reference"
& $python -m experiments.exp010.run --data-root $dataRoot --counts-npz $countsNpz --gene-mode full --output-root "$out/full"
~~~
