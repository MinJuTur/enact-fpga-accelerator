"""Independent hand-calculated expectations for Model B."""
import unittest

import numpy as np
from scipy.sparse import csr_matrix

from .formats import Capacity, Layout, direct_eligible
from .whole_cell import Scenario, simulate
from .workload import Workload, schedule


def workload(rows, edges, cells=2, source="assignment_c"):
    return Workload(csr_matrix(rows), np.array([edge[0] for edge in edges], dtype=int),
                    np.array([edge[1] for edge in edges], dtype=int),
                    np.array([edge[2] for edge in edges], dtype=float), cells, source)


def capacity(acc=24, cache=22, staging=6):
    return Capacity(acc + cache + staging + 256 + 128 + 128 + 64, cache, acc, staging, 256, 128, 128, 64)


def representative():
    w = workload([[1, 0], [2, 0], [0, 7], [0, 0]],
                 [(0, 0, 1), (0, 1, 1), (1, 1, 1), (0, 0, 1), (2, 1, 2**-20), (3, 0, 1)])
    return simulate(w, schedule(w), Scenario("B3", capacity(), finish=True, arithmetic="value"), trace=True)


class FormatsTest(unittest.TestCase):
    def test_layouts_and_capacity(self):
        for name, value, bits in (("F18", 4, 30), ("F23", 8, 35), ("FP32", 4, 32)):
            with self.subTest(name=name):
                layout = Layout(name)
                self.assertEqual((layout.x_bytes, Layout(name, True).x_bytes), (6, 8))
                self.assertEqual((layout.value_bytes, layout.state_bits), (value, bits))
                self.assertEqual(layout.edge_bytes, 16 if name == "FP32" else 12)
                self.assertEqual(Layout(name, aligned_edges=True).edge_bytes, 16)
                self.assertEqual(layout.row_metadata(1), 16 if name == "F23" else 12)
                self.assertEqual(layout.row_metadata(2), 16)
                cap = 16 + ((32 + bits)*4096 + 7)//8
                self.assertEqual(layout.pe_width(cap)["word_bits"], {"F18": 50, "F23": 55, "FP32": 64}[name])
        cap = Capacity.partition(64*1024, "1/4", metadata=True)
        self.assertEqual((cap.reserve, cap.cache, cap.accumulator), (1600, 15984, 47952))
        changed = Capacity.partition(64*1024, "1/8", metadata=True, staging=512, fifo=128)
        self.assertEqual((changed.reserve, changed.cache), (960, 8072))

    def test_quantization_and_zero(self):
        for mode, frac in (("F18", 18), ("F23", 23)):
            with self.subTest(mode=mode):
                l = Layout(mode)
                half = 2**(-frac-1)
                exact, rounded = l.encode(1), l.encode(1 - half)
                self.assertEqual((exact.q, exact.exact, exact.rounded), (0, True, False))
                self.assertEqual((rounded.q, rounded.exact, rounded.rounded), (0, False, True))
                self.assertEqual(l.encode(3*half).q, 2)
                self.assertEqual(l.encode(5*half).q, 2)
                self.assertFalse(l.encode(half).active)
                self.assertFalse(l.encode(half).original_zero)
                self.assertTrue(l.encode(0).original_zero)
                with self.assertRaisesRegex(ValueError, "weight"):
                    l.encode(1 + half)
                with self.assertRaisesRegex(ValueError, "weight"):
                    l.encode(float("nan"))

    def test_arithmetic_bound_and_pack(self):
        for mode, bits, frac, product_width, sum_width in (
                ("F18", 29, 18, 34, 35), ("F23", 34, 23, 39, 40)):
            layout = Layout(mode)
            max_state = (1 << bits) - 1
            product = layout.product(65535, layout.encode(1))
            self.assertEqual(product, 65535 << frac)
            self.assertEqual(product.bit_length(), product_width)
            self.assertEqual((product + max_state).bit_length(), sum_width)
            self.assertEqual(layout.accumulate((max_state - 1, False), 1), (max_state, False))
            state = layout.accumulate((max_state - 1, False), 3)
            self.assertEqual(state, (max_state, True))
            encoded = layout.pack(state)
            self.assertEqual(int.from_bytes(encoded, "little"), (1 << (bits + 1)) - 1)
            self.assertEqual(layout.accumulate(layout.unpack(encoded), 0), state)
        fp = Layout("FP32")
        self.assertEqual(fp.unpack(fp.pack(fp.accumulate((0.0, False), fp.product(3, fp.encode(0.5))))),
                         (1.5, False))


