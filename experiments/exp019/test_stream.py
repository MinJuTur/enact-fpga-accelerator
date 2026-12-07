import unittest

import numpy as np

from .pe_control import ORDERS, SEED, permutation as original_order
from .stream import check_last, from_rows, mark_and_verify, permutation
from .test_pe_control import FIXTURE


class StreamTests(unittest.TestCase):
    def test_orders_and_last(self):
        stream = from_rows(FIXTURE, 3)
        for name in ORDERS:
            order = permutation(stream, name, SEED)
            self.assertEqual(order.tolist(), original_order(FIXTURE, name))
            last = mark_and_verify(stream.keys, order, len(stream.key_codes))
            self.assertEqual(last.sum(), len(stream.key_codes))
            self.assertEqual(check_last(stream.keys[order], last, len(stream.key_codes)), 0)
        with self.assertRaises(ValueError):
            mark_and_verify(stream.keys, np.zeros(len(stream.keys), np.uint32), len(stream.key_codes))

    def test_stale_last(self):
        stream = from_rows(FIXTURE, 3)
        cell = permutation(stream, "cell", SEED)
        last = mark_and_verify(stream.keys, cell, len(stream.key_codes))
        self.assertGreater(check_last(stream.keys[cell[::-1]], last[::-1], len(stream.key_codes)), 0)
