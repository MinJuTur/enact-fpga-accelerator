# README 갱신 초안 (Phase 9 검토용)

아래 블록은 저장소 `README.md`의 EXP-019 절과 `experiments/exp019/README.md` 첫머리에 넣을 초안이다. 현재 README는 수정하지 않았다.

---

## EXP-019: precision and PE-interface integration (software functional model)

Status: software functional verification and logical architecture comparison completed. No HLS, RTL, synthesis or FPGA board measurement. Independent C4 accuracy check is blocked (historical scoring protocol unavailable).

**What it does.** Integrates the cell-ordered B3 schedule, B0/C3 input formats, Route B and the EXP-015 asynchronous host model with an independently reimplemented fixed-point PE (unity bypass, integer multiply, saturating accumulation, sticky overflow). It compares three PE-to-accumulator interfaces (A cell-level, B/C key-level) under one cost ledger in a 64 KiB logical SRAM budget.

**Final recommendation (current scope).** Interface A with a bounded 4,096-slot hash accumulator (3,072 active entries) and a presence-bitmap canonical CSR drain. Default A/F18/B0/M0/4B. Alternates are A/F18/C3/M1/4B, A/F23/B0/M0/8B and A/F23/C3/M1/5B. See `results/exp019/phase8b/final-architecture-spec.md`.

**Key results** (same tissue, Visium HD human colorectal):
- ENACT FP64 reference reproduced on 42/42 patches. F18 is the smallest fraction width meeting C1–C3 on all 42 patches (714 conditions).
- 162 sealed holdout conditions bit-exact. The bounded-index A is bit-exact on 36 development and 54 holdout conditions (post-hoc). Its logical SRAM peak is 51.2–54.0 KB, and no spill occurred.
- In the conditional model, A has the shortest prepared makespan in all eight sealed scenarios. Host stages are the bottleneck. These times are model values, not board measurements.

**Reproduce.** Python 3.11.9, numpy 1.26.4, scipy 1.13.1, pandas 2.2.2, shapely 2.0.5, h5py 3.11.0, anndata 0.10.8, psutil; BLAS threads = 1. Create `results/tmp/` before running tests (it is git-ignored). Unit tests: `python -m unittest` over `experiments/*/test*.py` (173 tests with the published results; 151 run from code only). Data-dependent runs need the ENACT supporting files passed by `--data-root`. They are not part of this repository. See `results/exp019/phase8b/reproducibility-guide.md`.

**Not included.** Raw ENACT data, raw per-condition checkpoints (`results/tmp/`), the private PE reference, and large derived files.

---

## 커밋 범위 제안 (사용자 승인 전, 실행하지 않음)

1. `experiments/exp019/` 소스·프로토콜·테스트 (`__pycache__` 제외).
2. `results/exp019/phase1a`~`phase8b` 요약 결과, 단 `phase2b/error-cases.csv`(95.7 MB)는 제외하거나 요약 대체.
3. 필요하면 `.gitignore`에 `results/exp019/phase2b/error-cases.csv`를 추가 (또는 `.git/info/exclude`).

메시지 제안: `EXP-019: integrated precision/interface study, bounded-index A, final audit (software model only)`

브랜치 제안: AGENTS.md 규칙에 따라 `exp/019-integration` 같은 실험 브랜치에서 커밋하고 main 병합은 별도 승인.
