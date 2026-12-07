"""Small fixtures for geometry policy, canonical products and stream audit."""
import unittest

import numpy as np
from scipy import sparse
import shapely

from .input_audit import build_rule, compare, product, quantize, stream_hashes


class InputAuditTests(unittest.TestCase):
    def test_geometry_and_denominator_effects_are_independent(self):
        bins = shapely.box([0, 4], [0, 0], [2, 8], [2, 2])
        cells = shapely.box([0, 2, 4, 6], [0, 0, 0, 0], [1, 3, 5, 7], [2, 2, 2, 2])
        ci, bi = shapely.STRtree(bins).query(cells, predicate="intersects")
        areas = shapely.area(shapely.intersection(bins[bi], cells[ci]))
        expected = {
            (False, False): [0.5, 0, 0.5, 0.5],
            (False, True): [0.5, 0, 0.25, 0.25],
            (True, False): [1, 0.5, 0.5],
            (True, True): [1, 0.25, 0.25],
        }
        for (positive, per_bin), weights in expected.items():
            with self.subTest(positive=positive, per_bin=per_bin):
                rule = build_rule(bi, ci, areas, shapely.area(bins), positive=positive,
                                  per_bin=per_bin)
                np.testing.assert_array_equal(rule.weights, weights)

    def test_d0_anchor_survives_filter_in_diagnostic(self):
        rule = build_rule(np.array([0, 1, 1]), np.arange(3), np.array([0., 1., 1.]),
                          np.array([2., 4.]), positive=True, per_bin=False)
        np.testing.assert_array_equal(rule.weights, [.5, .5])

    def test_nearest_even_and_unity(self):
        weights = np.array([0, 0.5 / 16, 1.5 / 16, 2.5 / 16, 15.5 / 16, 1])
        np.testing.assert_array_equal(quantize(weights, 4), [0, 0, 2, 2, 16, 16])

    def test_stream_order_content_and_empty_rows(self):
        x = sparse.csr_matrix([[3, 0], [0, 4]])
        rule = build_rule(np.array([0, 1]), np.array([0, 0]), np.ones(2), np.ones(2),
                          positive=False, per_bin=False)
        q = {16: np.array([0, 1])}
        a = stream_hashes(rule, np.array([0, 1]), x, q)
        b = stream_hashes(rule, np.array([1, 0]), x, q)
        self.assertNotEqual(a["f16_all"], b["f16_all"])
        self.assertEqual(a["f16_effective"], b["f16_effective"])
        actual = product(rule, q[16], x, 2)
        np.testing.assert_array_equal(actual.indptr, [0, 1, 1])
        diff = compare(actual, product(rule, np.ones(2), x, 2))
        self.assertEqual(diff["support_symmetric_difference"], 1)
        self.assertEqual(diff["max_abs"], 3)

    def test_out_of_range_weight_is_detected(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            build_rule(np.array([0, 0]), np.array([0, 1]), np.array([2., 0.5]),
                       np.array([1.]), positive=False, per_bin=True)
