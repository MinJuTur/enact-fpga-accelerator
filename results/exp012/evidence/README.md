# EXP-012 휴대형 분석 근거

[index.json](index.json)의 키는 역사적 상대 경로이고, 각 항목의 path는 이 디렉터리에서 읽을 파일이다. SHA-256은 현재 보존 바이트와 역사적 원본을 구분해 기록한다. 정상 종료 125건의 ID, case JSON, 입력 audit, scenario status 및 Phase 4 재사용 manifest를 포함한다.

- phase4 및 phase5는 분석이 읽는 기록만 담는다. 각 case가 capacity, format, 이벤트 ledger, 독립 검증 및 CSR 해시의 근거가 된다.
- phase4/workers/sensitivity-05의 부분 JSON은 저장 실패 기록이다. sensitivity-05-review.txt는 절대 경로를 제거한 검토 사본이다. 정상 완료 P4-079는 retry 기록이다. [원본·사본 해시와 변환](../reproducibility/phase6-corrections.json)
- exp011/patch_metrics.csv는 원본 생물학적 데이터가 들어 있지 않은 집계 통계다. 기존 Git 파일과 내용이 같고 Phase 6 당시 CRLF 바이트를 정확히 보존하기 위해 복사했다.
- legacy-phase1은 실제 B0 재실행용 지문과 기준 결과다. 실행 시 별도의 로컬 ENACT_sample이 필요하다.

과거 ZIP 해시와 도구 해시는 [Phase 6 provenance](../source-hashes.json)에 있다. 휴대형 분석은 index에서 검증한 근거만 읽고 이전 ZIP이나 임시 결과에는 접근하지 않는다.
