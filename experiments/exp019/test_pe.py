import unittest

import numpy as np

from .pe import Precision, accumulate, product, quantize
from .serialization import pack_state


class ArithmeticTests(unittest.TestCase):
    def test_quantization_boundaries(self):
        for f in (16, 18, 23):
            with self.subTest(f=f):
                p = Precision(f)
                scale = 2 ** f
                cases = [(0, 0, False, False, False), (1, 0, True, True, False),
                         (1 - .5 / scale, 0, True, False, True),
                         (.25 / scale, 0, False, False, False),
                         (.5 / scale, 0, False, False, False),
                         (1.5 / scale, 2, False, False, False),
                         (2.5 / scale, 2, False, False, False)]
                for w, q, bypass, exact, rounded in cases:
                    actual = quantize(w, p)
                    self.assertEqual((actual.q, actual.bypass, actual.exact_unity,
                                      actual.rounded_unity), (q, bypass, exact, rounded))

    def test_maximum_products_are_python_integers(self):
        for f in (16, 18, 23):
            p = Precision(f)
            for q, bypass, multiplier in [(2**f - 1, False, 2**f - 1), (0, True, 2**f),
                                          (0, False, 0), (3, False, 3)]:
                term = product(np.uint16(65535), np.uint32(q), bypass, p)
                self.assertIs(type(term), int)
                self.assertEqual(term, 65535 * multiplier)
                self.assertLess(term, 2**(16 + f))
            self.assertEqual(product(0, 0, True, p), 0)

    def test_saturation_boundary_and_sticky_flag(self):
        for f in (16, 18, 23):
            for i in (11, 6):
                p = Precision(f, i)
                cap = 2**(f + i) - 1
                self.assertEqual(accumulate((cap - 2, False), 1, p), (cap - 1, False))
                self.assertEqual(accumulate((cap - 1, False), 1, p), (cap, False))
                self.assertEqual(accumulate((cap, False), 1, p), (cap, True))
                self.assertEqual(accumulate((cap, True), 0, p), (cap, True))
                self.assertEqual(accumulate((0, False), product(65535, 0, True, p), p), (cap, True))

    def test_invalid_inputs(self):
        p = Precision(18)
        for w in (-.01, 1.01, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                quantize(w, p)
        for x, q, bypass in [(-1, 0, False), (65536, 0, False), (1.5, 0, False),
                             (1, -1, False), (1, 2**18, False), (1, 1, True), (1, 0, 1)]:
            with self.assertRaises(ValueError):
                product(x, q, bypass, p)
        with self.assertRaises(ValueError):
            accumulate((p.maximum + 1, False), 0, p)
        for f, i in [(17, 11), (16, 10), (16.0, 11)]:
            with self.assertRaises(ValueError):
                Precision(f, i)

    def test_legacy_layout_cross_check_including_overflow(self):
        from experiments.exp012.formats import Layout

        for f, width in [(18, 4), (23, 8)]:
            p = Precision(f)
            old = Layout(f"F{f}")
            for weight in [0., .25 / 2**f, .5, 1. - .5 / 2**f, 1.]:
                q = quantize(weight, p)
                actual = product(65535, q.q, q.bypass, p)
                self.assertEqual(actual, old.product(65535, old.encode(weight)))
                state = accumulate((p.maximum, False), actual, p)
                self.assertEqual(state, old.accumulate((p.maximum, False), actual))
                self.assertEqual(pack_state(f, width, state), old.pack(state))
