# AGENTS.md — Lab2 연구 및 실행 지침

이 파일은 ChatGPT 연구 프로젝트와 로컬 PyCharm/Codex 사이의 공통 작업 규칙이다. 한국어로 작업을 설명하고, 코드·변수명은 기존 영문 스타일을 따른다. 사용자의 현재 요청 범위 및 실험별 명세를 우선하며, 충돌이나 불명확한 연구 조건은 임의로 바꾸지 않는다.

## 1. 연구 배경과 범위

- 소프트웨어융합최신기술 Lab2, 학부생 2인 팀. 2026-12-11 10분 발표, 2026-12-14 IEEE 형식 4페이지 논문 제출.
- 대상: ENACT spatial transcriptomics의 weighted-by-area bin-to-cell assignment. bin×gene sparse matrix X와 cell×bin sparse weight matrix W에 대해 Y = W @ X.
- 단일 연결 bin의 가중치는 1, 공유 bin의 가중치는 교차 면적에 기반한다. 연결은 ENACT의 intersects 규칙을 따르며, 면적 0인 경계 접촉이나 다중 연결을 임의 제거하지 않는다.
- 제안: CPU의 공간 전처리 및 스케줄링, FPGA의 가중 기여/누적, 메모리 제약 기반 Cell-cached 스케줄링(그룹화 비교 포함), 가중치 1 bypass, 고정소수점 PE, 데이터 인코딩과 비동기 스트리밍을 검증한다. 구체 인터페이스와 적용 여부는 공동 합의 및 실험 근거에 따른다.
- 실제 FPGA 구현은 필수 아님. 소프트웨어 측정, 모델, HLS 추정/합성, 실제 FPGA 측정은 서로 구별한다. FPGA 성능이나 에너지 이득을 측정한 것처럼 주장하지 않는다.

## 2. 먼저 읽을 문서와 코드

