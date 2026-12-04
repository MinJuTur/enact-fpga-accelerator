"""Exact quantization and safe CSR canonicalization regressions."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.workload import Workload, schedule
from experiments.exp014 import compressed, wire

from .benchmark import cpu_hash
from .host import aggregate_cpu
from .optimized_host import canonicalize_product, prepare_edges_vectorized


class OptimizedHostTest(unittest.TestCase):
    def check_edges(self, weights, fraction):
        n = len(weights)
        bins = np.arange(n)
        work = Workload(csr_matrix(np.ones((n, 1), dtype=np.int32)), bins,
                        np.zeros(n, dtype=np.int64), np.asarray(weights, dtype=np.float64), 2)
        order = schedule(work, bins[::-1])
        old = wire.prepare(work, order, fraction)
        edges = prepare_edges_vectorized(work, order, fraction)
        self.assertEqual(edges.dtype, wire.EDGE)
        self.assertEqual(old.edges.tobytes(), edges.tobytes())
        new = replace(old, edges=edges)
        for name in ("B0", "C3"):
            raw, _, _ = compressed.encode(new, compressed.FORMATS[name])
            self.assertEqual(raw, compressed.encode(old, compressed.FORMATS[name])[0])
            wire.audit(work, order, compressed.decode(raw))
        return edges

    def test_empty_single_and_zero_last(self):
        for fraction in (18, 23):
            self.assertEqual(len(self.check_edges([], fraction)), 0)
            for weight, word in ((0., 4 << 24), (-0., 4 << 24), (1., 5 << 24),
                                 (2.**(-fraction-2), 4 << 24),
                                 (np.nextafter(1., 0.), 6 << 24)):
                with self.subTest(fraction=fraction, weight=weight):
                    edges = self.check_edges([weight], fraction)
                    self.assertEqual(int(edges["word"][0]), word)

    def test_seeded_nearest_even_boundaries_and_random(self):
        rng = np.random.default_rng(20261203)
        for fraction in (18, 23):
            scale = 1 << fraction
            positions = np.r_[0, 1, 2, 3, scale//2-1, scale//2, scale-2, scale-1,
                              rng.integers(0, scale, 256)]
            ties = (positions + 0.5) / scale
            weights = np.r_[0., -0., 1., np.nextafter(1., 0.),
                            ties, np.nextafter(ties, 0.), np.nextafter(ties, 1.),
                            rng.random(4096)]
            with self.subTest(fraction=fraction):
                self.check_edges(weights, fraction)

    def test_reject_invalid_weights(self):
        order = SimpleNamespace(order=np.array([0]), last=np.array([True]))
        for fraction in (18, 23):
            for weight in (np.nan, -np.inf, np.inf, -np.nextafter(0., 1.),
                           np.nextafter(1., 2.)):
                with self.subTest(fraction=fraction, weight=weight):
                    work = SimpleNamespace(weights=np.array([weight]), bins=np.array([0]),
                                           cells=np.array([0]))
                    for impl in (wire.prepare_edges, prepare_edges_vectorized):
                        with self.assertRaisesRegex(ValueError, "weight outside"):
                            impl(work, order, fraction)

    def test_canonical_csr_matches_with_shared_gene_zero_and_empty_rows(self):
        # Multiple bins contribute to the same gene, with nonmonotone column visits.
        counts = csr_matrix(([8, 0, 4, 2], ([0, 0, 1, 1], [3, 2, 0, 3])), shape=(2, 4))
        work = SimpleNamespace(counts=counts, bins=np.array([0, 1, 0]), cells=np.array([0, 0, 2]),
                               weights=np.array([0.5, 1., 0.]), cell_count=4)
        prepared = SimpleNamespace(work=work)
        old = aggregate_cpu(prepared)
        new = aggregate_cpu(prepared, canonicalizer=canonicalize_product)
        self.assertEqual(cpu_hash(old), cpu_hash(new))
        self.assertEqual(new.dtype, np.float64)
        self.assertEqual(new.indptr.tolist(), [0, 2, 2, 2, 2])
        self.assertEqual(new.indices.tolist(), [0, 3])
        self.assertEqual(new.data.tolist(), [4., 6.])

    def test_canonicalizer_fallback_merges_duplicate_columns(self):
        matrix = csr_matrix((np.array([2., 3., -2.]), [2, 0, 2], [0, 3, 3]), shape=(2, 4))
        canonicalize_product(matrix)
        self.assertTrue(matrix.has_canonical_format)
        self.assertEqual(matrix.indptr.tolist(), [0, 1, 1])
        self.assertEqual(matrix.indices.tolist(), [0])
        self.assertEqual(matrix.data.tolist(), [3.])


if __name__ == "__main__":
    unittest.main()
