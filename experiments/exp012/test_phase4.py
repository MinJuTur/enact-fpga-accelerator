"""Regression for serializing actual-run validation evidence."""
import json
import unittest

from .formats import Layout
from .phase4 import Case, settings
from .test_model_b import workload
from .validation import validate_csr
from .whole_cell import simulate
from .workload import schedule


class Phase4Test(unittest.TestCase):
    def test_fp32_value_validation_serializes_quantized_zero(self):
        work = workload([[3], [2]], [(0, 0, 2**-160), (1, 0, 0.5)], cells=1)
        order = schedule(work)
        config = settings(Case("sensitivity", "direct", "cell", arithmetic="value", mode="FP32"))
        actual = simulate(work, order, config)["csr"]
        evidence = validate_csr(work, order, config, actual)
        self.assertEqual(config.layout, Layout("FP32"))
        self.assertTrue(evidence["passed"])
        self.assertEqual(evidence["reference_statistics"]["quantized_zero"], 1)
        self.assertEqual(json.loads(json.dumps(evidence, allow_nan=False)), evidence)
