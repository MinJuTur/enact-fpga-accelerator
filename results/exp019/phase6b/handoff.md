# Phase 6-B 인수인계와 Phase 7 입력

## 완료 범위

- 162/162 조건 PASS(기능, 64 KiB 용량, I11 overflow 0, 전체 CSR oracle 일치). 162건 모두 Codex가 실행했고 Kiro는 지문 대조 후 재사용했다.
- 대표 결정적 재실행 7/7 일치(patch_1_5 4건, patch_2_2 3건: 입력 packet, cache, key last, 출력 CSR, 논리 이벤트 장부, 고정 Host 비용 이벤트 지문). 162건 전부를 별도 프로세스로 재실행한 것은 아니다.
- Host/CPU 직렬 실측 6패치 완료(prepared 1+5회, raw 1+2회, BLAS 1스레드, worker 1). 선택적 CPU 병렬 계측은 봉인 규약대로 수행하지 않았다.
- 회귀 162/162 PASS.

## 통과 기준 판정

저장소에는 Phase 6-A의 20개 기준(`results/exp019/phase6a/acceptance.csv`)만 있고 "Phase 6-B 28개 기준" 목록은 찾지 못했다. 이 목록 없이 28개 항목별 판정을 만들지 않았다. 대신 봉인 프로토콜과 승인 지시의 계약 항목을 `acceptance-contract-checks.csv`에 판정했다. 28개 목록이 필요하면 ChatGPT 쪽 원문을 주어야 한다.

## 미확인 사항

- 물리 FPGA 메모리 접근, 포트, banking, RAW, II, 클록, 전력. nominal 모델은 실측이 아니다.
- Phase 6-A 기준 4번(주소 기반 물리 검산)은 PARTIAL 그대로다.
- C4 독립 재현은 BLOCKED다. C1~C3 6패치 PASS(전체 42패치 42/42는 Phase 2-B 보존 근거).
- 보류군은 같은 조직 6패치다.

## Phase 7 착수 가능 여부

Phase 6-B 실행·집계 범위는 완료됐고 Phase 7 입력은 갖춰졌다. 다만 이 결과는 B/C가 개발군 이득을 보류군에서 재현하지 못했음을 보여 주므로(`summary.md`), 최종 아키텍처 선정과 B/C 설계 재검토 방향은 사용자와 ChatGPT의 검토 후 결정할 사항이다. 이 문서는 선정하지 않았고 Phase 7을 시작하지 않았다.

## 재현

`kiro-takeover.md`의 명령을 따른다. 원시 체크포인트는 `results/tmp/exp019-phase6b/frozen`(Git 제외)에 있고, 검토용 요약은 이 폴더에 있다. 대형 원시 데이터와 로컬 경로는 커밋 대상이 아니다.
