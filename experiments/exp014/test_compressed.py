from dataclasses import replace
import unittest

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.workload import Workload, schedule
from . import compressed as codec, wire


class CompressedTest(unittest.TestCase):
    def fixture(self, fraction):
        counts = csr_matrix(([255, 256, 439, 65535], ([0, 0, 2, 3], [0, 18084, 65535, 0])),
                            shape=(4, 65536))
        b = np.array([0, 1, 2, 3, 0, 2, 3])
        c = np.array([0, 0, 0, 2, 3, 3, 3])
        unit = 2.**-fraction
        w = np.array([1, 0, 1-unit/4, 1-unit, unit/4, .5, 0])
        work = Workload(counts, b, c, w, 5)
        order = schedule(work)
        return work, order, wire.prepare(work, order, fraction)

    def test_formats_and_chunk_boundaries(self):
        for f in (18, 23):
            work, order, p = self.fixture(f)
            base = wire.encode(p)
            for key, fmt in codec.FORMATS.items():
                with self.subTest(fraction=f, format=key):
                    data, selected, sizes = codec.encode(p, fmt)
                    self.assertEqual(selected, fmt)
                    self.assertEqual(len(data), sum(sizes.values()))
                    self.assertEqual(codec.storage(data).run_count, 3 if fmt.schedule & 2 else 0)
                    if key == "B0":
                        self.assertEqual(data, base)
                    for size in (None, 1, 3, 7, 16, 64):
                        recovered = codec.decode(data, size)
                        wire.audit(work, order, recovered)
                        self.assertEqual(wire.encode(recovered), base)
                    self.assertTrue(np.any(p.edges["word"] & (2<<24)))
                    self.assertTrue(np.any((p.edges["word"] & 0xffffff) == (1<<f)-1))

    def test_independent_fallback_and_address_limit(self):
        req = codec.FORMATS["C7"]
        self.assertEqual(codec.select_format(req, 65536, 65535, 2**32-1), req)
        self.assertEqual(codec.select_format(req, 65536, 65535, 2**32), codec.Format(True, False, 3))
        self.assertEqual(codec.select_format(req, 65537, 65536, 2**32-1), codec.Format(False, True, 3))
        self.assertEqual(codec.select_format(req, 65537, 65536, 2**32), codec.Format(False, False, 3))
        self.assertEqual(codec.checked_address(64, 2**32-1, 6), 64+6*(2**32-1))
        self.assertEqual(codec.checked_address(2**64-5, 1, 4), 2**64-1)
        with self.assertRaises(ValueError):
            codec.checked_address(2**64-4, 1, 4)
        with self.assertRaises(ValueError):
            codec.select_format(req, 65536, 65536, 0)
        _, _, p = self.fixture(18)
        entries = p.entries.copy()
        entries["gene"][2] = 65536
        for shape in (65536, 65537):
            wide = replace(p, features=shape, entries=entries)
            if shape == 65536:
                with self.assertRaises(ValueError):
                    codec.encode(wide, req)
            else:
                data, chosen, _ = codec.encode(wide, req)
                self.assertFalse(chosen.gene16)
                self.assertEqual(codec.decode(data).entries["gene"][2], 65536)

    def test_count_overflow_before_narrowing(self):
        for invalid in (-1, 0, 65536):
            counts = csr_matrix(([invalid], ([0], [0])), shape=(1, 1))
            with self.assertRaises(ValueError):
                Workload(counts, np.array([0]), np.array([0]), np.array([1.]), 1)

    def test_bad_packet_and_run_fields(self):
        _, _, p = self.fixture(18)
        raw, _, _ = codec.encode(p, codec.FORMATS["C7"])
        sections = codec.storage(raw).section_offsets
        for index, value in ((10, 255), (11, 1), (12, 0), (40, 255), (48, 255),
                             (sections[2], 1), (sections[4]+4, 0), (sections[4]+4, 2),
                             (sections[4]+12, 5)):
            bad = bytearray(raw)
            bad[index] = value
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                codec.decode(bytes(bad), 3)
        for bad in (raw[:-1], raw+b"\0", raw[:60]):
            with self.assertRaises(ValueError):
                codec.decode(bad, 3)

    def test_source_audit_detects_valid_structure_with_missing_or_duplicate_data(self):
        work, order, p = self.fixture(18)
        for edges in (np.delete(p.edges, 0), np.insert(p.edges, 0, p.edges[0])):
            bad = replace(p, edges=edges)
            raw, _, _ = codec.encode(bad, codec.FORMATS["C7"])
            with self.assertRaises(ValueError):
                wire.audit(work, order, codec.decode(raw))
        for drop in (True, False):
            pointers = p.pointers.copy()
            pointers[1:] = pointers[1:]-1 if drop else pointers[1:]+1
            entries = (np.delete(p.entries, 0) if drop else
                       np.insert(p.entries, 1, np.array((1, 255), dtype=wire.ENTRY)))
            raw, _, _ = codec.encode(replace(p, entries=entries, pointers=pointers), codec.FORMATS["C7"])
            with self.assertRaises(ValueError):
                wire.audit(work, order, codec.decode(raw))

    def test_empty_schedule(self):
        work = Workload(csr_matrix((2, 5)), np.array([], dtype=int), np.array([], dtype=int),
                        np.array([]), 2)
        p = wire.prepare(work, schedule(work), 18)
        for fmt in codec.FORMATS.values():
            data, _, _ = codec.encode(p, fmt)
            self.assertEqual(wire.decoded_csr(codec.decode(data, 1))["indptr"], [0, 0, 0])
