"""Protect the EXP-012 support-audit fields used by the Phase 4 gate."""
import unittest

from .phase4 import complete_support_audit


class SupportAuditTest(unittest.TestCase):
    def test_fields_are_derived_without_mutating_original(self):
        stats = {"active_contributions": 7, "zero_weight": 2}
        original = {"passed": True, "output_nnz": 5, "reference_statistics": stats}
        self.assertEqual(complete_support_audit(original, stats, 5),
                         original | {"statistics_match": True, "matches_exp011_float64_nnz": True})
        self.assertNotIn("statistics_match", original)
        for csr_passed, actual, expected in ((False, stats, 5), (True, {}, 5), (True, stats, 6)):
            with self.subTest(csr_passed=csr_passed, actual=actual, expected=expected):
                self.assertFalse(complete_support_audit(original | {"passed": csr_passed},
                                                        actual, expected)["passed"])
