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
4. 로컬 데이터 경로와 fingerprint를 확인한다. EXP-001~005는 [재현 안내](experiments/reproduction.md), EXP-010과 EXP-011은 각 실험 README와 결과 기록을 참고한다. EXP-012의 실행 조건과 소형 근거 기반 분석은 [실험 안내](experiments/exp012/README.md)와 [결과 안내](results/exp012/README.md)에 있다. EXP-013/014의 재현은 [EXP-013](results/exp013/reproducibility/README.md), [EXP-014](results/exp014/reproducibility/README.md)를 참고한다. EXP-015는 [실험 안내](experiments/exp015/README.md)와 [원본 없는 재현](results/exp015/final/handoff.md)에 있다. EXP-019(통합 연구)는 [재현 가이드](results/exp019/phase8b/reproducibility-guide.md)와 [공개 파일 범위 및 재현 검증](results/exp019/phase9a/public-reproducibility-audit.md)을 참고한다. 공개 파일만으로 가능한 검증과 원본 데이터·로컬 체크포인트가 필요한 검증을 구분해 두었다.

## 구조

- `src/`: 공유 데이터 처리 및 모델 모듈
- `experiments/`: 실험별 구현과 재현 안내
- `precision_pe/`: 팀원의 고정소수점 및 PE 코드 통합 위치
- `results/`: 검토된 소형 요약 CSV·그래프·메타데이터
- `docs/`: 연구 계획 및 인터페이스 합의
- `data/`: 로컬 전용 (Git 제외)

## 연구 현황

