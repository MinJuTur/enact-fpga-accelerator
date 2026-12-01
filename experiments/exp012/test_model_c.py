"""Model C expectations calculated independently of the simulator."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from .formats import Capacity, Layout
from .key_slot import SlotScenario, build_key_plan, simulate_key_slots
from .run import run_patch
from .test_model_b import capacity, workload
from .validation import validate_csr
from .whole_cell import Scenario, simulate
from .workload import schedule


def one_slot_fixture():
    work = workload([[1, 1], [2, 0], [0, 3]], [(0, 0, 1), (1, 0, 1), (2, 0, 1)], cells=1)
    order = schedule(work)
    config = SlotScenario(capacity(acc=24, cache=0), finish=True, arithmetic="value")
    return work, order, config, simulate_key_slots(work, order, config, trace=True)


class KeySlotTest(unittest.TestCase):
    def test_hand_ledger_and_exact_fit(self):
        work, order, cfg, result = one_slot_fixture()
        self.assertEqual(result["pcie"], dict(h2d_x=68, h2d_schedule=156, d2h=96))
        self.assertEqual(result["dma_dram"], dict(dma_preload=224, dma_readback=96))
        self.assertEqual(result["kernel_dram_total_bytes"], 484)
        self.assertEqual(result["csr"], dict(indptr=[0, 2], indices=[0, 1],
                                            values=[786432, 1048576], overflow=[False, False]))
        self.assertTrue(validate_csr(work, order, cfg, result["csr"])["passed"])
        for name, count, payload, meta in [
            ("contribution_schedule_read", 4, 0, 32), ("index_init", 2, 0, 32),
            ("index_read", 4, 0, 64), ("index_update", 4, 0, 64),
            ("partial_write", 2, 8, 16), ("partial_read", 2, 8, 16),
            ("key_release", 2, 0, 0), ("input_read", 3, 24, 0),
        ]:
            item = result["events"][name]
            self.assertEqual((item["count"], item["payload"], item["metadata"]), (count, payload, meta), name)
        self.assertEqual(result["slots"]["actual"], 1)
        self.assertEqual(result["peak"]["accumulator"], 24)
        self.assertEqual(result["dram_capacity"]["append_high_water_bytes"], 32)
        self.assertTrue(all(v == 0 for v in result["live"].values()))
        self.assertTrue(all(step["total"] <= cfg.capacity.total for step in result["occupancy_trace"]))
        finalize_edges = [step["edge"] for step in result["trace"] if step["event"] == "key_release"]
        self.assertEqual(finalize_edges, [2, 3])

    def test_fifo_lru_victims_and_drain(self):
        work = workload([[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                        [(i, 0, 1) for i in [0, 1, 0, 2, 1, 0]], cells=1)
        order = schedule(work)
        outputs = []
        for policy, first_victim, spills in [("fifo", 0, 2), ("lru", 1, 3)]:
            cfg = SlotScenario(capacity(acc=48), policy=policy)
            result = simulate_key_slots(work, order, cfg, trace=True)
            outputs.append(result["csr"])
            self.assertEqual(result["victim_trace"][0]["key_id"], first_victim)
            self.assertEqual(result["events"]["partial_write"]["count"], spills)
            self.assertEqual(result["events"]["partial_read"]["count"], spills)
            self.assertTrue(all(e["edge"] == "drain" for e in result["trace"] if e["event"] == "final_key"))
        self.assertEqual(*outputs)

    def test_last_zero_and_ordinal_permutation(self):
        w = workload([[1, 0], [1, 1], [0, 0]],
                     [(0, 2, 1), (0, 2, 0), (0, 2, 2**-20), (1, 2, 1-2**-20), (2, 2, 1)], cells=4)
        order = schedule(w, [3, 4, 1, 2, 0])
        cfg = SlotScenario(capacity(acc=48), finish=True, arithmetic="value")
        plan = build_key_plan(w, order, cfg)
        self.assertEqual(plan.words.tolist(), [0, 3, 1])
        self.assertEqual(plan.edge_ptr.tolist(), [0, 2, 2, 2, 2, 3])
        r = simulate_key_slots(w, order, cfg, trace=True)
        self.assertEqual(r["csr"]["indptr"], [0, 0, 0, 2, 2])
        self.assertEqual(r["csr"]["indices"], [0, 1])
        self.assertEqual(r["arithmetic_statistics"], dict(zero_weight=1, quantized_zero=1, exact_unity=2,
                         rounded_unity=1, active_contributions=3, overflowed_keys=0))
        empty = workload([[0]], [], cells=2)
        r = simulate_key_slots(empty, schedule(empty), cfg)
        self.assertEqual(r["csr"]["indptr"], [0, 0, 0])

    def test_overflow_and_fixed_slot_limits(self):
        w = workload([[65535, 0], [0, 1], [1, 0]], [(i, 0, 1) for i in range(3)], cells=1)
        order = schedule(w)
        cfg = SlotScenario(capacity(acc=72), finish=True, arithmetic="value", fixed_slots=1)
        r = simulate_key_slots(w, order, cfg)
        self.assertEqual(r["csr"]["overflow"], [True, False])
        self.assertEqual(r["events"]["partial_read"]["count"], 1)
        self.assertEqual(r["slots"]["actual"], 1)
        for cap, requested in [(23, None), (47, 2)]:
            r = simulate_key_slots(w, order, SlotScenario(capacity(acc=cap), fixed_slots=requested))
            self.assertEqual(r["status"], "infeasible")
            self.assertNotIn("kernel_dram_total_bytes", r)
        with self.assertRaises(ValueError):
            SlotScenario(capacity(), policy="random")
        for budget in (64, 128, 256, 512):
            cfg = SlotScenario(Capacity.partition(budget*1024, "1/4", metadata=True))
            self.assertEqual(cfg.slots["actual"], cfg.capacity.accumulator // 24)
            self.assertEqual(cfg.slots["address_bits"], (cfg.slots["actual"]-1).bit_length())

    def test_seeded_oracle_and_model_b(self):
        rng = np.random.default_rng(173)
        for _ in range(36):
            x = rng.choice([0, 0, 1, 7, 65535], size=(5, 5))
            edges = [(int(b), int(c), float(weight)) for b, c, weight in zip(
                rng.integers(0, 5, 10), rng.integers(0, 3, 10),
                rng.choice([0, 2**-25, 0.5, 1-2**-20, 1], 10))]
            w = workload(x, edges, cells=4)
            order = schedule(w, rng.permutation(len(edges)))
            for mode in ("F18", "F23", "FP32"):
                for arithmetic in ("support", "value"):
                    cap = capacity(acc=96, cache=35)
                    layout = Layout(mode, aligned_x=True)
                    b = simulate(w, order, Scenario("B3", cap, layout, arithmetic=arithmetic))
                    for policy in ("fifo", "lru"):
                        for finish in (False, True):
                            c = SlotScenario(cap, layout, policy=policy, finish=finish,
                                             arithmetic=arithmetic, fixed_slots=2)
                            r = simulate_key_slots(w, order, c)
                            self.assertEqual(r["status"], "ok")
                            self.assertEqual(r["csr"], b["csr"])
                            evidence = validate_csr(w, order, c, r["csr"])
                            self.assertTrue(evidence["passed"])
                            self.assertEqual(r["arithmetic_statistics"], evidence["reference_statistics"])

    def test_shared_input_staging_and_cli(self):
        w = workload([[1, 2], [1, 0]], [(0, 0, 1), (0, 1, 1), (1, 1, 1)], cells=2)
        for staging, cache, reads in ((12, 0, 2), (6, 28, 2), (6, 0, 3)):
            cfg = SlotScenario(capacity(acc=48, cache=cache, staging=staging), finish=True)
            r = simulate_key_slots(w, schedule(w), cfg)
            self.assertEqual(r["events"]["input_read"]["count"], reads)
            self.assertEqual(r["events"].get("adjacent_hit", {}).get("count", 0), int(staging == 12))
            self.assertEqual(r["events"].get("cache_hit", {}).get("count", 0), int(cache == 28))
        args = SimpleNamespace(data_root=Path("."), patch="synthetic", scope="all", schedule="row")
        with (patch("experiments.exp012.run.patch_inputs", return_value={"exp011_match": True}),
              patch("experiments.exp012.run.load_assignment_c",
                    return_value=({"all": w}, np.array([[0, 0], [0, 1]]))),
              patch("experiments.exp012.run.compare_exp011", return_value={"expected_float64_output_nnz": 4})):
            result = run_patch(args, cfg)
        self.assertTrue(result["passed"])
        self.assertTrue(result["output_validation"]["statistics_match"])
        self.assertNotIn("csr", result)
