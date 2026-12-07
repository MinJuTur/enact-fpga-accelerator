import unittest

from .reference import canonical_arrays, coefficient, reference


class OracleTests(unittest.TestCase):
    def test_manual_values_and_zero_key(self):
        rows = [(0, 0, 1, 3, .5), (0, 1, 1, 7, 1.), (0, 2, 2, 9, 0.),
                (2, 1, 0, 64, 1.)]
        expected = {(0, 1): (557056, False), (0, 2): (0, False), (2, 0): (4194303, True)}
        self.assertEqual(reference(rows, 16, 6), expected)
        self.assertEqual(canonical_arrays(expected, (3, 3)),
                         dict(indptr=[0, 1, 1, 2], indices=[1, 0],
                              values=[557056, 4194303], overflow=[False, True]))

    def test_exact_ratio_and_negative_input(self):
        self.assertEqual(coefficient(2.5 / 2**18, 18), 2)
        self.assertEqual(coefficient(3.5 / 2**18, 18), 4)
        for count, weight in [(-1, 1.), (1, -.1), (1, 1.01)]:
            with self.assertRaises(ValueError):
                reference([(0, 0, 0, count, weight)], 23, 11)
