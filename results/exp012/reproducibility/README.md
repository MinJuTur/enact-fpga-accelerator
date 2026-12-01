# EXP-012 실행 및 최종 재현성 안내

저장소 루트에서 실행한다. 기준 브랜치는 exp/012-memory-traffic, 기준 HEAD는 38ef093901eaecfe61838f0aeb1ff6b68f5a9c94이다. Phase 7 구현 소스는 그 위의 미커밋 파일이다.

## 준비

- 검증한 Python은 기존 EXP-010 가상환경의 3.11.9다. 의존성 버전과 실제 작업 트리 해시는 preflight-metadata.json, 각 worker의 metadata.json 및 최신 tests-final-metadata.json에 있다.
- 데이터 경로는 로컬에서 지정한다. Assignment C는 $dataRoot에 원본 human_colorectal 구조의 H5와 패치 CSV를 필요로 한다. Legacy B0는 $sample에 Phase 1의 ENACT_sample CSV와 NPZ를 사용한다. 데이터 경로와 원본 파일은 저장소 반영 후보에서 제외한다.
- 기존 실험·결과의 workspace 상대 위치를 유지한다. 보존 경로 목록은 prior-artifact-hashes.json에 있다. 특히 B0에는 results/tmp/exp012-phase1-38ef0939의 input-validation.json과 confirmed/exp005.json이 필요하다. 대표 검증은 Phase 4·5 scenario-status.json, 선택된 case JSON, 배치 input-audit.json을 사용한다.

## 대표 실제 입력 재현

각 출력은 새 경로로 지정한다. 아래 예시는 row 및 value 배치이며 direct-32, direct-35, direct-55, direct-12도 동일 진입점을 사용한다. 모든 Phase 7 대표 배치는 입력, 설정, ledger, capacity, CSR와 기존 validation을 저장된 결과와 대조한다. Host time, RSS와 재사용 여부는 실행 기록에 남는다.

    $env:OMP_NUM_THREADS='1'
    $env:OPENBLAS_NUM_THREADS='1'
    $env:MKL_NUM_THREADS='1'
    & $python -B -m experiments.exp012.run --stage B0 --data-root $sample --phase1 results/tmp/exp012-phase1-38ef0939 --output "$out/b0-regression.json"
    & $python -B -m experiments.exp012.phase7 --data-root $dataRoot --output "$out/workers/row" --batch row
    & $python -B -m experiments.exp012.phase7 --data-root $dataRoot --output "$out/workers/value" --batch value
    & $python -B -m experiments.exp012.phase7 --verify-only --output "$out/workers/value" --batch value
    & $python -B -m unittest experiments.exp012.test_phase7 experiments.exp012.test_phase5 experiments.exp012.test_phase4 experiments.exp012.test_model_c experiments.exp012.test_phase3b experiments.exp012.test_model_b experiments.exp011.test_workload experiments.exp010.test_assignment -v

기존 output_audit가 빈 객체이고 신규 결과에는 해당 필드가 없으면 둘 다 감사 데이터 0건으로 처리하며, 내용이 있는 객체는 그대로 비교한다. 초기 실행의 정확한 오케스트레이션과 비교 코드는 run-phase7-executed-source.py 및 phase7-executed-source.py에 보존했다. worker-commands.json은 경로 placeholder로 실제 명령을 기록한다. run-phase7.py는 여러 배치를 함께 실행하는 로컬 진입점이다.

## Phase 6 분석 재생성의 입력 계약

1. Phase 4·5 검토 ZIP의 내부 경로는 workspace 기준 상대 경로다. 해당 ZIP을 아래 이름으로 보존하고, JSON 결과를 ZIP의 경로 그대로 workspace에 꺼낸다. 기존 로컬 결과가 있으면 원본을 유지한다. Phase 4·5의 scenario-status.json과 실행 case·배치 input-audit를 분석 코드가 ZIP 항목과 바이트 단위로 확인한다.
2. results/exp011/all/patch_metrics.csv는 실행 당시 **CRLF 바이트**를 기록했다. Git의 LF blob과 내용은 같으며, 정규화 관계와 각 해시는 phase6-corrections.json에 있다. 그대로 같은 source-hashes.json을 만들려면 실행 당시 CRLF 사본을 사용한다.
3. Phase 4 workers/sensitivity-05의 최초 부분 JSON 및 로컬 실패 로그를 보존한다. 검토 ZIP에 담긴 경로 제거·LF 정규화 로그는 검토 사본이다. 분석의 수치 근거는 이 로그 텍스트에 의존하지 않지만, source-hashes.json의 완전한 바이트 재현에는 로컬 원본 로그가 필요하다. 원본 로그가 없는 환경에서는 검토 사본으로 수치와 SVG를 재현할 수 있으며, 해당 로그 해시 차이는 기록된 변환 관계로 대조한다.
4. PNG의 바이트 일치 검증은 동일 sharp/렌더러/폰트 환경에서 의미가 있다. SVG와 CSV는 별도로 대조한다.

    & $python -B -m experiments.exp012.phase6 --phase4 results/tmp/exp012-phase4-38ef0939 --phase5 results/tmp/exp012-phase5-38ef0939 --archive4 results/tmp/exp012-phase4-review/exp012-phase4-review.zip --archive5 results/tmp/exp012-phase5-review/exp012-phase5-review.zip --exp011 results/exp011/all --output "$out/phase6-regenerated"
    node results/tmp/exp012-phase6-38ef0939/render-png.cjs "$out/phase6-regenerated"

동일 설치의 sharp를 사용하려면 node_modules 경로를 프로세스 범위 NODE_PATH에 지정한다. 리뷰 산출물에는 원본 데이터, 실제 CSR 배열, raw trace 또는 가상환경을 포함하지 않는다.
