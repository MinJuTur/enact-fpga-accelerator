import unittest

from .phase8a_fixtures import CASES, run_fixture


class BoundedLimitTests(unittest.TestCase):
    def test_limit_boundary_precheck_and_spill_with_resident_entries(self):
        for f, w, fmt, memory in CASES:
            with self.subTest(f=f, w=w, fmt=fmt, memory=memory):
                r = run_fixture(f, w, fmt, memory)
                ix = r["ledger"]
                self.assertTrue(r["direct_equals_wire"])
                # only cell 0 (1,536 resident + 1,537 new) spills; cell 1 reaches exactly 3,072; cell 2 pre-check refines
                self.assertEqual(r["spilled_cells"], [0])
                self.assertEqual(r["external_segments"], 1)
                self.assertEqual(ix["flushes"], 1)
                self.assertEqual(ix["flush_entries"], 1536)
                self.assertEqual(ix["flush_clears"], 1536)
                self.assertEqual(ix["precheck_lookups"], 1537 + 3072)
                self.assertEqual(ix["peak_entries"], 3072)
                self.assertEqual(ix["max_entries"], 3072)
                self.assertEqual(ix["stale_checks"], 6)       # finalize of cells 1-4, the spill of cell 0 and the final drain
                self.assertEqual(r["indptr"], [0, 3073, 6145, 9217, 9228, 9228, 9228])
                self.assertGreater(r["overflow_keys"], 1)       # gene 0 overflow in the spilled cell and in the resident cell
                self.assertGreater(r["partial_write"], 0)

    def test_fixtures_are_deterministic(self):
        first = run_fixture(23, 5, "B0", "M0")
        second = run_fixture(23, 5, "B0", "M0")
        self.assertEqual(first["digest"], second["digest"])


if __name__ == "__main__":
    unittest.main()
