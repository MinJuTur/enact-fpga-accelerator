# enact-fpga-accelerator

CPU-FPGA heterogeneous accelerator for weighted bin-to-cell aggregation in spatial transcriptomics.

소프트웨어융합최신기술 Lab2 연구 저장소. ENACT의 weighted-by-area 집계 (Y = WX)를 대상으로, 메모리 제약 기반 스케줄링, 가중치 특화 고정소수점 PE, 데이터 전송 최적화의 효과를 검증한다. 실제 Host·CPU 측정, 논리 트래픽 및 조건부 장치 모델로 설계와 성능 한계를 평가한다. 실제 FPGA 실행 및 합성은 미검증이다.

## 시작하기

1. EXP-001~005용 기존 Python 3.14.3 `.venv`를 보존한다. EXP-010/011에서 Windows x64 Python 3.11.9 전용 환경을 검증했으며 EXP-012 이후에는 이 환경을 우선 재사용한다. ENACT 전체 CLI 및 HLS/FPGA 실행까지 검증한 것은 아니다. [환경 및 데이터 안내](docs/environment-and-data.md)
2. 신규 환경이 필요한 경우에만 저장소를 clone하고 별도 가상환경을 생성한다. 기존 로컬 작업 및 검증된 환경은 보존한다. 아래는 초기 분석 환경의 예시다.

```bash
git clone https://github.com/MinJuTur/enact-fpga-accelerator.git
cd enact-fpga-accelerator
python -m venv .venv
```

가상환경 활성화: Windows PowerShell은 `.venv\Scripts\Activate.ps1`, macOS/Linux는 `source .venv/bin/activate`. 이후 `python -m pip install -r requirements.txt`를 실행한다. 이 의존성 목록은 초기 분석용이며 ENACT 전체 실행 환경 또는 검증된 고정 버전 목록은 아니다. EXP-010/011의 직접 의존성은 [별도 고정 목록](experiments/exp010/requirements.txt)을 참고한다.

3. 7GB 이상의 원본 데이터는 이동하거나 업로드할 필요 없이 기존 로컬 위치에 유지한다. 새로 데이터를 배치할 경우 `data/`를 직접 생성한다. 스크립트는 명시적인 데이터 경로를 입력받도록 작성한다.
4. 로컬 데이터 경로와 fingerprint를 확인한다. EXP-001~005는 [재현 안내](experiments/reproduction.md), EXP-010과 EXP-011은 각 실험 README와 결과 기록을 참고한다. EXP-012의 실행 조건과 소형 근거 기반 분석은 [실험 안내](experiments/exp012/README.md)와 [결과 안내](results/exp012/README.md)에 있다. EXP-013/014의 재현은 [EXP-013](results/exp013/reproducibility/README.md), [EXP-014](results/exp014/reproducibility/README.md)를 참고한다. EXP-015는 [실험 안내](experiments/exp015/README.md)와 [원본 없는 재현](results/exp015/final/handoff.md)에 있다.

## 구조

- `src/`: 공유 데이터 처리 및 모델 모듈
- `experiments/`: 실험별 구현과 재현 안내
- `precision_pe/`: 팀원의 고정소수점 및 PE 코드 통합 위치
- `results/`: 검토된 소형 요약 CSV·그래프·메타데이터
- `docs/`: 연구 계획 및 인터페이스 합의
- `data/`: 로컬 전용 (Git 제외)

## 연구 현황

EXP-001~005는 patch_3_2 초기 분석/실험 및 Windows 로컬 재현 완료, EXP-010~015는 최종 재현성 검증 후 main 병합 완료 상태다(2026-12-04). 정밀도와 PE 인터페이스는 팀 합의 전이다. EXP-001~005의 기존 코드 원본은 미확보 상태로 재작성·검증했다([PR #1](https://github.com/MinJuTur/enact-fpga-accelerator/pull/1#issuecomment-7240983805)).

| 실험 | 상태 및 근거 |
| --- | --- |
| EXP-010 | [CPU 기준 및 병목 분석](results/exp010/README.md), [최종 재현성](results/exp010/reproducibility/README.md), PR #2 병합. patch_3_2 성능 측정, patch_4_0 정확성 검증; 최적화 CPU의 full CSV 포함 전체 시간에서 커널 비중 0.145%. |
| EXP-011 | [42개 패치 workload 분석](results/exp011/README.md), [최종 재현성](results/exp011/reproducibility/README.md), PR #3 병합. Full 기여 중 exact unity 77.77%, 입력 payload 재사용 상한 11.21%, 출력 희소성 97.52%. 모두 동일 조직의 패치이며 실제 FPGA 성능 아님. |
| EXP-012 | 완료; [PR #6](https://github.com/MinJuTur/enact-fpga-accelerator/pull/6) main 병합(667af4f). 개발 4패치·64/512 KiB의 8/8 조합에서 B3 Ordered direct cell-cached가 측정 비교군 최저; 최저 B3 Temp 대비 논리적 kernel DRAM 48.25–50.53% 감소. [결과](results/exp012/README.md), [EXP-013 설계 조건](results/exp012/exp013-design-conditions.md). FPGA 실측 아님. |
| EXP-013 | 개발·held-out 평가, 최종 감사와 대표 재현 완료; [PR #7](https://github.com/MinJuTur/enact-fpga-accelerator/pull/7) main 병합(f81caf0). 개발 8개 완전 비교에서 B3와 동일 경로의 Adaptive가 공동 최저였고, held-out 8개 완전 비교에서 B3가 단독 최저였다. Held-out 64 KiB의 두 조합은 용량 상계로 그룹 제외. [결과](results/exp013/README.md) · [재현 절차](results/exp013/reproducibility/README.md) |
| EXP-014 | 완료; [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). B3 + C3 + 경로 B + M1 선정. 동일 조직 9패치 실제 packed H2D 바이트 가중 31.36% 감소, trace 기반 논리 kernel DRAM 15.96~16.69% 감소. FPGA 실측 아님. [최종 결과](results/exp014/final-summary.md) · [재현](results/exp014/reproducibility/README.md) |
| EXP-015 | 완료; [PR #9](https://github.com/MinJuTur/enact-fpga-accelerator/pull/9) main 병합(e8fe1594, 2026-12-04). 동일 조직 개발 4·보류 5패치. B3/B0/B/M0, 64 KiB, vectorized Host, 공유 1슬롯 기본; C3/B/M1은 메모리·대역폭 제약 대안. 보류 nominal 모델의 동기 대비 가속률 prepared-input 1.094배, 원본 파일 1.00052배; CPU 4 worker 실측은 기본 모델보다 2.99배 빠름. 실제 FPGA 성능 미측정. [결과](results/exp015/final/summary.md) · [설계](results/exp015/final/design-decision.md) · [재현](results/exp015/final/handoff.md) |
| EXP-006~009, 016~018 | 팀원 담당, 공동 기록에 완료/초기 실험 결과가 등록됨. 팀원 코드의 저장소 통합 및 인터페이스 확정은 별도. |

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
