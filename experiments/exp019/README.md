# EXP-019 Phase 1-A 입력 감사

동일한 H5 및 geometry ordinal에서 G0 intersects와 G1 area > 0, D0 Assignment C 분모와 D1 개별 bin 면적을 교차 비교한다. D0는 G0에서 연결된 최소 bin ordinal의 면적이다. G1-D0에서도 이 값을 유지해 두 효과를 분리한다. 각 조건에서 필터 적용 후 bin 연결 수가 1이면 가중치 1을 사용한다.

## 재현

저장소 루트에서 실행한다. 출력은 새 results/tmp 경로를 사용한다.

```powershell
$py = 'C:/dev/venvs/enact-exp010/Scripts/python.exe'
$dataRoot = Read-Host '원본 human_colorectal 경로'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$modules = Get-ChildItem experiments -Directory | Where-Object Name -Match '^exp01[0-5]$' |
    ForEach-Object {
        Get-ChildItem $_.FullName -Filter 'test*.py' |
            ForEach-Object { 'experiments.' + $_.Directory.Name + '.' + $_.BaseName }
    }
& $py -B -m unittest $modules experiments.exp019.test_input_audit
if ($LASTEXITCODE -ne 0) { throw '회귀 실패' }
$run = "results/tmp/exp019-phase1a/$(Get-Date -Format yyyyMMdd-HHmmss)"
foreach ($patch in @('patch_3_2','patch_1_4','patch_1_1')) {
    & $py -B -m experiments.exp019.input_audit --data-root $dataRoot --patch $patch --output "$run/$patch"
    if ($LASTEXITCODE -ne 0) { throw "입력 감사 실패 $patch" }
}
& $py -B -m experiments.exp019.input_audit --data-root $dataRoot --patch patch_3_2 --output "$run/replay"
if ($LASTEXITCODE -ne 0) { throw '대표 재현 실패' }
& $py -B -m experiments.exp019.summarize_audit --runs $run --representative-replay "$run/replay/audit.json" --output "$run/summary"
```

## 수치와 지문 규약

- X는 geometry CSV의 bin 순서로 H5 barcode를 조회한다. H5 feature ordinal과 중복 symbol을 보존한다. CSR 비교는 중복 합산, 열 정렬, 명시적 0 제거를 적용한다.
- ENACT 1,089열 CSV는 lookup의 ID로 geometry ordinal에 정렬하고 round-trip FP64 파싱을 사용한다. lookup에 없는 geometry 행은 0으로 유지한다. 정확한 FP64 차이와 기존 절대 허용치 1e-7을 함께 기록한다.
- F16/F18/F23는 기존 ties-to-even을 재현 가정으로 사용한다. 스트림 지문용 q는 유효 곱셈 계수다. Unity는 scale로 기록한다. 레코드는 little-endian cell u32, bin u32, gene u32, count u16, q u32다. q=0 포함 및 제외 지문을 모두 남긴다.
- 셀 우선 지문은 geometry cell ordinal → geometry bin ordinal → H5 gene ordinal이다. 보고서의 셀 우선 순서를 이 감사에서 구체화한 방식이다. B3는 기존 schedule에 따라 별도 지문을 남긴다.

[결과 요약](../../results/exp019/phase1a/phase1a-summary.md) · [Phase 1-B 인수인계](../../results/exp019/phase1a/handoff.md)
