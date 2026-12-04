# 연구 주장과 근거

보존 아카이브의 원본 경로는 [evidence manifest](../evidence/manifest.json)에 나온 상대경로다. 장치 비교는 고정 조건의 모델 추정이며, CPU와 Host 비교에는 실측을 쓴다.

| 주장 | 판정 | 범위·수치·반례 | 원본 |
|---|---|---|---|
| B3가 기존 스케줄 대비 메모리 접근에 유리 | 지지 | EXP-013 동일 조직 보류 완전 비교 8/8에서 논리 트래픽 최저. 두 64 KiB 용량 제외 조건은 별도. 물리 DRAM 시간은 미측정. | [EXP-013 감사](../../exp013/final-summary.md) |
| C3가 H2D 패킷과 논리 kernel DRAM을 절감 | 지지 | 보류 B0/M1 대비 64 KiB에서 24.85 MB와 29.60 MB 감소. 패킷 및 논리 장부 근거. | [형식 표](format-tradeoff.csv), exp015-phase5/evaluation/verified-join.csv |
| C3가 전체 시스템을 가속 | 부분 지지 | 보류 64 KiB prepared 공유 2슬롯은 nominal에서 +43.74 ms, PCIe/DRAM 0.5/1 GB/s에서 −5.62 ms. 원본 파일 nominal에서도 B0가 빨랐다. | exp015-phase5/evaluation/design-effects.csv |
| 벡터화가 Host 준비 오버헤드를 절감 | 지지 | Phase 2C 개발 4/4에서 edge-only 및 전용 준비 개선. Edge 중앙값 115.08–448.91 ms → 1.46–6.96 ms. 보류 바이트 일치 5/5. | [실측 표](host-vectorization.csv), exp015-phase2c-final/compare/ |
| 비동기 중첩이 처리량 개선 | 부분 지지 | 보류 B0 기본 nominal 공유 1슬롯에서 동기 대비 prepared 1.094배, 원본 1.00052배. 원본 첫 CSR은 19.097→40.694초로 늦어졌다. | [기본 B0 표](baseline-b0.csv), exp015-phase5/evaluation/events.csv |
| 두 번째 슬롯 이득이 비용을 상쇄 | 미지지 | 보류 B0 원본 5.2 ms, prepared 5.5 ms 절감. Peak Host 버퍼 67.52→75.22 MB 및 첫 CSR 지연. 다른 장치 병목과 비용 계약에서는 재평가 가능. | [전체 성능 표](performance.csv) |
| 오프로딩이 최적화 직렬 CPU보다 빠름 | 부분 지지 | 보류 B0 기본 prepared는 기존 직렬 CPU 투영 대비 1.277배, 후보 대비 1.194배. 원본 CPU 1 worker 실측 106.290초, B0 108.472초, C3 109.821초. 개발 C3의 단일 worker 대비 우위는 보류에서 재현되지 않았다. | [CPU 실측](cpu-measured.csv), [기본 B0 표](baseline-b0.csv) |
| 오프로딩이 병렬 CPU보다 빠름 | 미지지 | 보류 CPU 2/4 worker 실측 54.687/36.288초, 대표 B0 투영 108.472초. FPGA 모델은 Host worker 하나를 사용한다. Prepared 병렬 CPU는 미측정. | exp015-phase5/cpu/batch.csv |
| F18/I11이 모든 정확성 요구 충족 | 미지지 | 보류 패킷과 독립 F18 CSR 일치, overflow 0건. 팀원 동일 조직 42패치 C1~C3 42/42, C4 38/42, 5개 세포 마커 판정 차이. | exp015-phase5/host/<patch>/validation.json, [팀원 근거](../../../experiments/exp015/phase4-model.md) |
| 실제 FPGA에서 성능과 자원 구현 가능 | 미검증 | 논리 SRAM 및 이벤트 자원 검산. HLS·RTL 통합, 실제 clock·II·banking·arbitration·DMA 및 물리 DRAM은 후속 검증 필요. | [PE 연결](design-decision.md), [장치 가정](device-assumptions.json) |
