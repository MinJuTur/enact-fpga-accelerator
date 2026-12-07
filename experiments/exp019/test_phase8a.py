import unittest

from experiments.exp012.validation import independent_csr

from .bounded_cell_index import BoundedCellKernel
from .integrated_host import audit, encode
from .integrated_kernel import PELayout
from .integrated_output import pack, unpack
from .phase3 import validate
from .phase8a import HistogramKernel
from .test_bounded_cell import CONFIGS, cap_for, random_prepared


class HistogramKernelTests(unittest.TestCase):
    def test_histogram_index_changes_nothing_but_records_probe_lengths(self):
        for seed in (1, 2, 3):
            prepared = random_prepared(seed)
            for f, w in CONFIGS:
                layout = PELayout(f"F{f}", width=w)
                data, order, _, _ = encode(prepared, f, "B0")
                audit(data, prepared, order, f)
                runs = []
                for kind in (BoundedCellKernel, HistogramKernel):
                    kernel = kind(data, f, w, "M0", slots=64, cap=cap_for(layout, 40))
                    result = kernel.run()
                    runs.append((kernel, result))
                (base, base_result), (hist, hist_result) = runs
                self.assertEqual(base.index_ledger(), hist.index_ledger())
                self.assertEqual(base_result["csr"], hist_result["csr"])
                self.assertEqual(base_result["events"], hist_result["events"])
                ix = hist.cell_index
                ledger = hist.index_ledger()
                self.assertEqual(sum(ix.apply_hist.values()), ledger["contributions"])
                self.assertEqual(sum(k * v for k, v in ix.apply_hist.items()), ledger["lookup_probes"])
                self.assertEqual(sum(ix.find_hist.values()), ledger["drain_entries"] + ledger["precheck_lookups"]
                                 + ledger["flush_entries"])
                shape = (prepared.work.cell_count, prepared.work.counts.shape[1])
                gold = independent_csr(prepared.work, order, f"F{f}", "value")[0]
                validate(unpack(pack(hist_result["csr"], shape, f, w), shape, f, w), gold)


if __name__ == "__main__":
    unittest.main()
