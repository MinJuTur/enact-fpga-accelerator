"""Wire and nonoverlapping timing boundary checks for Phase 2A."""
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from experiments.exp010.run import write_csv
from experiments.exp012.workload import Workload, schedule

from .benchmark import accounting, groups_summary
from .host import PreparedPatch
from .output_wire import BITS, HEADER, MASK, SCALE, pack_output, unpack_output
from .phase2b_handoff import checked_timings
from .prepared_benchmark import budget_stats, prepared_signature


class BenchmarkTest(unittest.TestCase):
    def test_output_wire_matches_ledger_and_host_semantics(self):
        shape = (3, 18085)
        fixture = dict(indptr=[0, 2, 2, 3], indices=[0, 18084, 1],
                       values=[1, SCALE, MASK], overflow=[False, False, True])
        raw = pack_output(fixture, shape)
        self.assertEqual(len(raw), 64 + 8 * 4 + 8 * 3)
        self.assertEqual(raw[64:96], struct.pack("<4Q", *fixture["indptr"]))
        self.assertEqual(raw[96:108], struct.pack("<3I", *fixture["indices"]))
        self.assertEqual(raw[108:], struct.pack("<3I", 1, SCALE, MASK | (1 << BITS)))
        timings = {}
        matrix, flags = unpack_output(raw, shape, timings)
        self.assertEqual(matrix.shape, shape)
        np.testing.assert_array_equal(matrix.indptr, fixture["indptr"])
        np.testing.assert_array_equal(matrix.indices, fixture["indices"])
        np.testing.assert_array_equal(matrix.data * SCALE, fixture["values"])
        np.testing.assert_array_equal(flags, fixture["overflow"])
        self.assertEqual(set(timings), {"output_wire_parse", "output_indices",
                                        "output_values_and_flags", "output_csr"})

    def test_output_wire_rejects_malformed_values_and_csr(self):
        shape = (1, 4)
        fixture = dict(indptr=[0, 2], indices=[0, 1], values=[1, 2], overflow=[False, False])
        raw = pack_output(fixture, shape)
        for bad in (raw[:-1], pack_output(fixture | {"indices": [1, 1]}, shape),
                    pack_output(fixture | {"indices": [0, 4]}, shape),
                    pack_output(fixture | {"indptr": [0, 3]}, shape),
                    raw[:HEADER.size+24] + struct.pack("<2I", 1 << 30, 2)):
            with self.subTest(blob=bad), self.assertRaises(ValueError):
                unpack_output(bad, shape, {})
        with self.assertRaises(ValueError):
            unpack_output(raw, (1, 3), {})

    def test_wall_and_repeated_statistics(self):
        self.assertEqual(accounting(100, {"load": 10, "aggregate": 70}),
                         {"wall_ns": 100, "stage_sum_ns": 80, "unattributed_ns": 20})
        with self.assertRaises(ValueError):
            accounting(79, {"load": 10, "aggregate": 70})
        rows = [dict(mode="warmup", path="B", wall_ns=999)]
        rows.extend(dict(mode="core", path="B", wall_ns=x) for x in (10, 15, 11))
        rows.append(dict(mode="csv", path="B", csv_boundary_ns=70))
        summary = {(r["mode"], r["metric"]): r for r in groups_summary(rows, [])}
        self.assertEqual(summary["core", "wall_ns"]["median_ns"], 11)
        self.assertEqual(summary["core", "wall_ns"]["n"], 3)
        self.assertEqual(summary["csv", "csv_boundary_ns"]["n"], 1)

    def test_prepared_signature_detects_weight_and_coordinate_mutation(self):
        work = Workload(csr_matrix([[1]]), np.array([0]), np.array([0]), np.array([1.]), 1)
        xy = np.array([[0, 0]])
        prepared = PreparedPatch(work, xy, *(pd.Index([v]) for v in ("b", "c", "f", "g")))
        order = schedule(work, xy=xy, mode="cell_cached")
        frozen = prepared_signature(prepared, order)
        work.weights[0] = 0.5
        self.assertNotEqual(frozen, prepared_signature(prepared, order))
        work.weights[0] = 1.0
        xy[0, 0] = 2
        self.assertNotEqual(frozen, prepared_signature(prepared, order))

    def test_paired_budget_signs_and_wall_accounting(self):
        report = budget_stats([-2, 0, 5, -1, -4])
        self.assertEqual((report["negative"], report["zero"], report["positive"]), (3, 1, 1))
        self.assertEqual((report["median_ns"], report["min_ns"], report["max_ns"]), (-1, -4, 5))
        with TemporaryDirectory() as temp:
            path = Path(temp)
            keys = [dict(mode="prepared", block=1, path=k) for k in ("cpu", "fpga_prep", "fpga_post")]
            write_csv(path / "timings.csv",
                      [dict(**k, wall_ns=10, stage_sum_ns=7, unattributed_ns=3) for k in keys])
            write_csv(path / "stages.csv", [dict(**k, stage="measure", ns=7) for k in keys])
            self.assertEqual(len(checked_timings(path, "prepared", 1)[0]), 3)
            write_csv(path / "stages.csv", [dict(**k, stage="measure", ns=8) for k in keys])
            with self.assertRaisesRegex(ValueError, "stage accounting"):
                checked_timings(path, "prepared", 1)


if __name__ == "__main__":
    unittest.main()
