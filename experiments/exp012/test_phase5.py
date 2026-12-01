"""Regression checks for the Phase 5 matrix and support comparison."""
from collections import Counter
import unittest

from .phase5 import compare_support, manifest


class Phase5Test(unittest.TestCase):
    def test_required_matrix(self):
        rows = list(manifest())
        self.assertEqual(len({row["id"] for row in rows}), 42)
        self.assertEqual(Counter(row["patch"] for row in rows),
                         {"patch_3_2": 3, "patch_3_5": 13, "patch_5_5": 13, "patch_1_2": 13})
        values = {(row["model"], row["order"], row["budget"]) for row in rows if row["arithmetic"] == "value"}
        self.assertEqual(values, {("temp", "row", 64), ("fifo", "row", 64), ("direct", "cell_cached", 64)})

    def test_support_comparison_preserves_cell_ordinal(self):
        a = dict(indptr=[0, 1, 2], indices=[0, 1])
        b = dict(indptr=[0, 2, 2], indices=[0, 1])
        self.assertEqual(compare_support(a, b, (2, 2)), dict(float64_nnz=2, quantized_nnz=2,
                         lost_float64_keys=1, added_quantized_keys=1))