- [README.md](README.md): 프로젝트 범위 및 현재 상태.
- [docs/experiment-plan.md](docs/experiment-plan.md): 실험 목표/순서.
- [docs/environment-and-data.md](docs/environment-and-data.md): 로컬 환경과 데이터 구조 (과거 시점 기록일 수 있음).
- [experiments/README.md](experiments/README.md), [experiments/reproduction.md](experiments/reproduction.md): 실행 및 재현 규칙.
- 해당 experiments/expNNN/README.md: 현재 작업의 세부 명세. src/ 공통 모듈과 기존 실험을 확인하고 재사용.
- results/expNNN/: 검토 가능한 소형 요약 결과. precision_pe/: 팀원 코드 통합 위치이며 미통합 코드를 존재한다고 가정하지 않는다.
- 공식 공동 기록은 [Google Drive 실험 기록](https://docs.google.com/spreadsheets/d/1h_ajsqVRgZDUoHta6z5Ul9aXK-RNBIIt4lev2ZhBpJU/edit). 접근이 없으면 사용자 또는 ChatGPT가 제공한 명세를 사용하고 최신 상태를 추측하지 않는다. 팀원 문서/코드는 승인 없이 수정하지 않는다.
- ENACT 논문: https://doi.org/10.1093/bioinformatics/btaf094 ; upstream: https://github.com/Sanofi-Public/enact-pipeline. 비교한 upstream commit 및 수정 사항은 명시한다.

EXP-001~005는 patch_3_2 초기 분석/실험 및 Windows 로컬 재현 완료, EXP-010~015는 최종 검증 후 main 병합 완료(2026-12-04). EXP-010 PR #2, EXP-011 PR #3, EXP-012 PR #6(667af4f), EXP-013 PR #7(f81caf0), EXP-014 PR #8(fd75831f), EXP-015 [PR #9](https://github.com/MinJuTur/enact-fpga-accelerator/pull/9)(e8fe1594). EXP-015의 처리량 기준은 B3/B0/B/M0, 64 KiB, vectorized Host, 비선점 downstream 우선 및 공유 1슬롯이다. C3/B/M1은 메모리·대역폭 제약 대안이며 F18/I11은 후보이다. [최종 설계](results/exp015/final/design-decision.md)와 [재현](results/exp015/final/handoff.md)을 우선 참고한다. 실제 FPGA 성능·PE 통합은 미검증이며 팀원 EXP-006~009/016~018은 공동 기록을 참고하되 미통합 코드를 가정하지 않는다. 정밀도와 인터페이스의 최종 합의는 별도. 실제 Git 및 공동 기록 상태로 갱신하며 구현/실행 전 완료 처리하지 않는다.

## 3. ChatGPT–Codex 협업 절차

1. ChatGPT와 사용자가 실험 목적, 비교군, 측정/검증 기준을 합의하여 해당 README에 명세를 저장한다.
2. Codex는 작업 시작 시 git status --short --branch, 현재 브랜치 및 HEAD를 확인한다. 사용자 승인 범위에서 fetch하고 변경 없이 fast-forward 가능한 경우만 동기화한다. 기존 로컬 변경/브랜치 분기가 있으면 보존하고 보고한다.
3. 명세의 단계와 중단 조건을 따른다. 환경 확인 → 구현 → 소규모 검증 → 본 측정 → 결과 정리. 한 단계만 요청받으면 다음 단계에 자동 진입하지 않는다.
4. 코드 수정 후 테스트 명령 및 실제 출력, 변경 파일, 실패/미확인 조건을 기록한다. 측정은 검증 통과 후 진행한다.
5. GitHub에 공유할 소형 결과 및 재현 안내를 정리하고 사용자에게 검토를 요청한다. 사용자가 승인하면 해당 브랜치에 commit/push한다. ChatGPT가 해당 브랜치/commit에서 결과를 검토한다. main 병합은 별도 승인.
6. 최종 실험 상태는 사용자/ChatGPT 검토 후 공동 기록에 반영한다. Codex 단독으로 공동 기록을 수정하거나 논문 결론을 확정하지 않는다.

## 4. 로컬 환경 및 데이터 보호

- Windows PowerShell, PyCharm. 기존 .venv (Python 3.14.3, EXP-001~005용)를 보존한다. EXP-010/011에서 검증된 별도 Python 3.11.9 환경을 EXP-012 이후 우선 재사용하고 명시적 python.exe 또는 검증된 인터프리터를 사용한다. 새로운 환경이 필요할 때만 별도로 구성한다.
- 패키지 설치·다운로드, 시스템 Python 설치/삭제, 레지스트리/PATH 변경, 프로젝트 밖 파일 변경은 사전 승인 범위를 따른다. 관리자 권한, 강제 삭제, 환경 무단 변경 금지.
- data-root, counts-npz, output 경로는 CLI/로컬 설정으로 받고 개인 PC의 절대 경로/사용자명/토큰을 하드코딩하지 않는다.
- 전체 ENACT supporting files는 로컬에만 유지. 원본 H5/NPZ/CSV/이미지, 환자 식별 가능 정보, 대형 파생 데이터, 유료 PDF, 인증정보, 개인 경로, 가상환경은 커밋/업로드하지 않는다. .gitignore에만 의존하지 않는다.
- 원본 및 기준 결과 파일은 읽기 전용으로 사용하며 실험 산출물은 별도 경로에 쓴다. 삭제나 덮어쓰기는 승인 없이 하지 않는다. 결과 캐시 재사용으로 실행 시간이 왜곡되지 않도록 한다.

## 5. 실험 및 코드 원칙

- 기존 실험과 src/ API를 최대한 재사용하되 동작을 깨는 리팩터링 금지. 공통 로더가 전처리/검증을 한 번에 수행하면 필요한 단계 경계를 분리하여 중복 계산을 피하고 기존 테스트로 호환성을 검증한다.
- 동일 입력, ID 및 feature 위치, 가중치 규칙, dtype, 출력 범위, 환경을 통제한다. float64 기준을 먼저 검증하고 정수 PE는 합의된 비트 정확 기준을 사용한다. 입력 누락/중복/비정상 수치/기준 불일치를 숨기지 않는다.
- 실행 명령, patch/gene 범위, 입력 fingerprint(원본 데이터 자체 제외), CPU/RAM/OS, Python/패키지 버전, 스레드 환경, seed(해당 시), Git SHA 및 working tree 상태를 기록한다. Windows working tree와 Git blob의 줄바꿈 차이는 구분하여 기록하고 기존 해시를 덮어쓰지 않는다.
- 시간/메모리 측정값과 모델 예측을 분리. 반복별 원시 소형 측정과 집계 방법, 단위, 실패, 차이 원인을 남긴다. 수치를 억지로 기존 기록에 맞추거나 미실행 결과를 만들지 않는다.
- 예상 이득이 작거나 가설이 기각되어도 결과를 그대로 보고한다. 알고리즘/비교 조건을 바꾸려면 근거를 정리하고 합의한다.

## 6. Git 및 인수인계

- 실험별 브랜치(예: exp/010-profiling)를 사용. git reset --hard, clean -fd, force push, 무단 main 변경 금지. 사용자 작업을 덮어쓰지 않는다.
- git status --short, git diff, git diff --cached --stat 및 실제 staged 파일 확인. git add . 대신 필요한 경로만 명시한다.
- 완료/중단 시 보고: 실험 ID와 단계, 브랜치/commit SHA(미커밋이면 명시), 변경 파일, 실행 명령/검증 여부, 결과 경로, 실제 결과 요약, 남은 문제 및 다음 조치. 실패 로그는 개인 정보 제거 후 필요한 부분만 남긴다.
- 구현 전에는 명세/예정으로, 일부 검증만 끝나면 그 범위만 표시한다. 사용자가 요청하지 않은 팀원 문서 수정, 다른 실험 변경, 가정의 확정은 하지 않는다.
