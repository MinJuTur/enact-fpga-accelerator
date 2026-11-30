# EXP-011 최종 재현성 검증

로컬과 원격 `exp/011-workload`가 모두 `325ba75b131ede9981dcded5392e33eed2d218b2`를 가리켰고, 검증 실행 중 작업 트리는 깨끗했다. EXP-010 전용 Python 3.11.9 환경을 재사용했으며 패키지 버전은 기존 실행 기록과 일치했다.

## 소스와 결과 무결성

- 전체 실행 metadata의 소스 SHA-256 10개가 로컬 파일의 바이트 해시와 모두 일치했다. Git 내부 사본 10개의 해시는 Windows 작업 트리의 CRLF를 LF로 바꾸면 일치했다. UTF-8 BOM 유무도 파일별로 동일했다. 기존 해시와 소스 파일은 수정하지 않았다.
- 전체 실행 결과 파일 9개가 Git 커밋 및 보존된 원래 로컬 실행 결과와 일치했다. 원래 실행 결과와는 바이트 단위로, Git 내부 사본과는 줄바꿈 정규화 후 비교했다.
- 원본 H5의 SHA-256과 42개 패치의 입력 CSV 168개 크기·SHA-256이 전체 실행 manifest와 모두 일치했다.
- 보존된 결과의 reference/full 각각 42/42 통과, 지표 84행, 미연결 누락 셀 3,786개를 확인했다. 각 패치·모드별 세 payload 표현에서 replay − 1회 읽기 = 절감 바이트가 성립했다. 선정 manifest의 커버리지와 개발·평가 간 중복 여부도 확인했다.

## 최종 커밋 회귀 결과

EXP-011 합성 테스트 5개와 EXP-010 회귀 테스트 4개가 통과했다. EXP-010의 경계 접촉 합성 케이스에서 AnnData가 중복 observation 이름 경고를 출력했고 테스트는 통과했다.

| 검증 | 출력 nnz | 최대 절대 오차 | 1e-7 초과 |
| --- | ---: | ---: | ---: |
| EXP-011 `patch_3_2` reference | 72,166 | 5.68e-14 | 0 |
| EXP-011 `patch_3_2` full | 3,837,945 | 5.68e-14 | 0 |
| EXP-002 `patch_3_2` | 72,166 | 4.01e-13 | 0 |

EXP-011의 검증 JSON, 지표 및 분포는 기존 개발 패치 실행과 전체 실행의 해당 패치 행에 일치했다. EXP-002는 H5에서 NPZ를 새로 추출해 실행했고, 실행 커밋 필드를 제외한 전체 결과가 기존 기록과 일치했다. 소스 로직과 입력, 보존 결과의 동일성이 확인돼 전체 42개 패치 집계는 재실행하지 않았다.

## 재현 명령

저장소 루트에서 `$python`에 EXP-010 가상환경의 Python, `$dataRoot`에 원본 `human_colorectal` 경로, `$out`에 새 로컬 출력 경로를 지정한다.

```powershell
& $python -B -m unittest experiments.exp011.test_workload experiments.exp010.test_assignment -v
& $python -B -m experiments.exp011.run --data-root $dataRoot --patch patch_3_2 --gene-mode both --output-root "$out/patch_3_2"
& $python -B -m src.extract_counts --data-root $dataRoot --patch patch_3_2 --output "$out/counts.npz"
& $python -B -m experiments.exp002.run --data-root $dataRoot --patch patch_3_2 --counts-npz "$out/counts.npz" --output "$out/exp002.json"
```

[소스·결과 해시와 회귀 기록](baseline-verification.json) · [기존 전체 결과](../all/summary.md)
