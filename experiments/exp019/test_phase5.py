import unittest

import numpy as np

from experiments.exp012.validation import independent_csr

from .architecture_variants import DirtyKeyKernel, DirtyLookup, canonical_packed_order
from .benchmark_interfaces import benchmark_key_payload, resized_keys
from .cost_model import granules
from .integrated_host import encode
from .interface_kernel import EMPTY
from .key_last import prepare
from .phase3 import validate
from .phase5 import PROTOCOL, case_id, cases, read
from .test_integration import fixture


class Phase5Tests(unittest.TestCase):
    def test_protocol_matrix(self):
        entries = list(cases(read(PROTOCOL)))
        self.assertEqual(len({case_id(c) for c in entries}), 30)
        self.assertEqual(sum(c[0] == "baseline" for c in entries), 18)
        self.assertEqual(sum(c[0] == "control" for c in entries), 9)

    def test_dirty_block_reset_including_tail(self):
        lookup = DirtyLookup(np.full(289, EMPTY, dtype=np.uint16))
        for gene in (1, 31, 288):
            lookup[gene] = 1
        lookup.fill(EMPTY)
        self.assertTrue((lookup.table == EMPTY).all())
        self.assertEqual(lookup.bytes_written, 66)
        lookup.fill(EMPTY)
        self.assertEqual(lookup.bytes_written, 66)

    def test_dirty_varying_widths_and_row_fallback(self):
        prepared = fixture()
        for f, width in ((18, 4), (23, 5), (23, 8)):
            data, order, _, _ = encode(prepared, f, "C3")
            sideband, _ = prepare(data)
            expected = independent_csr(prepared.work, order, f"F{f}", "value")[0]
            for policy in ("B", "C"):
                model = DirtyKeyKernel(data, sideband, f, width, "M1", policy, 6, row=1)
                out = model.run()
                if policy == "B":
                    csr, _ = canonical_packed_order(model.records, (5, 6), f, width)
                    with self.assertRaises(ValueError):
                        canonical_packed_order(model.records[:-1], (5, 6), f, width)
                else:
                    csr = out["csr"]
                    self.assertGreater(model.stats["row_spill_cells"], 0)
                validate(csr, expected)
                self.assertFalse(any(out["live"].values()))
                self.assertEqual(model.partition["bitmap_reserve"], 80)

    def test_granule_addresses_and_key_widening(self):
        self.assertEqual(granules(60, 5), 128)
        self.assertEqual(granules(56, 8), 64)
        self.assertEqual(granules(61, 0), 0)
        prepared = fixture()
        data, order, _, _ = encode(prepared, 23, "B0")
        sideband, _ = prepare(data)
        model = DirtyKeyKernel(data, sideband, 23, 5, "M0", "B", 6)
        model.run()
        oracle = independent_csr(prepared.work, order, "F23", "value")[0]
        restored_wire, stats = benchmark_key_payload(data, sideband, oracle, 23, 5)
        self.assertEqual(restored_wire, model.records)
        self.assertEqual(stats["early"], model.early)
        widened = resized_keys(model.records, (5, 6), 23, 8)
        observed, _ = canonical_packed_order(widened, (5, 6), 23, 8)
        validate(observed, oracle)
