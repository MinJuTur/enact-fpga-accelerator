# Phase 5 인수인계

기준군 72조건, 동일 분할 36조건, 최적화 12조건과 patch_3_2 대표 재실행 4조건을 Phase 5 근거로 사용한다. 기존 Phase 4 동작을 보존했고, 새 구현은 dirty lookup, B의 packed-coordinate Host 변환, C의 896엔트리 행 버퍼로 분리했다.

- B에서는 직접 테이블 용량을 유지하면서 초기화 접근량을 줄였다. Packed-coordinate 변환의 시간·임시 배열을 기존 변환 반복값과 비교한다. 압축 wire의 바이트 투영은 별도 검증 대상이다.
- C에서는 896엔트리 variant의 행 fallback 감소와 키 spill 증가를 함께 유지한다. 남은 SRAM 여유, RAW, SRAM 포트, 실제 row drain 처리율을 후속 장치 검증 대상으로 둔다. 분할 변경 시 cache trace를 새로 가격화한다.
- F23의 5B와 8B는 논리 정수 결과가 같다. 주 폭을 평가 전에 결정할 때 외부 payload, 64B 구간, packed 처리 비용, dense fallback을 함께 본다. C4 채점 정의와 최종 필수 여부를 확보하기 전 정밀도의 최종 채택은 보류한다.
- CPU FP64 및 Host serial과 조건부 장치 모델은 prepared와 raw를 분리한다. 이전 EXP-015 1/2/4 worker 기록은 병렬 역사 자료로 유지한다. 새 보류 패치와 selection seed는 평가 전에 고정한다.

[결과 요약](summary.md) · [평가 프로토콜 제안](phase6-protocol-proposal.md) · [재현 명령](reproduction.md)
