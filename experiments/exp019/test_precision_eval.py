import unittest

import numpy as np
from scipy.sparse import csr_matrix

from .precision_eval import coefficients, statistics


class PrecisionTests(unittest.TestCase):
    def test_loss_is_magnitude_and_zero_reference_fails(self):
        ref = csr_matrix([[1., .0005, .002], [0., 0., 0.], [0., 0., 0.]])
        actual = csr_matrix([[1., 0., 0.], [.01, 0., 0.], [0., 0., 0.]])
        result = statistics(ref, actual, dict(c2_limit=.0001, c3_limit=.001, enact_atol=1e-7), True)
        self.assertEqual((result["lost"], result["gained"], result["c3_exceed"]), (2, 1, 1))
        self.assertEqual((result["lost_max"], result["zero_reference_anomalies"]), (.002, 1))
        self.assertFalse(result["c2"])
        self.assertFalse(result["c3"])

    def test_full_range_quantizer_ties(self):
        for f in range(8, 25):
            w = np.array([0., 2.5 / 2**f, 3.5 / 2**f, 1 - .5 / 2**f, 1.])
            self.assertEqual(coefficients(w, f).tolist(), [0, 2, 4, 2**f, 2**f])
