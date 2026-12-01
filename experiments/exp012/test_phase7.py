"""Check Phase 7 comparisons without loading any patch."""
import unittest

from .phase7 import compare_case


class Phase7ComparisonTest(unittest.TestCase):
    def test_only_host_timing_and_empty_audit_are_normalized(self):
        before = dict(status="ok", output_audit={}, result={"key_plan": {
            "host_symbolic_plan_elapsed_ns": 10, "position_last_words_sha256": "fixed"}})
        after = dict(status="ok", result={"key_plan": {
            "host_symbolic_plan_elapsed_ns": 20, "position_last_words_sha256": "fixed"}})
        self.assertEqual(compare_case(before, after), [])
        after["output_audit"] = {"lost_float64_keys": 1}
        after["result"]["key_plan"]["position_last_words_sha256"] = "changed"
        self.assertEqual({row["field"] for row in compare_case(before, after)},
                         {"/output_audit/lost_float64_keys", "/result/key_plan/position_last_words_sha256"})
