# enact-fpga-accelerator

CPU-FPGA heterogeneous accelerator for weighted bin-to-cell aggregation in spatial transcriptomics.

소프트웨어융합최신기술 Lab2 연구 저장소. ENACT의 weighted-by-area 집계 (Y = WX)를 대상으로, 메모리 제약 기반 스케줄링, 가중치 특화 고정소수점 PE, 데이터 전송 최적화의 효과를 검증한다. 제안 설계와 예상 성능은 검증 전 가설이다.

## 시작하기

1. Windows의 프로젝트 전용 가상환경에서 Python 3.14.3 및 초기 분석 라이브러리 import 검증을 완료했다. ENACT 전체 실행 호환성은 아직 미확인이다. 필요하면 별도 Python 3.11 환경을 구성한다. [환경 및 데이터 안내](docs/environment-and-data.md)
2. 저장소를 clone하고 가상환경을 생성한다.

```bash
git clone https://github.com/MinJuTur/enact-fpga-accelerator.git
cd enact-fpga-accelerator
python -m venv .venv
```

가상환경 활성화: Windows PowerShell은 `.venv\Scripts\Activate.ps1`, macOS/Linux는 `source .venv/bin/activate`. 이후 `python -m pip install -r requirements.txt`를 실행한다. 이 의존성 목록은 초기 분석용이며 ENACT 전체 실행 환경 또는 검증된 고정 버전 목록은 아니다.

3. 7GB 이상의 원본 데이터는 이동하거나 업로드할 필요 없이 기존 로컬 위치에 유지한다. 새로 데이터를 배치할 경우 `data/`를 직접 생성한다. 스크립트는 명시적인 데이터 경로를 입력받도록 작성한다.
4. 파일 목록과 형식을 먼저 확인한다. EXP-001–005 실행 코드는 [재현 안내](experiments/reproduction.md)를 참고한다. 나머지 실험 폴더는 명세/자리 표시자 상태다.

## 구조

- `src/`: 공유 데이터 처리 및 모델 모듈
- `experiments/`: 실험별 구현과 재현 안내
- `precision_pe/`: 팀원의 고정소수점 및 PE 코드 통합 위치
- `results/`: 검토된 소형 요약 CSV·그래프·메타데이터
- `docs/`: 연구 계획 및 인터페이스 합의
- `data/`: 로컬 전용 (Git 제외)

## 연구 현황

EXP-001–005는 기존 코드 원본 미확보 상태에서 재작성하여 실제 patch_3_2 데이터로 재현했으며, Windows 로컬 재현 검증도 완료했다(5/5, [PR #1 검증 기록](https://github.com/MinJuTur/enact-fpga-accelerator/pull/1#issuecomment-7240983805)). 공동 기록 대조는 남아 있다. EXP-006–009는 팀원 담당으로, 해당 코드는 아직 이 저장소에 통합되지 않았다. EXP-010–015는 예정 상태다.

[실험 관리 문서](docs/experiment-plan.md) · [재현성 규칙](experiments/README.md) · [환경 및 데이터 안내](docs/environment-and-data.md)

## 협업 및 데이터 안전

- 실험별 브랜치(예: `exp/010-profiling`)에서 작업하고 검토 후 main에 반영한다.
- 커밋 전 `git status --short`와 `git diff --cached --stat`로 포함 파일을 확인한다. `git add .` 대신 필요한 경로만 지정한다.
- 대용량 데이터, 환자 식별 가능 정보, 비밀키, 유료 논문 PDF는 커밋하지 않는다. .gitignore는 이미 추적 중인 파일이나 모든 가능한 이름을 자동 보호하지 않는다.
- 결과는 측정값, 소프트웨어 시뮬레이션, 가정 기반 예측을 구분한다.
- 구글 드라이브 공동 실험 기록을 공식 실험 상태/결과 기록으로 사용한다.

## References

- ENACT: https://doi.org/10.1093/bioinformatics/btaf094
- ENACT upstream: https://github.com/Sanofi-Public/enact-pipeline

연구용 비공개 저장소. 현재 FPGA 구현 및 성능 검증 완료를 주장하지 않는다.
