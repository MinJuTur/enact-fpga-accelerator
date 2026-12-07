from random import Random
import unittest

from .pe import Precision
from .pe_control import ORDERS, SEED, mark_last, permutation, run, verify_last
from .reference import reference


FIXTURE = [(0, 0, 0, 65535, 1.), (0, 0, 1, 9, 0.), (0, 1, 0, 5, .5),
           (0, 1, 2, 2, .25), (1, 0, 0, 32, 1.), (1, 1, 0, 35, 1.),
           (0, 2, 2, 3, 1.), (0, 3, 0, 7, 0.)]


def matrix_cases():
    for f in (16, 18, 23):
        for i in (11, 6):
            for order in ORDERS:
                rows = [FIXTURE[pos] for pos in permutation(FIXTURE, order)]
                for capacity in (None, 1):
                    yield f, i, order, capacity, rows


class ControlTests(unittest.TestCase):
    def test_order_precision_slot_matrix(self):
        spilled_orders = set()
        for f, i, order, capacity, rows in matrix_cases():
            with self.subTest(f=f, i=i, order=order, capacity=capacity):
                p = Precision(f, i)
                words = mark_last(rows, p)
                verify_last(words)
                result = run(words, p, capacity)
                self.assertEqual(result.output, reference(FIXTURE, f, i))
                self.assertEqual(result.spills, result.reloads)
                if result.spills:
                    spilled_orders.add(order)
        self.assertIn("cell", spilled_orders)

    def test_same_key_and_immediate_slot_reuse(self):
        rows = [(0, 0, 0, 2, 1.), (0, 1, 0, 3, 1.), (0, 0, 1, 4, 0.)]
        p = Precision(16)
        result = run(mark_last(rows, p), p, 1)
        self.assertEqual(result.output, {(0, 0): (327680, False), (0, 1): (0, False)})
        self.assertEqual((result.allocated_slots, result.reuses, result.spills), (1, 1, 0))

    def test_spill_reload_sticky_and_slot_reset(self):
        rows = [(0, 0, 0, 65, 1.), (0, 0, 1, 1, 1.),
                (0, 1, 0, 1, 0.), (0, 1, 1, 1, 1.)]
        p = Precision(18, 6)
        result = run(mark_last(rows, p), p, 1)
        self.assertEqual(result.output, {(0, 0): (16777215, True), (0, 1): (524288, False)})
        self.assertEqual((result.spills, result.reloads), (2, 2))

    def test_fifo_victim_is_not_refreshed_on_access(self):
        rows = [(0, pos, key, 1, 1.) for pos, key in enumerate((0, 1, 0, 2, 1, 0, 2))]
        p = Precision(16)
        result = run(mark_last(rows, p), p, 2)
        self.assertEqual((result.spills, result.reloads, result.peak_slots), (1, 1, 2))
        self.assertEqual(result.output, reference(rows, 16, 11))

    def test_stale_missing_and_duplicate_last(self):
        rows = [(0, i, 0, i + 1, 1.) for i in range(3)]
        p = Precision(16)
        words = mark_last(rows, p)
        with self.assertRaisesRegex(ValueError, "Incorrect last"):
            verify_last(words[::-1])
        with self.assertRaisesRegex(ValueError, "after last"):
            run(words[::-1], p)
        with self.assertRaisesRegex(ValueError, "Missing last"):
            run(words[:-1], p)
        other = mark_last([(0, 0, 1, 2, 1.), (0, 1, 1, 3, 1.)], p)
        with self.assertRaisesRegex(ValueError, "1 active keys, 1 spilled keys"):
            run([words[0], other[0]], p, 1)
        with self.assertRaisesRegex(ValueError, "after last"):
            run(words + [words[-1]], p)
        reordered = [words[1], words[0], words[2]]
        verify_last(reordered)
        self.assertEqual(run(reordered, p).output, reference(rows, 16, 11))
        self.assertEqual(run(mark_last(rows[::-1], p), p).output, reference(rows, 16, 11))

    def test_empty_and_invalid_capacity(self):
        p = Precision(23)
        verify_last([])
        self.assertEqual(run([], p, 1).output, {})
        with self.assertRaises(ValueError):
            run([], p, 0)

    def test_differential_seeded_fixtures(self):
        rng = Random(SEED)
        for f in (16, 18, 23):
            for i in (6, 11):
                rows = [(rng.randrange(3), pos, rng.randrange(4), rng.randrange(65536),
                         rng.choice([0., 1., .25, 2.5 / 2**f, 1 - .5 / 2**f]))
                        for pos in range(91)]
                p = Precision(f, i)
                for capacity in (1, 3, None):
                    self.assertEqual(run(mark_last(rows, p), p, capacity).output, reference(rows, f, i))
