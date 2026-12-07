# Phase 9-A 공개 안전성 감사

범위: 로컬 실험 브랜치에 커밋할 파일의 개인 정보, 자격증명, 비공개 자료, 원본 데이터 복제, 대용량 파생 자료, 재배포 범위 검사. 검사 코드는 `experiments/exp019/phase9a_release.py`(`scan`)이고 원시 결과는 Git 제외 경로 `results/tmp/exp019-phase9a/scan.json`에 있다. 검출 값은 이 문서에 옮기지 않았고 경로, 유형, 판단만 적는다.

## 1. 공개 후보 요약

| 항목 | 값 |
|---|---|
| 검사한 파일 | Phase 9-A 산출물을 뺀 442개 (EXP-019 트리 438개 + 갱신하는 저장소 문서 4개) |
| 공개 후보 | 435개 (EXP-019 트리 431개 + 갱신 문서 4개), 약 6.4 MB |
| 최대 단일 파일 | 916,708 B (`results/exp019/phase6b/patch-service-results.csv`) |
| 공개 제외 | 7개 (아래 2절) |
| 최종 목록과 해시 | `release-file-inventory.csv`, `release-manifest.json` (Phase 9-A 산출물을 포함한 최종 파일 수와 합계는 manifest의 `totals`. 이 문서는 자기 자신을 포함한 수치를 적지 않는다) |

소스, 테스트, 프로토콜, 요약 CSV·JSON, 보고서, 그림(SVG)만 후보에 있다. 확장자는 `.py`, `.cpp`, `.md`, `.csv`, `.json`, `.svg`, `.sha256`이다.

## 2. 공개에서 제외한 자료

| 경로 | 크기 | 제외 사유 | 처리 |
|---|---:|---|---|
| `results/exp019/phase2b/error-cases.csv` | 95,677,647 B (744,950행) | 세포 단위 파생 데이터, 대용량. 코드·테스트·그림이 읽지 않는 요약 모듈의 출력물(`summarize_precision.py`가 씀) | 정확한 경로의 ignore 규칙을 `.gitignore`에 추가, 삭제·이동하지 않음 |
| `results/exp019/phase5/environment.json` | 824 B | CPU·RAM·패키지 버전 기록. 개인 식별 정보는 없으나 소유자 확인 전 제외 | 커밋하지 않음. 패키지 버전은 재현 가이드에 공개 |
| `results/exp019/phase6b/environment.json` | 826 B | 같음 | 같음 |
| `results/exp019/phase7/contributions.md` | 3,626 B | Phase 7의 연구 기여 정리. 본문이 "두 연구자의 검토를 거쳐야 한다"고 밝히며 Phase 8-B 문서와 같은 성격 | 커밋하지 않음, 로컬 검토 대상 |
| `results/exp019/phase8b/contributions.md` | 5,920 B | 비공개 보고서에 근거한 연구 기여 서술. 두 연구자의 공식 검토 전(Phase 8-B 통과 기준 13번 PARTIAL) | 커밋하지 않음, 로컬 검토 대상 |
| `results/exp019/phase8b/joint-research-document-draft.md` | 2,514 B | 공동 연구 문서 초안. 공개 범위 미정 | 같음 |
| `results/exp019/phase8b/experiment-record-draft.md` | 2,558 B | 공동 실험 기록용 초안. 공유 기록에 속함 | 같음 |

원래부터 저장소 밖이거나 ignore 대상이어서 후보에 없는 자료: `results/tmp/` 전체(원시 체크포인트, Host JSON, 이번 단계의 스냅샷), `references/exp019_yeji_pe_reference.md`(`.git/info/exclude`), 원본 ENACT H5·CSV, 가상환경, `__pycache__`, `.idea/`. 이 규칙은 바꾸지 않았다. 전체 목록은 `release-excluded-files.csv`.

`error-cases.csv`는 정밀도 집계, 그림, 회귀 테스트의 입력이 아니다. 정밀도 결과는 `precision-sweep.csv`(714행)와 `precision-summary.csv`가 담고 있다. `phase2b/summary.md`와 `phase8b` 일부 문서가 이 파일을 링크하거나 언급하므로 그 링크는 공개 저장소에서 끊어진다(5절).

## 3. 검사 항목과 결과

| 검사 | 결과 |
|---|---|
| Windows 홈 디렉터리(`Users` 경로), 환경변수 이름 | 후보 파일 0건. 감사 스크립트 2개만 패턴 문자열로 포함(값 없음) |
| 이 컴퓨터 이름, 사용자 프로필 경로, 로컬 데이터 폴더 이름(데이터 루트의 경로 구성요소) | 후보 파일 0건 (감사 스크립트의 패턴 정의 제외) |
| 이메일 주소 | 0건 |
| API key, token, password, private key 형식 | 0건 (감사 스크립트의 패턴 정의 제외) |
| IP 주소 | 0건 |
| 비공개 PE 참고 명세 원문 | 40자 이상 연속 구간(공백 제거, 대소문자 무시)이 후보 파일과 겹친 곳 0개. 기존 문서 `docs/experiment-plan.md`의 오래된 한 문장 59자가 참고 명세와 겹치지만 이미 main에 있는 문장이며(공동 기록 안내 문구), 이번에 추가한 줄에는 겹침이 없다 |
| 원본 데이터 복제 | bin·cell barcode 형식, Ensembl ID, ID 열 이름 0건. 패치 지문(SHA-256), 서수, 집계 수치만 있음 |
| 세포·bin 단위 상세 표 | 후보에 없음. 가장 큰 후보는 패치×조건 단위 집계 CSV(최대 916,708 B). `phase1b/smoke-details.json`(2,697 B)은 완전한 4개 행의 기여 수와 지문만 담음 |
| 대용량 파일 | 후보 최대 916,708 B. 2 MB 이상은 `error-cases.csv` 하나뿐이고 제외함 |
| 외부 PDF·유료 자료 | 0건 (`*.pdf`는 ignore 대상) |

