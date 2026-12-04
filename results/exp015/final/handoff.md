# EXP-015 최종 인수인계

[요약 및 감사](summary.md) · [설계 결정](design-decision.md) · [주장과 근거](claims-and-evidence.md) · [공동 기록 및 개인 문서 초안](research-drafts.md)

## 원본 데이터 없이 재현

Python 3.11.9 및 기존 EXP-010 실험 의존성을 사용한다. 격리 소스 복사본에서 실행한다. Phase 6는 압축 근거를 상대경로로 검증한 뒤 비어 있는 results/tmp에 푼다. Phase 3의 원시 Host→투영 조합, Phase 4/5의 조건부 이벤트 모델과 최종 CSV/SVG를 계산한다. 보존된 Host 실측, FPGA 조건부 모델, 물리 계측을 각각 구분한다.

```powershell
$py = Read-Host '검증된 Python 3.11.9 가상환경의 python.exe 전체 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$isolated = Join-Path (Get-Location) "results/tmp/exp015-repro-$stamp"
New-Item -ItemType Directory -Path $isolated | Out-Null
Copy-Item experiments,src -Destination $isolated -Recurse
New-Item -ItemType Directory -Path (Join-Path $isolated 'results') | Out-Null
Copy-Item results/exp011,results/exp012,results/exp013,results/exp014,results/exp015 -Destination (Join-Path $isolated 'results') -Recurse
Push-Location $isolated
try {
    & $py -B -m experiments.exp015.phase6 replay --output replay
    if ($LASTEXITCODE -ne 0) { throw 'EXP-015 replay failed' }
    $modules = Get-ChildItem experiments -Directory |
        Where-Object Name -In @('exp010','exp011','exp012','exp013','exp014','exp015') |
        ForEach-Object {
            Get-ChildItem $_.FullName -Filter 'test*.py' -File |
                ForEach-Object { 'experiments.' + $_.Directory.Name + '.' + $_.BaseName }
        }
    & $py -B -m unittest $modules
    if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed' }
} finally { Pop-Location }
```

결과는 격리 폴더의 replay/publication, replay/phase4, replay/phase5/evaluation에 나온다. 재현 명령은 이전에 만든 격리 결과를 덮어쓰지 않는다. 원본 Host 타이밍과 CPU 배치를 다시 측정해야 할 때는 [실험 README](../../../experiments/exp015/README.md)의 각 Phase 명령을 사용한다. 실제 측정의 시간은 반복에 따라 달라진다.

## 논문 및 발표 산출물

- [워크로드](workloads.csv), [Host 양자화](host-vectorization.csv), [장치 설정](device-assumptions.json), [B0 기본](baseline-b0.csv), [B0/C3·슬롯·메모리 비교](performance.csv), [CPU worker](cpu-measured.csv), [대역폭 민감도](link-dram-sensitivity.csv).
- [Host 실측](host-vectorization.svg), [형식과 장치 투영](format-tradeoff.svg), [원본·prepared 경계](overlap-by-boundary.svg), [CPU 실측과 FPGA 모델](cpu-vs-fpga.svg), [제한된 대역폭](bandwidth-crossing.svg). SVG는 벡터 원본이며 Phase 6 코드에서 재생성한다.
- [최종 파일 해시](manifest.json), [보존 아카이브 목록](../evidence/manifest.json), [원시 근거 ZIP](../evidence/evidence.zip). ZIP은 원래 타이밍, 정확성 JSON, 설정, 이벤트·모델 근거 및 두 최초 중단 실행까지 포함한다. 공개 기존 소스의 LF-normalized 해시와 EXP-015 원시 파일 해시는 별도다.

## GitHub 검토안

커밋 메시지 제안은 **Add EXP-015 system evaluation and replay evidence**다.

PR 제목 제안은 **EXP-015 CPU–FPGA streaming evaluation and reproducible results**다.

PR 본문 초안

> EXP-015의 CPU/FPGA Host 경로, 동기·비동기 조건부 모델, 개발 4패치 및 보류 5패치의 원시 근거와 재생성 코드를 추가합니다. 기본 B0 구조는 보류 nominal에서 prepared-input 처리량이 개선됐고, 원본 파일 경계에서 중첩 효과가 작았습니다. CPU 2/4 worker 실측은 대표 FPGA 모델보다 빨랐습니다. C3는 용량·대역폭 조건의 대안으로 보존합니다. 108개 회귀 테스트 및 원본 없는 격리 소스 재실행을 확인했습니다. 실제 장치 성능 및 통합 RTL은 미측정입니다.

사용자 승인 후 .gitignore, .gitattributes, docs/experiment-plan.md, experiments/exp010/assignment.py, experiments/exp012/workload.py, experiments/exp015의 검토된 파일, results/exp015만 목록으로 검토해 스테이징한다. Staged 경로·용량과 diff를 검토한 후 커밋한다. 새 커밋의 별도 checkout에서 압축 검증, 원본 없는 재생성 및 회귀를 확인한 후 사용자 승인 범위에 맞춰 실험 브랜치 push 및 PR을 진행한다. Main 병합은 별도 승인 단계다.
