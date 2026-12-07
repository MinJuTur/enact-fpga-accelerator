import unittest
from types import SimpleNamespace

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.formats import Capacity
from experiments.exp012.validation import independent_csr
from experiments.exp012.workload import Workload

from .bounded_cell_drain import PresenceBitmap
from .bounded_cell_index import (BoundedCellIndex, BoundedCellKernel, bounded_partition, entries_for)
from .integrated_host import audit, encode
from .integrated_kernel import PELayout
from .integrated_output import pack, unpack
from .phase3 import validate
from .test_integration import fixture

CONFIGS = ((18, 4), (23, 5), (23, 8))


def cap_for(layout, entries):
    acc = layout.accumulator(entries)
    return Capacity(256 + acc + 1600, 256, acc, 1024, 256, 128, 128, 64)


def random_prepared(seed, cells=14, bins=9, genes=48, edges=44):
    rng = np.random.default_rng(seed)
    dense = np.where(rng.random((bins, genes)) < 0.45, rng.integers(1, 400, (bins, genes)), 0)
    dense[1, 0] = 65535          # largest count and the lowest gene ordinal
    dense[2, genes - 1] = 7      # highest gene ordinal
    dense[3] = 0                 # empty X row
    x = csr_matrix(dense.astype(np.int64))
    x.sort_indices()
    weights = rng.choice([1.0, 1.0, 0.0, 0.5, 1e-9, 1 - 1e-9, 0.123456789, 0.987654321], edges)
    pairs = rng.permutation(bins * (cells - 2))[:edges]
    work = Workload(x, pairs // (cells - 2), pairs % (cells - 2), weights, cells)
    return SimpleNamespace(work=work, xy=np.column_stack((np.arange(bins), np.zeros(bins))))


def run_case(prepared, f, w, fmt, *, slots, entries, memory="M0"):
    layout = PELayout(f"F{f}", width=w)
    data, order, _, _ = encode(prepared, f, fmt)
    audit(data, prepared, order, f)
    kernel = BoundedCellKernel(data, f, w, memory, slots=slots, cap=cap_for(layout, entries), events=True)
    result = kernel.run()
    shape = (prepared.work.cell_count, prepared.work.counts.shape[1])
    gold = independent_csr(prepared.work, order, f"F{f}", "value")[0]
    output = pack(result["csr"], shape, f, w)
    validate(unpack(output, shape, f, w), gold)
    return kernel, result


class BoundedCellTests(unittest.TestCase):
    def test_random_workloads_match_oracle_without_spill(self):
        for seed in range(1, 5):
            prepared = random_prepared(seed)
            for f, w in CONFIGS:
                for fmt in ("B0", "C3"):
                    with self.subTest(seed=seed, f=f, w=w, fmt=fmt):
                        kernel, result = run_case(prepared, f, w, fmt, slots=128, entries=48)
                        ledger = kernel.index_ledger()
                        self.assertEqual(kernel.spilled_cells, [])
                        self.assertEqual(ledger["inserts"], len(result["csr"]["indices"]))
                        self.assertEqual(ledger["drain_entries"], ledger["inserts"])
                        self.assertEqual(ledger["drain_clears"], ledger["inserts"])
                        self.assertEqual(ledger["hits"] + ledger["inserts"], ledger["contributions"])
                        self.assertGreaterEqual(ledger["lookup_probes"], ledger["contributions"])
                        kernel.cell_index.assert_empty()

    def test_small_table_collisions_and_unsorted_input(self):
        collided = 0
        for seed in range(5, 9):
            prepared = random_prepared(seed)
            for f, w in CONFIGS:
                kernel, _ = run_case(prepared, f, w, "B0", slots=64, entries=40)
                collided += kernel.index_ledger()["max_probe"] > 1
        self.assertGreater(collided, 0)

    def test_entry_limit_boundary_and_external_spill(self):
        genes = 12
        dense = np.zeros((3, genes), dtype=np.int64)
        dense[0, :8] = np.arange(1, 9)       # 8 genes
        dense[1, :7] = np.arange(2, 9)       # 7 genes, reuses bin pattern
        dense[2, 4:6] = 3
        x = csr_matrix(dense)
        work = Workload(x, np.array([0, 1, 2]), np.array([0, 1, 2]), np.array([0.5, 1.0, 0.25]), 3)
        prepared = SimpleNamespace(work=work, xy=np.column_stack((np.arange(3), np.zeros(3))))
        for f, w in CONFIGS:
            layout = PELayout(f"F{f}", width=w)
            kernel, result = run_case(prepared, f, w, "B0", slots=16, entries=7)
            self.assertEqual(entries_for(layout, cap_for(layout, 7).accumulator), 7)
            self.assertEqual(kernel.spilled_cells, [0])     # the 8-gene cell spills, the 7-gene cell fits
            self.assertEqual(kernel.index_ledger()["flushes"], 0)  # a fresh cell sees 8 > 7 only through the pre-check
            self.assertEqual(result["csr"]["indptr"], [0, 8, 15, 17])
            self.assertEqual(kernel.external_segments, 1)
            kernel, _ = run_case(prepared, f, w, "C3", slots=16, entries=8)
            self.assertEqual(kernel.spilled_cells, [])

    def test_spill_after_resident_rows_flushes_the_index(self):
        dense = np.zeros((2, 20), dtype=np.int64)
        dense[0, :4] = 5
        dense[1, 4:12] = 9
        work = Workload(csr_matrix(dense), np.array([0, 1]), np.array([0, 0]), np.array([1.0, 0.5]), 1)
        prepared = SimpleNamespace(work=work, xy=np.column_stack((np.arange(2), np.zeros(2))))
        for f, w in CONFIGS:
            kernel, result = run_case(prepared, f, w, "B0", slots=16, entries=8)
            ledger = kernel.index_ledger()
            self.assertEqual(kernel.spilled_cells, [0])
            self.assertEqual(ledger["flushes"], 1)
            self.assertEqual(ledger["flush_entries"], 4)
            self.assertEqual(ledger["flush_clears"], 4)
            self.assertEqual(result["csr"]["indptr"], [0, 12])
            kernel.cell_index.assert_empty()

    def test_saturation_and_sticky_overflow(self):
        prepared = fixture()
        cap = Capacity(1912, 256, 56, 1024, 256, 128, 128, 64)
        for f, w in CONFIGS:
            data, order, _, _ = encode(prepared, f, "B0")
            kernel = BoundedCellKernel(data, f, w, "M0", slots=8, cap=cap)
            result = kernel.run()
            self.assertTrue(result["csr"]["overflow"][0])
            self.assertEqual(result["csr"]["indptr"], [0, 6, 6, 6, 10, 10])
            gold = independent_csr(prepared.work, order, f"F{f}", "value")[0]
            validate(unpack(pack(result["csr"], (5, 6), f, w), (5, 6), f, w), gold)

    def test_index_arithmetic_equals_layout_arithmetic(self):
        rng = np.random.default_rng(3)
        for f, w in CONFIGS:
            layout = PELayout(f"F{f}", width=w)
            index = BoundedCellIndex(layout, slots=32, max_entries=24, genes=64)
            expected = {}
            entry = np.dtype([("gene", "<u4"), ("count", "<u2")])
            for _ in range(60):
                genes = np.sort(rng.choice(64, size=int(rng.integers(1, 6)), replace=False))
                row = np.zeros(len(genes), dtype=entry)
                row["gene"], row["count"] = genes, rng.choice([1, 100, 65535], len(genes))
                word = int(rng.choice([0, 1, 777, 1 << (f - 1), (1 << f) - 1, 1 << 24, 2 << 24]))
                weight = layout.encode(word & 0x3ffffff)
                if weight.exact or weight.rounded:
                    weight = layout.encode((word & 0x3000000) or (1 << 24))
                if len(expected) + len(row) > 24:
                    break
                for g, x in zip(row["gene"].tolist(), row["count"].tolist()):
                    p = layout.product(x, weight)
                    if p:
                        expected[g] = layout.accumulate(expected.get(g, (0, False)), p)
                index.apply(row, weight)
            self.assertEqual(index.drain(), sorted(expected.items()))
            index.assert_empty()

    def test_presence_bitmap_scan_order_and_clear(self):
        bitmap = PresenceBitmap(200)
        for gene in (199, 0, 64, 63, 130):
            bitmap.set(gene)
        genes, words, nonzero = bitmap.scan()
        self.assertEqual(genes, [0, 63, 64, 130, 199])
        self.assertEqual((words, nonzero), (4, 4))
        bitmap.clear()
        self.assertEqual(bitmap.population(), 0)

    def test_partition_stays_inside_the_64_kib_budget(self):
        for memory in ("M0", "M1"):
            for f, w in CONFIGS:
                layout = PELayout(f"F{f}", width=w)
                cap, detail = bounded_partition(memory, layout)
                self.assertEqual(cap.total, 65536)
                self.assertEqual(cap.cache + cap.accumulator + cap.reserve, 65536)
                self.assertEqual(entries_for(layout, cap.accumulator), 3072)
                self.assertEqual(detail["table_bytes"], 4096 * (32 + layout.state_bits) // 8)
                self.assertLessEqual(detail["fixed_index_bytes"], detail["original_accumulator_bytes"])
                self.assertGreater(detail["unused_accumulator_bytes"], 0)
        self.assertEqual(bounded_partition("M0", PELayout("F18", width=4))[1]["table_bytes"], 31744)
        self.assertEqual(bounded_partition("M0", PELayout("F23", width=8))[1]["table_bytes"], 34304)


if __name__ == "__main__":
    unittest.main()
