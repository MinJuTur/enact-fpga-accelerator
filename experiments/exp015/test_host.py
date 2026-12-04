"""Small H5/geometry fixtures for the production Host paths."""
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import h5py
import numpy as np
import pandas as pd

from experiments.exp010.assignment import assign
from experiments.exp011.inputs import ROLE_DIRS
from experiments.exp012.validation import independent_csr, validate_csr
from experiments.exp012.workload import load_assignment_c, read_geometry, schedule
from experiments.exp013.model import baseline_config
from experiments.exp014 import compressed, wire
from experiments.exp014.phase3 import equal_packet
from experiments.exp014.phase4_models import partition
from .host import aggregate_cpu, encode_fpga, prepare_patch
from .validate import compare_cpu

PATCH = "fixture"


def square(left, right):
    return f"POLYGON(({left} 0,{right} 0,{right} 1,{left} 1,{left} 0))"


class HostPathsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = {k: self.root / "paper_results/chunks" / ROLE_DIRS[k] / f"{PATCH}.csv"
                      for k in ("bins", "cells", "reference")}
        for path in self.paths.values():
            path.parent.mkdir(parents=True)
        pd.DataFrame(dict(index=["b0", "b1"], geometry=[square(0, 1), square(3, 4)],
                          array_row=[0, 0], array_col=[0, 1])).to_csv(self.paths["bins"], index=False)
        pd.DataFrame(dict(id=["z", "c", "a", "empty"],
                          geometry=[square(0, .5), square(3, 4), square(4, 5), square(8, 9)]
                          )).to_csv(self.paths["cells"], index=False)
        self.h5 = self.root / "input_files/filtered_feature_bc_matrix.h5"
        self.h5.parent.mkdir()
        with h5py.File(self.h5, "w") as handle:
            matrix = handle.create_group("matrix")
            matrix["barcodes"] = [b"b1", b"b0"]
            matrix["shape"] = [18085, 2]
            matrix["features/name"] = [b"same", b"same"] + [b"ref"] + [b"x"] * 18082
            matrix["features/id"] = [f"gene{i}".encode() for i in range(18085)]
            matrix["indptr"] = [0, 1, 5]
            matrix["indices"] = [0, 0, 1, 0, 2]
            matrix["data"] = [3000, 300, 5, 10, 0]

    def prepare(self):
        return prepare_patch(self.root, PATCH)

    def test_geometry_counts_ordinals_and_cpu(self):
        prepared = self.prepare()
        work = prepared.work
        self.assertEqual(list(prepared.feature_names[:2]), ["same", "same"])
        self.assertNotEqual(prepared.feature_ids[0], prepared.feature_ids[1])
        self.assertEqual(list(prepared.cell_ids), ["z", "c", "a", "empty"])
        self.assertEqual(work.counts.shape, (2, 18085))
        self.assertTrue(work.counts.has_canonical_format)
        self.assertEqual(work.counts.data.tolist(), [310, 5, 3000])
        self.assertEqual(dict(zip(zip(work.bins, work.cells), work.weights)),
                         {(0, 0): 1., (1, 1): 1., (1, 2): 0.})
        with ExitStack() as stack:
            for function in ("schedule", "wire.prepare_x", "wire.prepare_edges", "compressed.encode"):
                stack.enter_context(patch(f"experiments.exp015.host.{function}",
                                          side_effect=AssertionError(function)))
            actual = aggregate_cpu(prepared)
        bins, cells = read_geometry(self.paths)
        legacy = assign("C", bins, cells, work.counts, {}, inspect_areas=False)
        self.assertTrue(compare_cpu(actual, legacy.matrix)["bitwise_equal"])
        self.assertEqual(actual.indptr.tolist(), [0, 2, 3, 3, 3])
        self.assertEqual(actual.indices.tolist(), [0, 1, 0])
        self.assertEqual(actual.data.tolist(), [310., 5., 3000.])

    def test_reject_u16_overflow_after_duplicate_sum(self):
        with h5py.File(self.h5, "r+") as handle:
            handle["matrix/data"][1] = 65530
        with self.assertRaisesRegex(ValueError, "positive u16"):
            self.prepare()

    def test_reject_raw_unsigned_count_before_cast_can_wrap(self):
        with h5py.File(self.h5, "r+") as handle:
            matrix = handle["matrix"]
            del matrix["data"]
            matrix["data"] = np.array([3000, 2**64-1, 5, 2, 0], dtype=np.uint64)
        with self.assertRaisesRegex(ValueError, "before canonicalization"):
            self.prepare()

    def test_fpga_excludes_cpu_and_research_calls(self):
        forbidden = ("experiments.exp010.assignment.aggregate",
                     "experiments.exp010.assignment.aggregate_c",
                     "experiments.exp015.host.aggregate_c",
                     "experiments.exp012.workload.select_counts",
                     "experiments.exp012.workload.identity_hash",
                     "experiments.exp012.validation.patch_inputs",
                     "experiments.exp012.validation.independent_csr",
                     "experiments.exp014.compressed.decode",
                     "experiments.exp014.wire.audit")
        with ExitStack() as stack:
            for function in forbidden:
                stack.enter_context(patch(function, side_effect=AssertionError(function)))
            # The reference CSV is deliberately absent.
            encoded = encode_fpga(self.prepare())
        self.assertEqual(encoded.selected, compressed.FORMATS["C3"])

    def test_packet_equality_zero_last_and_direct_oracle(self):
        pd.DataFrame(columns=["ref"]).to_csv(self.paths["reference"])
        prepared = self.prepare()
        encoded = encode_fpga(prepared)
        scopes, xy = load_assignment_c(SimpleNamespace(data_root=self.root, patch=PATCH))
        old = scopes["all"]
        old_order = schedule(old, xy=xy, mode="cell_cached")
        old_packet = wire.prepare(old, old_order, 18)
        self.assertEqual(encoded.data, compressed.encode(old_packet, compressed.FORMATS["C3"])[0])
        decoded = compressed.decode(encoded.data)
        self.assertTrue(equal_packet(decoded, old_packet))
        self.assertEqual(int(decoded.edges["word"][-1]), 4 << 24)
        self.assertEqual(int(decoded.edges["word"][1]), 5 << 24)
        self.assertEqual(wire.audit(old, old_order, decoded), 3)
        result = wire.decoded_csr(decoded)
        self.assertEqual(result["overflow"], [False, False, True])
        oracle = independent_csr(old, old_order, "F18", "value")
        self.assertTrue(validate_csr(old, old_order, baseline_config(partition(64, "M1"), "value"),
                                     result, reference=oracle)["passed"])

    def test_rounded_unity_and_independent_width_fallback(self):
        pd.DataFrame(dict(id=["z", "c", "a", "empty"],
                          geometry=[square(0, .5), square(3, 4-2**-21),
                                    square(2, 3), square(8, 9)]
                          )).to_csv(self.paths["cells"], index=False)
        packet = compressed.decode(encode_fpga(self.prepare()).data)
        self.assertEqual(int(packet.edges["word"][1]), 6 << 24)
        req = compressed.FORMATS["C3"]
        for features, gene, offset, expected in (
            (65536, 65535, 2**32-1, "C3"), (65537, 65536, 0, "C2"),
            (65536, 65535, 2**32, "C1"), (65537, 65536, 2**32, "B0"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(compressed.select_format(req, features, gene, offset),
                                 compressed.FORMATS[expected])
        wide = self.prepare()
        counts = wide.work.counts.copy()
        counts.resize((2, 65537))
        wide = replace(wide, work=replace(wide.work, counts=counts))
        self.assertEqual(encode_fpga(wide).selected, compressed.FORMATS["C2"])


if __name__ == "__main__":
    unittest.main()
