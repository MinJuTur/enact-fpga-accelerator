import unittest

from .cost_audit import AccessAudit
from .evaluation_protocol import matrix, reservations, runtime_case
from .heldout_selection import choose
from .phase6a_trace import audit_case
from .phase6a_validation import extension_cases
from .test_integration import fixture


class EvaluationProtocolTests(unittest.TestCase):
    def test_cost_crossings_and_adjacent_coalescing(self):
        trace = AccessAudit()
        for offset in (55, 60, 65):
            trace.request("write", offset, 5)
        costs = trace.report()["traffic"]["write"]
        self.assertEqual((costs["logical_bytes"], costs["isolated64"], costs["adjacent64"], costs["crossings"]),
                         (15, 256, 128, 1))

    def test_all_fixture_policies_and_widths_reconcile(self):
        for f, w in ((18, 4), (23, 5), (23, 8)):
            for policy in "ABC":
                with self.subTest(policy=policy, width=w):
                    record = audit_case(fixture(), policy, f, "C3", "M1", w, force=True)
                    self.assertTrue(all(a == b for a, b in record["reconciled"].values()))
                    access = {"A": "a_state_read", "B": "key_state_read", "C": "row_drain_read"}[policy]
                    self.assertGreater(record["traffic"][access]["logical_bytes"], 0)

    def test_matrix_and_reservations(self):
        rows = list(matrix(["test"], ["nominal"]))
        self.assertEqual(len({r["case_id"] for r in rows}), 27)
        self.assertEqual(sum(r["role"] == "primary" for r in rows), 12)
        self.assertEqual(sum(r["role"] == "storage_sensitivity" for r in rows), 6)
        self.assertEqual(sum(r["role"] == "partition_control" for r in rows), 9)
        self.assertEqual(len(set(extension_cases())), 16)
        for r in rows:
            self.assertEqual(runtime_case(r)[1], r["interface"])
        for cap in reservations():
            self.assertEqual(cap["reserve"] + cap["cache"] + cap["accumulator"], 65536)
            if cap["interface"] in "BC":
                self.assertEqual(cap["slots"] * cap["slot_bytes"] + cap["row"], cap["accumulator"])

    def test_selection_stable_with_ties_and_small_pool(self):
        rows = [dict(patch=f"test{i}", shared_bin_fraction_linked=0.1, contributions=100) for i in range(12)]
        self.assertEqual(choose(rows), choose(list(reversed(rows))))
        self.assertEqual(len({x["patch"] for x in choose(rows)}), 6)
        self.assertEqual(len(choose(rows[:4])), 4)