EXP-001~005는 patch_3_2 초기 분석/실험 및 Windows 로컬 재현 완료, EXP-010~015는 최종 재현성 검증 후 main 병합 완료 상태다(2026-12-04). 정밀도와 PE 인터페이스는 팀 합의 전이다. EXP-019(정밀도·PE 인터페이스 통합 연구)는 소프트웨어 기능 모델과 조건부 성능 모델 기준으로 Phase 0~8-B를 마쳤고, 실험 브랜치 `experiment/exp019-integration`에서 검토 중이며 main 병합 전이다. 기술적 권고가 있어도 정밀도와 인터페이스의 팀 최종 합의 기록은 아니다. EXP-001~005의 기존 코드 원본은 미확보 상태로 재작성·검증했다([PR #1](https://github.com/MinJuTur/enact-fpga-accelerator/pull/1#issuecomment-7240983805)).

| 실험 | 상태 및 근거 |
| --- | --- |
| EXP-010 | [CPU 기준 및 병목 분석](results/exp010/README.md), [최종 재현성](results/exp010/reproducibility/README.md), PR #2 병합. patch_3_2 성능 측정, patch_4_0 정확성 검증; 최적화 CPU의 full CSV 포함 전체 시간에서 커널 비중 0.145%. |
| EXP-011 | [42개 패치 workload 분석](results/exp011/README.md), [최종 재현성](results/exp011/reproducibility/README.md), PR #3 병합. Full 기여 중 exact unity 77.77%, 입력 payload 재사용 상한 11.21%, 출력 희소성 97.52%. 모두 동일 조직의 패치이며 실제 FPGA 성능 아님. |
| EXP-012 | 완료; [PR #6](https://github.com/MinJuTur/enact-fpga-accelerator/pull/6) main 병합(667af4f). 개발 4패치·64/512 KiB의 8/8 조합에서 B3 Ordered direct cell-cached가 측정 비교군 최저; 최저 B3 Temp 대비 논리적 kernel DRAM 48.25–50.53% 감소. [결과](results/exp012/README.md), [EXP-013 설계 조건](results/exp012/exp013-design-conditions.md). FPGA 실측 아님. |
| EXP-013 | 개발·held-out 평가, 최종 감사와 대표 재현 완료; [PR #7](https://github.com/MinJuTur/enact-fpga-accelerator/pull/7) main 병합(f81caf0). 개발 8개 완전 비교에서 B3와 동일 경로의 Adaptive가 공동 최저였고, held-out 8개 완전 비교에서 B3가 단독 최저였다. Held-out 64 KiB의 두 조합은 용량 상계로 그룹 제외. [결과](results/exp013/README.md) · [재현 절차](results/exp013/reproducibility/README.md) |
| EXP-014 | 완료; [PR #8](https://github.com/MinJuTur/enact-fpga-accelerator/pull/8) main 병합(fd75831f, 2026-12-03). B3 + C3 + 경로 B + M1 선정. 동일 조직 9패치 실제 packed H2D 바이트 가중 31.36% 감소, trace 기반 논리 kernel DRAM 15.96~16.69% 감소. FPGA 실측 아님. [최종 결과](results/exp014/final-summary.md) · [재현](results/exp014/reproducibility/README.md) |
| EXP-015 | 완료; [PR #9](https://github.com/MinJuTur/enact-fpga-accelerator/pull/9) main 병합(e8fe1594, 2026-12-04). 동일 조직 개발 4·보류 5패치. B3/B0/B/M0, 64 KiB, vectorized Host, 공유 1슬롯 기본; C3/B/M1은 메모리·대역폭 제약 대안. 보류 nominal 모델의 동기 대비 가속률 prepared-input 1.094배, 원본 파일 1.00052배; CPU 4 worker 실측은 기본 모델보다 2.99배 빠름. 실제 FPGA 성능 미측정. [결과](results/exp015/final/summary.md) · [설계](results/exp015/final/design-decision.md) · [재현](results/exp015/final/handoff.md) |
| EXP-019 | 정밀도·PE 인터페이스 통합 연구(Python 기능 모델과 조건부 모델, HLS/RTL/FPGA 미수행). 대상은 ENACT weighted-by-area bin-to-cell 집계(Y = W @ X)이며 장민주의 cell 중심 메모리·시스템 설계와 김예지의 고정소수점 PE 설계(보고서 기반 독립 재구현)를 같은 입출력 계약으로 통합했다. **최종 권고:** 인터페이스 A(cell-level 완료·출력·해제) + 4,096 slot 유한 해시 누적기(활성 entry 한도 3,072) + bitmap scan canonical CSR drain, 논리 SRAM 예산 64 KiB. 기본 A/F18/B0/M0/4B(고정 구조 포함 논리 SRAM peak 51,320 B), 대체 A/F18/C3/M1/4B(51,392 B), A/F23/B0/M0/8B(53,880 B), A/F23/C3/M1/5B(53,952 B). 입력 형식 B0/C3, F18/F23, 저장폭은 조건부 매개변수다. **정확성:** 동일 조직 42패치 F8~F24 714조건에서 C1~C3를 함께 만족하는 최소 정밀도는 F18(F18·F23 각 42/42). 독립 C4는 BLOCKED이며 역사적 보고값은 재현값이 아니다. **검증:** 사전 봉인 보류 6패치 162조건 bit-exact. 유한 색인 A는 개발 36조건과 보류 54조건(보류 실행은 결과를 본 뒤의 **사후 검증**)을 합친 90조건에서 독립 정수 기준과 bit-exact, 실데이터 spill·I11 overflow 0(강제 spill은 fixture로만 검증). 고유 유효 기여 F18 21,213,199 · F23 21,220,017, 최대 활성 entry 2,638, 평균 lookup 탐사 1.099(p99 3, p99.9 5, 관측 최대 31). 회귀 173/173. **비교(평가한 B/C 구현 한정):** F18/B0/4B 확장 논리 DRAM은 A 319.9 MB, B 393.9 MB, C 1,477.2 MB로 A가 B보다 18.77%, C보다 78.34% 작다. 조건부 nominal prepared 모델 시간은 A 1.19~1.27 s, C 2.58~2.89 s, B 3.92~4.22 s이며 병목은 Host 단계다. 이 시간은 모델 값이고 CPU FP64 prepared 실측 1.230 s와 계산 경계가 달라 FPGA 가속 배수가 아니다. [최종 보고서](results/exp019/phase8b/final-research-report.md) · [아키텍처 명세](results/exp019/phase8b/final-architecture-spec.md) · [설계 결정](results/exp019/phase8b/final-design-decision.md) · [주장과 근거](results/exp019/phase8b/final-claims-and-evidence.csv) · [한계](results/exp019/phase8b/research-limitations.md) · [재현 가이드](results/exp019/phase8b/reproducibility-guide.md) · [Phase 8-B 요약](results/exp019/phase8b/summary.md) · [Phase 9-A 배포 감사](results/exp019/phase9a/summary.md) |
| EXP-006~009, 016~018 | 팀원 담당, 공동 기록에 완료/초기 실험 결과가 등록됨. 팀원 코드의 저장소 통합 및 인터페이스 확정은 별도. |

[실험 관리 문서](docs/experiment-plan.md) · [재현성 규칙](experiments/README.md) · [환경 및 데이터 안내](docs/environment-and-data.md)

### EXP-019 해석 범위

- 실제 FPGA 합성, RTL, 보드 측정, 전력 측정은 없다. FPGA가 CPU보다 빠르다거나 에너지를 줄인다는 근거는 없다. 64 KiB는 논리 SRAM 장부이며 실제 BRAM/URAM 사용량이 아니다. 시간 값은 측정한 Host 단계와 nominal 장치 가정을 잇는 모델 값이다.
- B/C의 compact index 대안은 구현하지 않았다. A의 SRAM·DRAM 우위는 평가한 B/C 구현(직접 lookup, 행 버퍼)에 한정되며 모든 key-level 인터페이스보다 우수하다는 뜻이 아니다. 입력 cache tag·LRU 관리 비용은 A/B/C 모두 계상하지 않았다.
- 모든 데이터는 같은 조직(Visium HD human colorectal)의 패치다. 독립 환자·조직 데이터로 검증하지 않았다. 유한 색인 A의 보류 54조건은 사후 검증이다.
- 독립 C4는 역사적 채점 규약이 없어 BLOCKED다. F23이 C4를 통과했다고 주장하지 않는다.
- 김예지의 원본 PE 코드는 저장소에 통합되지 않았다. 보고서 기반의 독립 재구현이며, 연구 기여 서술은 두 연구자의 공식 검토 전이다(Phase 8-B 통과 기준 13번 PARTIAL).
- 공개 파일에서 제외한 자료(원본 데이터, 로컬 체크포인트, 비공개 PE 참고 명세, 대형 파생 CSV 등)의 목록과 사유는 [배포 감사](results/exp019/phase9a/publication-safety-audit.md)에 있다.

### EXP-019 재현과 공개 범위

공개한 것은 소스, 테스트, 프로토콜, 요약 결과와 그림, 보고서다. 원본 ENACT 데이터, 비공개 참고 자료, 상세 원시 체크포인트는 공개하지 않는다. 범위와 사유, 제외한 파일 목록, 두 종류의 manifest의 관계는 [공개 안내](results/exp019/phase9b/public-release-notes.md)에 있다.

- **테스트 준비:** `results/tmp/`는 Git 제외 경로라 clone에 없다. 테스트 전에 빈 폴더를 만든다. Windows PowerShell은 `New-Item -ItemType Directory -Force results/tmp`, macOS·Linux는 `mkdir -p results/tmp`. 폴더가 없으면 `exp012.test_phase3b`(테스트 9개)가 `FileNotFoundError`로 실패한다.
- **회귀 근거:** 공개 후보 스냅샷(원본 데이터 없음)에서 폴더 없이 37개 모듈 중 36개(164개 테스트), 폴더를 만든 뒤 37개 모듈(173개 테스트) 전부 통과했다. Phase 8-B의 전체 회귀 173/173은 한 프로세스에서 모든 모듈을 실행한 결과다.
- **한계:** 위 검사는 연구에 쓴 같은 로컬 환경(Windows, Python 3.11.9 venv)에서 했다. 새 환경이나 Linux·macOS에서 검증한 것이 아니다.
- **제외한 자료:** 세포 단위 파생 CSV `results/exp019/phase2b/error-cases.csv`(95.7 MB)는 의도적으로 제외했고 어떤 코드·테스트도 읽지 않는다. 연구 기여 서술(`contributions.md`)과 팀 내부 초안은 연구자 검토 전까지 공개하지 않는다. 이전 단계 문서에는 이 파일들을 가리키는 경로가 남아 있을 수 있고, 제외한 자료가 필요한 역사적 무결성 감사는 공개 파일만으로 완전히 수행할 수 없다. 봉인된 이전 단계 문서는 수정하지 않았다.
- **무결성 확인:** Git에 저장된 바이트(blob)를 기준으로 한 `results/exp019/phase9b/release-manifest-v2.json`을 `python -B -m experiments.exp019.phase9b_verify verify --git-rev HEAD`로 확인한다. 체크아웃 폴더는 `--worktree <폴더>`로 확인한다. Phase별 연구 manifest와 `phase9a/release-manifest.json`은 보존했고 줄바꿈 때문에 4개 문서의 해시가 플랫폼에 따라 다르다는 설명은 공개 안내에 있다.

## 협업 및 데이터 안전

- 실험별 브랜치(예: `exp/010-profiling`)에서 작업하고 검토 후 main에 반영한다.
- 커밋 전 `git status --short`와 `git diff --cached --stat`로 포함 파일을 확인한다. `git add .` 대신 필요한 경로만 지정한다.
- 대용량 데이터, 환자 식별 가능 정보, 비밀키, 유료 논문 PDF는 커밋하지 않는다. .gitignore는 이미 추적 중인 파일이나 모든 가능한 이름을 자동 보호하지 않는다.
- 결과는 측정값, 소프트웨어 시뮬레이션, 가정 기반 예측을 구분한다.
- 구글 드라이브 공동 실험 기록을 공식 실험 상태/결과 기록으로 사용한다.

## References

- ENACT: https://doi.org/10.1093/bioinformatics/btaf094
- ENACT upstream: https://github.com/Sanofi-Public/enact-pipeline

이 GitHub 저장소는 공개(public)다. 원본 ENACT 데이터, 비공개 참고 자료(팀원 보고서 기반 PE 참고 명세 포함), 상세 원시 체크포인트(`results/tmp/`)는 공개하지 않는다. 현재 FPGA 구현 및 성능 검증 완료를 주장하지 않는다.