class LedgerTest(unittest.TestCase):
    def run_work(self, work, *, cap=None, finish=True, order=None, arithmetic="support"):
        return simulate(work, schedule(work, order), Scenario("B3", cap or capacity(),
                        finish=finish, arithmetic=arithmetic), trace=True)

    def test_representative_ledger_and_occupancy(self):
        r = representative()
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["pcie"], dict(h2d_x=74, h2d_schedule=136, d2h=104))
        self.assertEqual(r["dma_dram"], dict(dma_preload=210, dma_readback=104))
        self.assertEqual(r["accounted_kernel_bytes"], 658)
        self.assertEqual(r["csr"], dict(indptr=[0, 1, 2], indices=[0, 0],
                                       values=[524288, 786432], overflow=[False, False]))
        self.assertEqual(r["live"], dict(resident=0, spilled=0, temporary=0))
        expected = {"input_read": (4, 18, 0), "x_pointer_read": (4, 0, 64),
                    "partial_write": (2, 8, 24), "partial_read": (2, 8, 24),
                    "temp_write": (2, 8, 24), "temp_read": (2, 8, 24),
                    "index_init": (2, 0, 32), "index_read": (6, 0, 96), "index_update": (5, 0, 80),
                    "schedule_read": (6, 0, 72), "final_write": (3, 8, 96)}
        for event, counts in expected.items():
            self.assertEqual(tuple(r["events"][event][key] for key in ("count", "payload", "metadata")), counts, event)
        self.assertEqual(r["events"]["input_read"]["entries"], 3)
        self.assertEqual(r["events"]["adjacent_hit"]["count"], 1)
        self.assertEqual(r["events"]["zero_edge_skip"]["count"], 1)
        self.assertEqual([e["edge"] for e in r["trace"] if e["event"] == "temp_write"], [5, 6])
        self.assertEqual([e["edge"] for e in r["trace"] if e["event"] == "partial_read"], [4, 5])
        steps = r["occupancy_trace"]
        for step in steps:
            self.assertLessEqual(step["resident"] + step["reserved"], 24)
            self.assertLessEqual(step["cache"], 22)
            self.assertLessEqual(step["staging"], 6)
            self.assertLessEqual(step["fifo"], 256)
            self.assertLessEqual(step["io"], 128)
            self.assertLessEqual(step["control"], 128)
            self.assertLessEqual(step["pe"], 64)
            self.assertLessEqual(step["total"], r["capacity"]["total"])
        for edge, acc, cache, staging in [(1, 24, 22, 6), (2, 24, 22, 6), (3, 24, 22, 6),
                                          (4, 24, 22, 6), (5, 24, 22, 0), (6, 0, 22, 0)]:
            end = [step for step in steps if step["edge"] == edge][-1]
            self.assertEqual((end["accumulator"], end["cache"], end["staging"]), (acc, cache, staging))
        self.assertTrue(any(s["event"] == "row_reserve" and s["reserved"] == 24 for s in steps))
        self.assertTrue(any(s["fifo"] == 16 and s["io"] == 16 for s in steps))
        self.assertEqual(steps[-1]["resident"] + steps[-1]["reserved"] + steps[-1]["cache"], 0)

    def test_cache_hit_lru(self):
        w = workload([[1], [1], [1]], [(b, 0, 1) for b in (0, 1, 0, 2, 1)])
        r = self.run_work(w, cap=capacity(cache=44))
        for event, count in (("cache_hit", 1), ("cache_evict", 2), ("input_read", 4)):
            self.assertEqual(r["events"][event]["count"], count)
        self.assertEqual(r["events"]["input_read"]["payload"], 24)
        self.assertEqual(r["events"]["x_pointer_read"]["metadata"], 64)
        self.assertEqual(r["peak"]["cache"], 44)

    def test_oversized_input_and_accumulator(self):
        w = workload([[1, 1]], [(0, 0, 1), (0, 1, 1)])
        for cache, staging, reads in [(22, 6, 2), (28, 6, 1), (0, 12, 1)]:
            r = self.run_work(w, cap=capacity(32, cache, staging))
            self.assertEqual(r["events"]["input_read"]["payload"], 12*reads)
            self.assertEqual(r["events"]["x_pointer_read"]["metadata"], 16*reads)
            self.assertEqual(r["peak"]["accumulator"], 32)
        r = self.run_work(w)
        self.assertEqual((r["status"], r["edge"], r["required_bytes"]), ("infeasible", 1, 32))
        self.assertNotIn("traffic", r)
        self.assertLessEqual(r["peak"]["accumulator"], 24)

    def test_empty_zero_reorder_and_drain(self):
        w = workload([[1], [0]], [(0, 1, 0), (1, 1, 1), (0, 1, 2**-20)], cells=3)
        for finish in (False, True):
            r = self.run_work(w, order=[2, 0, 1], finish=finish, arithmetic="value")
            self.assertEqual(r["csr"], dict(indptr=[0, 0, 0, 0], indices=[], values=[], overflow=[]))
            self.assertEqual(r["events"]["zero_edge_skip"]["count"], 2)
            self.assertEqual(r["events"]["input_read"]["payload"], 0)
            self.assertEqual(r["events"]["final_write"]["metadata"], 96)
            self.assertNotIn("temp_write", r["events"])
            actual_last = [e["edge"] for e in r["trace"] if e["event"] == "cell_finalized"]
            self.assertEqual(actual_last, [3] if finish else ["drain"]*3)
        w = workload([[1], [2]], [(0, 0, 1), (1, 1, 1)])
        r = self.run_work(w, finish=False)
        self.assertEqual(r["csr"]["indptr"], [0, 1, 2])
        self.assertEqual(r["events"]["partial_read"]["count"], 1)
        self.assertEqual(r["events"]["temp_write"]["count"], 2)

    def test_spill_preserves_overflow(self):
        w = workload([[65535], [1]], [(0, 0, 1), (1, 1, 1), (1, 0, 1)])
        r = self.run_work(w, arithmetic="value", finish=False)
        self.assertEqual(r["events"]["partial_read"]["count"], 2)
        self.assertEqual(r["csr"]["values"], [2**29 - 1, 2**18])
        self.assertEqual(r["csr"]["overflow"], [True, False])

    def test_direct_preconditions_and_regions(self):
        self.assertTrue(direct_eligible("ordered_direct_csr", ordered=True, reserved=True))
        self.assertFalse(direct_eligible("ordered_direct_csr", ordered=False, reserved=True))
        self.assertTrue(direct_eligible("direct_if_proven", exact_offsets=True, compatible_layout=True,
                                        unique_final_version=True, reserved=True))
        self.assertFalse(direct_eligible("direct_if_proven", exact_offsets=True, compatible_layout=False,
                                         unique_final_version=True, reserved=True))
        r = representative()
        regions = r["address_regions"]
        self.assertLessEqual(regions["spill"] + r["dram_high_water"]["spill"], regions["temp"])
        self.assertLessEqual(regions["temp"] + r["dram_high_water"]["temp"], regions["output"])

    def test_b1_width_ablation_and_b2_reclassification(self):
        w = workload([[1], [2]], [(0, 0, 1), (1, 1, 1)])
        order = schedule(w)
        a = simulate(w, order, Scenario("B1", Capacity(8, 0, 8), legacy_widths=True))
        b = simulate(w, order, Scenario("B1", Capacity(8, 0, 8), legacy_widths=True, x_width=6, output_width=12))
        self.assertEqual(a["traffic"], dict(input_read=16, partial_read=0, partial_write=0, final_write=16, total=32))
        self.assertEqual(b["traffic"], dict(input_read=12, partial_read=0, partial_write=0, final_write=24, total=36))
        c = simulate(w, order, Scenario("B2", capacity()))
        self.assertEqual(c["events"]["legacy_reclassify"]["count"], 1)
        self.assertEqual(c["events"]["partial_write"]["metadata"], 12)
        self.assertNotIn("temp_write", c["events"])
        self.assertNotIn("csr", c)

    def test_f23_and_fp32_b3_layouts(self):
        w = workload([[1, 0], [1, 2]], [(0, 0, 1), (1, 1, 0.5)])
        for mode, cap, partial, final in (("F23", 33, (8, 16), (24, 100)),
                                          ("FP32", 32, (4, 12), (12, 100))):
            with self.subTest(mode=mode):
                r = simulate(w, schedule(w), Scenario("B3", capacity(acc=cap), Layout(mode, True),
                                                      arithmetic="value"))
                self.assertEqual(r["status"], "ok")
                for event, expected in (("partial_write", partial), ("partial_read", partial), ("final_write", final)):
                    self.assertEqual(tuple(r["events"][event][k] for k in ("payload", "metadata")), expected)
                self.assertEqual(r["csr"]["indptr"], [0, 1, 3])
                self.assertEqual(r["csr"]["indices"], [0, 0, 1])
                self.assertEqual(r["csr"]["values"], [8388608, 4194304, 8388608] if mode == "F23"
                                 else [1.0, 0.5, 1.0])


if __name__ == "__main__":
    unittest.main()
