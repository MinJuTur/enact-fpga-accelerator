# EXP-019 Phase 4 인수인계

공통 A 실행의 경계는 B3 edge 소비, 유효 기여 발행, 정수 갱신 commit, cell 종료, canonical 행 전달과 메모리 해제다. B/C를 추가할 때는 실제 발행 순서와 q=0 정책을 적용한 뒤 key last를 생성한다. B는 key record의 방출·해제, C는 key 결과를 유한 행 버퍼로 인계하는 시점을 비교한다. Key lookup/free list, key last 준비·전달, canonicalization, 행 버퍼와 추가 이동을 각 정책에 계상한다. 종료 신호의 전달만으로 미확정 PE 갱신을 해제할 수 없다.

공통 경계로 G0-D0, B3 순서, Route B packet, whole-row LRU, PE 수치, canonical CSR, 64 KiB 및 공유 1-slot을 유지한다. 기존 장부와 새 정책의 증분을 별도 기록한다. 외부 dense spill은 A의 용량 예외 기능이며 후속 정책마다 상태 수명을 검증한다.

C4는 BLOCKED다. 팀의 채점 규약 및 필수 여부 합의, 필요 시 응용 정확성 평가가 남아 있다. F23 5/8 B는 후보로 유지하고, 실제 거래 단위와 SRAM banking·RAW·backpressure·clock/II 및 처리율은 별도 RTL/HLS/장치 근거로 다룬다.
