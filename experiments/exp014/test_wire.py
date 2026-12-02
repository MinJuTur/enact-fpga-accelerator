import unittest
from dataclasses import replace

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.workload import Workload, schedule
from .wire import audit, decode, decoded_csr, encode, prepare


class ReferenceWireTest(unittest.TestCase):
    def setUp(self):
        counts = csr_matrix(([65535, 3], ([0, 2], [18084, 0])), shape=(3, 18085))
        self.work = Workload(counts, np.array([0, 1, 2, 0, 0]), np.array([0, 0, 2, 2, 2]),
                             np.array([1., 0., 0.5, 1-2**-20, 2**-22]), 4)
        self.schedule = schedule(self.work)
        self.packet = prepare(self.work, self.schedule, 18)
        self.raw = encode(self.packet)

    def test_round_trip_and_decoded_csr(self):
        p = decode(self.raw)
        self.assertEqual(sum(p.sizes.values()), len(self.raw))
        self.assertEqual(audit(self.work, self.schedule, p), 3)
        self.assertEqual(decoded_csr(p), dict(indptr=[0, 1, 1, 3, 3],
                                              indices=[18084, 0, 18084],
                                              values=[(1<<29)-1, 3*(1<<17), (1<<29)-1],
                                              overflow=[True, False, True]))
        self.assertEqual(audit(self.work, self.schedule, decode(encode(prepare(self.work, self.schedule, 23)))), 4)

    def test_bad_lengths_and_header(self):
        for raw in (self.raw[:-1], self.raw+b"\0", self.raw[:31],
                    self.raw[:10]+b"\1"+self.raw[11:]):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                decode(raw)

    def test_bad_pointers(self):
        p = self.packet
        for values in ([0, 2, 1, 2], [0, 1, 1, 3]):
            with self.assertRaises(ValueError):
                encode(replace(p, pointers=np.asarray(values, dtype="<u8")))
        raw = bytearray(self.raw)
        # First pointer follows the three u32 map entries.
        raw[76] = 1
        with self.assertRaises(ValueError):
            decode(bytes(raw))

    def test_invalid_last_and_field_range(self):
        p = self.packet
        for word in (1<<26, 1<<18, 3<<24, 1<<31):
            edges = p.edges.copy()
            edges["word"][0] = word
            with self.subTest(word=word), self.assertRaises(ValueError):
                encode(replace(p, edges=edges))
        entries = p.entries.copy()
        entries["gene"][0] = 18085
        with self.assertRaises(ValueError):
            encode(replace(p, entries=entries))
        with self.assertRaises(ValueError):
            encode(replace(p, bins=1<<32))
        with self.assertRaises(ValueError):
            encode(replace(p, entries=p.entries.astype([("gene", "<u4"), ("count", "<u4")])))

    def test_audit_rejects_wrong_q_length_and_multiplicity(self):
        p = self.packet
        edges = p.edges.copy()
        edges["word"][2] += 1
        with self.assertRaises(ValueError):
            audit(self.work, self.schedule, decode(encode(replace(p, edges=edges))))
        pointers = np.array([0, 0, 1, 2], dtype="<u8")
        with self.assertRaises(ValueError):
            audit(self.work, self.schedule, decode(encode(replace(p, pointers=pointers))))
        for edges in (np.delete(p.edges, 3), np.insert(p.edges, 3, p.edges[3])):
            with self.assertRaises(ValueError):
                audit(self.work, self.schedule, decode(encode(replace(p, edges=edges))))
