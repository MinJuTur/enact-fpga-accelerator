import unittest

from .evaluation_protocol import reservations, runtime_case
from .heldout_evaluation import checked_identities, detail_stages
from .integrated_host import encode
from .phase6b import check_capacity, matrix_rows
from .test_integration import fixture


class HeldoutEvaluationTests(unittest.TestCase):
    def test_matrix_preserves_order_roles_and_numeric_fields(self):
        rows = matrix_rows()
        self.assertEqual([r["order"] for r in rows], list(range(1, 163)))
        self.assertEqual([r["role"] for r in rows[:27]],
                         ["primary"] * 12 + ["storage_sensitivity"] * 6 + ["partition_control"] * 9)
        self.assertEqual(runtime_case(rows[4]), ("B", "B", 18, "B0", "M0", 4))

    def test_region_overflow_detected_within_total_peak(self):
        cap = next(r for r in reservations() if (r["interface"], r["memory"]) == ("A", "M0"))
        peak = {key: 0 for key in ("total", "cache", "accumulator", "staging", "fifo", "io", "control", "pe")}
        check_capacity({"peak": peak, "partition": cap}, cap)
        with self.assertRaisesRegex(ValueError, "Capacity exceeded: io"):
            check_capacity({"peak": peak | {"io": 45}, "partition": cap}, cap)

    def test_shared_packet_check_detects_wrong_identity(self):
        row = matrix_rows()[0]
        r = dict(status="PASS", packet_sha256="a", cache_sha256="b", last_sha256=None, output_sha256="c")
        with self.assertRaisesRegex(ValueError, "packet_sha256"):
            checked_identities([(row, None, r), (row, None, r | {"packet_sha256": "different"})])

    def test_diagnostic_encoder_uses_identical_actual_wire(self):
        from hashlib import sha256
        prep = fixture()
        identities = {(f, fmt): sha256(encode(prep, f, fmt)[0]).hexdigest()
                      for f in (18, 23) for fmt in ("B0", "C3")}
        data = detail_stages(prep, identities, {"host": {"prepared_repeats": [1, 2]}})
        self.assertEqual(len(data), 4)
        self.assertEqual(len(data["23-C3"]["quantization"]["times_ns"]), 2)
