# Abstract draft (English, for the IEEE paper)

Status: draft for the authors' review. Scope words such as "functional model", "conditional model" and "post-hoc" must be kept.

---

**Integrating fixed-point precision and cell-level accumulation for ENACT bin-to-cell aggregation: a functional-model study under a 64 KiB on-chip budget**

ENACT assigns Visium HD bins to segmented cells by an area-weighted sparse product Y = W·X. We combine two prior designs, a cell-ordered memory schedule with host-side preprocessing and a fixed-point processing element with saturating accumulation, into one logical accelerator architecture, and compare three PE-to-accumulator interfaces under one cost ledger: cell-level completion (A) and two key-level early-release designs (B, C). On 42 patches of one human colorectal sample, an independent reimplementation reproduced the ENACT FP64 reference structure on 42/42 patches. A sweep over F8–F24 (714 conditions) showed that F18 is the smallest fraction width meeting three numeric criteria on all patches. The application-level criterion (C4) could not be reproduced and remains open. In a pre-registered evaluation on 6 held-out patches (162 conditions), all candidates were bit-exact. An audit then found that the cell-level design had no priced gene index or ordering. We added a bounded 4,096-slot hash accumulator with a presence-bitmap drain. It stayed bit-exact on 36 development and, in a post-hoc check, 54 held-out conditions, with a logical SRAM peak of 51.2–54.0 KB. Mean probe length was 1.10 (maximum observed 31), and no capacity spill occurred. External traffic did not change. Against the evaluated key-level implementations, A used 18.8% less expanded logical DRAM than B and 78.3% less than C at F18. In a conditional system model with measured host stages, A had the shortest makespan in all eight sealed scenarios, and the host stages dominated. These results come from a Python functional model and a conditional performance model on a single tissue. They do not include synthesis, board measurements or energy, and the SRAM advantage depends on the B/C index design that was evaluated.

---

Numbers and their sources: `final-research-report.md` (sections 3, 10–12), `final-candidate-comparison.csv`, `final-precision-comparison.csv`.

Wording to avoid: "accelerates", "x-fold speed-up", "energy-efficient", "validated on independent patients", "passes all accuracy criteria", "optimal interface".