### 허용한 검출

| 경로 | 검출 | 판단 |
|---|---|---|
| 14개 문서·manifest (`experiments/exp019/README.md`, `pe_contract.md`, `phase2a`~`phase8a`의 `reproduction.md`·`handoff.md`·`kiro-takeover.md`, `phase2b/manifest.json`) | 가상환경 위치 `C:/dev/venvs/...` | 계정 이름이 없는 공유 환경 위치다. 같은 위치가 이미 병합된 `experiments/exp010/README.md`에 공개돼 있고 기존 감사(`experiments/exp013/reproducibility.py`)도 홈 디렉터리 경로만 개인 경로로 본다. `phase2b/manifest.json`은 threadpoolctl이 기록한 라이브러리 위치다. 봉인·manifest 해시 때문에 수정하지 않음. **소유자 확인 항목** |
| `results/exp019/phase8b/excluded-file-inventory.csv` | `C:/dev/venvs/...` 문자열 | 같음 |
| `experiments/exp019/phase8b_audit.py`, `phase9a_release.py` | 검출 패턴 정의 | 패턴 문자열이며 실제 값이 아님 |

새 Phase 9-A 문서에는 홈 디렉터리나 계정이 들어간 경로가 없다. 가상환경 위치는 위의 허용 검출을 설명하는 부분에만 적었다.

## 4. 재배포와 공개 범위 판단

- 원본 ENACT 데이터는 공개 다운로드가 가능하다는 사실과 재배포 허용을 구분했다. 저장소에는 원본도, 원본에서 복제한 세포·bin 단위 표도 넣지 않는다. 데이터는 `--data-root`로만 받는다.
- 후보 결과는 패치 단위 집계, 조건 단위 비용 장부, 해시, 그림이다. 입력 지문(SHA-256)과 서수만 있고 개별 barcode나 유전자 식별자는 없다.
- 비공개 PE 참고 명세와 김예지의 보고서는 공개하지 않는다. 문서는 그 명세의 SHA-256과 이를 요약한 계약(`pe_contract.md`)만 참조한다. 계약 문서는 겹침 검사에서 원문과 일치하는 구간이 없었다. 계약의 서술이 명세를 충분히 바꿔 적었는지의 판단은 김예지의 확인이 필요하다.
- 팀 기여 서술은 비공개 보고서를 근거로 한다. 별도 기여 문서는 제외했으나 `final-research-report.md`의 2절과 15절, `final-claims-and-evidence.csv`, `README.md`의 EXP-019 항목에 같은 취지의 요약 서술이 있다. 두 연구자의 검토 전이라는 사실을 README와 보고서가 밝힌다. **push 전 확인 항목**.
- `docs/experiment-plan.md`와 README는 공동 기록 URL을 이미 포함한다. 이번에 추가한 줄에는 새 URL이 없다.

## 5. 끊어지는 링크와 제외 파일의 언급 (공개 후에도 남는 항목)

| 문서 | 대상 | 사유 |
|---|---|---|
| `results/exp019/phase2b/summary.md` | `error-cases.csv` (마크다운 링크, 끊어짐) | 제외한 파일 |
| `results/exp019/phase7/summary.md`, `phase8b/summary.md`, `phase8b/handoff.md` 등 | `contributions.md`(Phase 7, 8-B), `experiment-record-draft.md`, `joint-research-document-draft.md` (파일 이름 언급, 링크 아님) | 제외한 파일 |

README, `docs/`, Phase 9-A 문서의 상대 링크는 모두 공개 파일을 가리킨다(`public-reproducibility-audit.md`의 링크 검사). 이전 단계 문서는 manifest 해시 때문에 수정하지 않았다.

## 6. 기존 봉인 산출물에서 발견한 문제와 처리

공개 불가 정보는 발견하지 못했다. 허용한 검출(3절)은 모두 수정하지 않았고, 공개용 별도 요약본은 필요하지 않았다.

## 7. 줄바꿈과 해시 보존

EXP-019 파일은 LF 181개와 CRLF 256개가 섞여 있고 봉인 해시는 작업 트리 바이트 기준이다. 이 PC의 `core.autocrlf=true`와 기존 `.gitattributes`만으로는 커밋 시 CRLF가 LF로 바뀌고 다른 PC 체크아웃에서 LF가 CRLF로 바뀌어 봉인 소스 해시가 깨질 수 있다. 그래서 `.gitattributes`에 `/experiments/exp019/** -text`, `/results/exp019/** -text` 두 줄을 추가해 blob이 작업 트리 바이트와 같게 했다. 스테이징 후 blob 해시와 작업 파일 해시의 일치, 인덱스 체크아웃의 해시 일치, 인덱스 체크아웃에서의 봉인 검증은 커밋 전에 확인했고 결과는 로컬 기록(`results/tmp/exp019-phase9a/`)과 최종 보고에 있다.
