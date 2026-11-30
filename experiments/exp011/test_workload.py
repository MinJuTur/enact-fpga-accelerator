"""Hand-calculated cases for workload, reference alignment and boundary audit."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd
from scipy import sparse
from shapely import box

from experiments.exp010.assignment import assign
from src.enact_data import select_reference_features

from .inputs import duplicate_details
from .summary import select_patches
from .validation import compare_reference
from .workload import characterize


class WorkloadTests(unittest.TestCase):
    def test_shared_contact_and_empty_rows(self):
        bins = pd.DataFrame({"geometry": [
            box(0, 0, 2, 2).wkt, box(4, 0, 6, 2).wkt,
            box(6, 0, 8, 2).wkt, box(12, 0, 14, 2).wkt,
        ]})
        cells = pd.DataFrame({"geometry": [
            box(0, 0, 1, 2).wkt, box(0, 0, 2, 2).wkt, box(2, 0, 3, 2).wkt,
            box(4, 0, 8, 2).wkt, box(16, 0, 18, 2).wkt,
        ]})
        counts = sparse.csr_matrix([[2, 3], [0, 4], [0, 0], [7, 0]], dtype=np.int32)
        result = assign("C", bins, cells, counts, {})
        metrics, distributions = characterize(cells, counts, result)
        expected = {
            "degree_0_bins": 1, "degree_1_bins": 2, "degree_3_plus_bins": 1,
            "edges": 5, "shared_edges": 3, "contributions": 7,
            "zero_weight_edges": 1, "zero_weight_contributions": 2,
            "nonzero_float64_contributions": 5, "unity_contributions": 3,
            "unique_bin_contributions": 1, "output_nnz": 5,
            "payload_once_4_2_bytes": 18, "payload_replay_4_2_bytes": 42,
            "payload_saved_4_2_bytes": 24, "pair_bin_occurrences": 3,
            "pair_payload_bytes_4_2": 36,
        }
        self.assertEqual({k: metrics[k] for k in expected}, expected)
        self.assertEqual(metrics["shared_bin_fraction_linked"], 1 / 3)
        self.assertEqual(metrics["output_density"], 0.5)
        self.assertEqual(distributions["cell_work"]["min"], 0)
        self.assertEqual(distributions["shared_cell_pair_distance"]["median"], 1.5)
        self.assertEqual(distributions["shared_cell_pair_distance_payload_weighted"]["p90"], 2.0)
        np.testing.assert_array_equal(result.matrix.toarray(),
                                      [[1, 1.5], [2, 3], [0, 0], [0, 4], [0, 0]])

    def test_duplicate_symbols_keep_distinct_full_columns(self):
        names = pd.Index(["duplicate", "unique", "duplicate"])
        counts = sparse.csr_matrix([[1, 2, 3]])
        self.assertEqual(counts.shape[1], len(names))
        np.testing.assert_array_equal(
            select_reference_features(counts, names, pd.Index(["unique"])).toarray(), [[2]],
        )
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            select_reference_features(counts, names, pd.Index(["duplicate"]))

    def test_reference_omits_only_unconnected_cells(self):
        bins = pd.DataFrame({"geometry": [box(0, 0, 1, 1).wkt]})
        cells = pd.DataFrame({"id": ["outside", "inside"], "geometry": [
            box(2, 0, 3, 1).wkt, box(0, 0, 1, 1).wkt,
        ]})
        counts = sparse.csr_matrix([[7]])
        result = assign("C", bins, cells, counts, {})
        with TemporaryDirectory() as temp:
            paths = {role: Path(temp) / f"{role}.csv" for role in ("lookup", "reference")}
            lookup = pd.DataFrame({"id": ["inside"], "num_unique_bins": [1], "num_shared_bins": [0]})
            lookup.to_csv(paths["lookup"])
            pd.DataFrame({"gene": [7.0]}).to_csv(paths["reference"])
            comparison = compare_reference(paths, cells, result, pd.Index(["gene"]), result.matrix)
            self.assertEqual(comparison["errors_above_atol"], 0)
            self.assertEqual(comparison["unconnected_cells_omitted"], 1)
            lookup.assign(id="outside").to_csv(paths["lookup"])
            with self.assertRaisesRegex(ValueError, "omits connected"):
                compare_reference(paths, cells, result, pd.Index(["gene"]), result.matrix)

    def test_boundary_conflicts_distinguish_coordinates_and_geometry(self):
        with TemporaryDirectory() as temp:
            paths = {patch: {"cells": Path(temp) / f"{patch}.csv"} for patch in ("p", "q")}
            first = pd.DataFrame({"id": ["same", "move"], "cell_x": [0, 0], "cell_y": [0, 0],
                                  "geometry": [box(0, 0, 1, 1).wkt] * 2})
            second = first.copy()
            second["geometry"] = ["POLYGON ((0 0, 0 1, 1 1, 1 0, 0 0))", box(1, 0, 2, 1).wkt]
            second.loc[1, "cell_x"] = 1
            first.to_csv(paths["p"]["cells"], index=False)
            second.to_csv(paths["q"]["cells"], index=False)
            details = duplicate_details(paths, "cells", {key: {"p", "q"} for key in first.id})
            self.assertEqual(details["repeated_ids"], 2)
            self.assertEqual(details["coordinate_conflict_ids"], 1)
            self.assertEqual(details["geometry_conflict_ids"], 1)

    def test_selection_breaks_ties_and_excludes_known_patches_from_evaluation(self):
        patches = ["patch_5_0", "patch_3_2", "patch_0_0", "patch_4_0", "patch_1_0", "patch_2_0"]
        rows = [
            dict(patch=patch, bins=1, cells=1, features=1,
                 shared_bin_fraction_linked=.5, contributions_per_cell=1)
            for patch in patches
        ]
        selected = select_patches(rows)
        low = selected["groups"]["shared_bin_fraction_linked"]["low"]
        self.assertEqual(low["ranked_members"], ["patch_0_0", "patch_1_0"])
        self.assertEqual(low["evaluation"], "patch_1_0")
        self.assertIn("patch_3_2", selected["development"])
        self.assertFalse(set(selected["known_patches"]) & set(selected["evaluation"]))
        self.assertFalse(set(selected["development"]) & set(selected["evaluation"]))


if __name__ == "__main__":
    unittest.main()

