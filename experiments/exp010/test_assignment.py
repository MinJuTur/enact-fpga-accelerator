"""Targeted EXP-010 regression fixtures."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd
from scipy import sparse
from shapely import box

from .assignment import assign
from .run import assignment_hashes
from .validation import independent_output, reference_output


class AssignmentTests(unittest.TestCase):
    def test_worker_output_hashes_compare_raw_csv_bytes(self):
        runs = [("B", True), ("A", False)]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for worker in ("001-B", "002-A"):
                (root / worker).mkdir()
                (root / worker / "assignment.csv").write_bytes(b",gene\r\n0,7.0\r\n")
            result = assignment_hashes(root, runs)
            self.assertTrue(result["all_outputs_identical"])
            self.assertEqual(result["runs"][0], {
                "run_id": 1, "method": "B", "warmup": True,
                "sha256": sha256(b",gene\r\n0,7.0\r\n").hexdigest(),
                "matches_first_run": True,
            })
            (root / "002-A" / "assignment.csv").write_bytes(b",gene\n0,7.0\n")
            result = assignment_hashes(root, runs)
            self.assertFalse(result["all_outputs_identical"])
            self.assertFalse(result["runs"][1]["matches_first_run"])

    def test_reference_omits_only_unconnected_cells(self):
        cells = pd.DataFrame({"id": ["unconnected", "connected"]})
        with TemporaryDirectory() as directory:
            paths = {name: Path(directory) / f"{name}.csv" for name in ("lookup", "reference")}
            pd.DataFrame({"id": ["connected"], "num_unique_bins": [1]}).to_csv(paths["lookup"])
            pd.DataFrame({"gene": [7.0]}).to_csv(paths["reference"])
            target, lookup, omitted = reference_output(
                paths, cells, pd.Index(["gene"]), np.array([1]),
            )
            np.testing.assert_array_equal(target.toarray(), [[0.0], [7.0]])
            self.assertEqual(lookup.num_unique_bins.tolist(), [0, 1])
            self.assertEqual(omitted, 1)
            with self.assertRaisesRegex(ValueError, "omits cells with spatial connections"):
                reference_output(paths, cells, pd.Index(["gene"]), np.array([0, 1]))

    def test_unequal_areas_and_boundary_touch(self):
        bins = pd.DataFrame({
            "index": ["first_unique", "shared", "unconnected"],
            "geometry": [box(0, 0, 1, 1).wkt, box(2, 0, 4, 1).wkt, box(8, 0, 9, 1).wkt],
        })
        cells = pd.DataFrame({
            "id": ["z", "a", "touch", "unconnected"],
            "geometry": [box(0, 0, 0.5, 1).wkt, box(2, 0, 3, 1).wkt,
                         box(4, 0, 5, 1).wkt, box(10, 0, 11, 1).wkt],
        })
        counts = sparse.csr_matrix([[2., 4.], [3., 5.], [6., 7.]])
        expected = [[2., 4.], [3., 5.], [0., 0.], [0., 0.]]
        for method, evaluated in zip("ABC", [3, 2, 2]):
            with self.subTest(method=method):
                result = assign(method, bins, cells, counts, {})
                np.testing.assert_array_equal(result.matrix.toarray(), expected)
                self.assertEqual(len(result.weights), 3)
                self.assertEqual(np.count_nonzero(result.weights == 0), 1)
                self.assertEqual(result.area_evaluations, evaluated)
        np.testing.assert_array_equal(independent_output(bins, cells, counts).toarray(), expected)

    def test_no_connected_bins(self):
        bins = pd.DataFrame({"index": ["b"], "geometry": [box(0, 0, 1, 1).wkt]})
        cells = pd.DataFrame({"id": ["c"], "geometry": [box(2, 0, 3, 1).wkt]})
        for method in "ABC":
            with self.subTest(method=method):
                result = assign(method, bins, cells, sparse.csr_matrix([[1.]]), {})
                self.assertEqual(result.matrix.shape, (1, 1))
                self.assertEqual(result.matrix.nnz, 0)
                self.assertEqual(result.area_evaluations, 0)
