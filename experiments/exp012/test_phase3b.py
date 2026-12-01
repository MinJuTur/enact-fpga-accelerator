"""Independent expectations for the staged changes to Model B."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from src.memory_model import traffic as legacy_traffic

from .formats import Capacity, Layout
from .run import run_patch
from .test_model_b import capacity, representative, workload
from .validation import ROLE_DIRS, digest, input_signatures, patch_inputs, validate_csr
from .whole_cell import Scenario, simulate
from .workload import Schedule, schedule


class Phase3BTest(unittest.TestCase):
    def test_ledger_boundaries(self):
        r = representative()
        self.assertNotIn("traffic", r)
        self.assertEqual(r["kernel_dram_total_bytes"], 658)
        self.assertEqual(r["kernel_payload_bytes"] + r["kernel_metadata_bytes"], 658)
        self.assertEqual(r["dma_dram"], {"dma_preload": 210, "dma_readback": 104})
        self.assertEqual(r["capacity_checks"], 111)
        w = workload([[1]], [(0, 0, 1)], source="legacy")
        r = simulate(w, schedule(w), Scenario("B0", Capacity(8, 0, 8)))
        self.assertEqual(r["traffic"], dict(input_read=8, partial_read=0, partial_write=0, final_write=8, total=16))
        self.assertNotIn("kernel_dram_total_bytes", r)

    def test_ablation(self):
        w = workload([[1, 2]], [(0, 0, 1), (0, 1, 1)])
        physical = capacity(acc=32, cache=0)
        free = Capacity(physical.total, 0, physical.total)
        expected = [
            ("B1", None, free, 44, 32, 12),
            ("B2", "B2a", free, 228, 32, 12),
            ("B2", "B2b", free, 228, 64, 12),
            ("B2", "B2c", physical, 272, 32, 24),
        ]
        for stage, ablation, cap, total, peak, x_bytes in expected:
            with self.subTest(ablation=ablation):
                config = Scenario(stage, cap, ablation=ablation)
                r = simulate(w, schedule(w), config, capture_csr=True)
                self.assertEqual(r["accounted_kernel_bytes"], total)
                self.assertEqual(r["peak"]["accumulator"], peak)
                self.assertEqual(r["events"]["input_read"]["payload"], x_bytes)
                self.assertEqual(r["comparison_basis"], "synthetic_ablation")
                self.assertTrue(validate_csr(w, schedule(w), config, r["csr"])["passed"])

    def test_ordered_direct(self):
        w = workload([[65535], [3], [7]], [(0, 0, 1), (1, 2, 0.5), (2, 2, 2**-27)], cells=4)
        order = schedule(w)
        for mode in ("F18", "F23", "FP32"):
            for arithmetic in ("support", "value"):
                for finish in (False, True):
                    with self.subTest(mode=mode, arithmetic=arithmetic, finish=finish):
                        cap = capacity(acc=25)
                        cfg = dict(layout=Layout(mode), finish=finish, arithmetic=arithmetic)
                        temp = simulate(w, order, Scenario("B3", cap, **cfg))
                        config = Scenario("B3", cap, **cfg, finalization="ordered_direct_csr")
                        direct = simulate(w, order, config)
                        self.assertEqual(direct["csr"], temp["csr"])
                        validation = validate_csr(w, order, config, direct["csr"])
                        self.assertTrue(validation["passed"])
                        self.assertEqual(direct["arithmetic_statistics"], validation["reference_statistics"])
                        self.assertEqual(direct["csr"]["indptr"], [0, 1, 1, 2, 2])
                        self.assertNotIn("temp_write", direct["events"])
                        self.assertNotIn("temp_read", direct["events"])
                        if finish:
                            row = 24 if mode == "F23" else 16
                            self.assertEqual(temp["kernel_dram_total_bytes"] - direct["kernel_dram_total_bytes"],
                                             4*row + 96)
                        else:
                            self.assertEqual(direct["events"]["partial_read"]["count"], 1)
                            self.assertEqual(direct["events"]["index_update"]["count"], 2)
                        self.assertEqual(direct["dram_high_water"]["temp"], 0)
                        d = direct["dram_capacity"]
                        self.assertEqual(d["final_csr_bytes"], direct["pcie"]["d2h"])
                        self.assertLessEqual(d["live_peak_bytes"]["total"], d["compact_region_footprint_bytes"])
                        self.assertLessEqual(d["compact_region_footprint_bytes"], d["reserved_address_span_bytes"])
                        self.assertEqual(d["live_bytes_at_end"]["spill"] + d["live_bytes_at_end"]["temp"], 0)
                        if mode != "FP32" and arithmetic == "value":
                            self.assertEqual(direct["csr"]["overflow"], [True, False])

    def test_direct_rejections_and_empty(self):
        w = workload([[1]], [(0, 1, 1), (0, 0, 1)])
        cfg = Scenario("B3", capacity(), finish=True, finalization="ordered_direct_csr")
        with self.assertRaisesRegex(ValueError, "nondecreasing"):
            simulate(w, schedule(w), cfg)
        order = schedule(w, [1, 0])
        with self.assertRaisesRegex(ValueError, "last-edge"):
            simulate(w, Schedule(order.order, np.array([False, True])), cfg)
        w = workload([[0]], [], cells=3)
        r = simulate(w, schedule(w), cfg)
        self.assertEqual(r["csr"]["indptr"], [0, 0, 0, 0])
        self.assertEqual(r["pcie"]["d2h"], 96)
        self.assertNotIn("index_read", r["events"])
        with self.assertRaisesRegex(ValueError, "Unsupported finalization"):
            Scenario("B3", capacity(), finalization="direct_if_proven")
        with self.assertRaisesRegex(ValueError, "Invalid B2 ablation"):
            Scenario("B3", capacity(), ablation="B2a")
        with self.assertRaisesRegex(ValueError, "staging"):
            Scenario("B2", capacity(), ablation="B2a")

    def test_oracle_and_hashes(self):
        w = workload([[1, 2]], [(0, 0, 2**-20), (0, 1, 1 - 2**-20)])
        order = schedule(w)
        observed = {}
        for arithmetic in ("support", "value"):
            cfg = Scenario("B3", capacity(acc=32), arithmetic=arithmetic)
            r = simulate(w, order, cfg)
            evidence = validate_csr(w, order, cfg, r["csr"])
            self.assertTrue(evidence["passed"])
            observed[arithmetic] = evidence
            if arithmetic == "value":
                r["csr"]["values"][0] += 2
                invalid = validate_csr(w, order, cfg, r["csr"])
                self.assertEqual((invalid["passed"], invalid["value_mismatches"], invalid["max_abs_error"]), (False, 1, 2))
            r["csr"]["indptr"][1] = 100
            self.assertFalse(validate_csr(w, order, cfg, r["csr"])["canonical"])
        self.assertEqual(observed["support"]["output_nnz"], 4)
        self.assertIsNone(observed["support"]["max_abs_error"])
        self.assertEqual(observed["value"]["output_nnz"], 2)
        self.assertEqual(observed["value"]["reference_statistics"]["rounded_unity"], 1)
        self.assertEqual(observed["value"]["reference_statistics"]["quantized_zero"], 1)
        self.assertNotEqual(observed["value"]["sha256"]["indptr"], observed["support"]["sha256"]["indptr"])
        self.assertEqual(input_signatures(w, order)["raw_contributions"], 4)
        self.assertNotEqual(input_signatures(w, order)["schedule_sha256"]["permutation"],
                            input_signatures(w, schedule(w, [1, 0]))["schedule_sha256"]["permutation"])

    def test_cli_validation_interface(self):
        w = workload([[1], [2]], [(0, 0, 1), (1, 1, 1)])
        with (patch("experiments.exp012.run.patch_inputs", return_value={"exp011_match": True}),
              patch("experiments.exp012.run.load_assignment_c",
                    return_value=({"all": w}, np.array([[0, 0], [0, 1]]))),
              patch("experiments.exp012.run.compare_exp011", return_value={"expected_float64_output_nnz": 2})):
            args = SimpleNamespace(data_root=Path("."), patch="synthetic", scope="all", schedule="cell")
            r = run_patch(args, Scenario("B3", capacity(), finalization="ordered_direct_csr"))
        self.assertTrue(r["passed"])
        self.assertNotIn("csr", r)
        self.assertTrue(r["output_validation"]["matches_exp011_float64_nnz"])

    def test_patch_fingerprints(self):
        with TemporaryDirectory(dir=Path("results/tmp").resolve()) as temp:
            root = Path(temp)
            h5 = root / "input_files/filtered_feature_bc_matrix.h5"
            h5.parent.mkdir()
            h5.write_bytes(b"synthetic H5 fingerprint placeholder")
            row = {"patch": "synthetic", "issues": ""}
            for role, folder in ROLE_DIRS.items():
                path = root / "paper_results/chunks" / folder / "synthetic.csv"
                path.parent.mkdir(parents=True)
                path.write_bytes(role.encode())
                row.update({f"{role}_bytes": path.stat().st_size, f"{role}_sha256": digest(path)})
            with (root / "patch_manifest.csv").open("w", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(row)
            (root / "metadata.json").write_text(json.dumps({"h5_sha256": digest(h5)}), encoding="utf-8")
            self.assertTrue(patch_inputs(root, "synthetic", root)["exp011_match"])
            h5.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "fingerprints"):
                patch_inputs(root, "synthetic", root)

    def test_seeded_oracle(self):
        rng = np.random.default_rng(123)
        for i in range(36):
            x = rng.integers(0, 4, size=(6, 5)) * rng.choice([0, 1, 1, 2048], size=(6, 5))
            edges = [(int(b), int(c), float(weight)) for b, c, weight in zip(
                rng.integers(0, 6, 12), rng.integers(0, 4, 12), rng.choice([0, 2**-25, 0.5, 1], 12))]
            w = workload(x, edges, cells=4)
            order = schedule(w, np.argsort(w.cells, kind="stable"))
            config = Scenario("B3", capacity(acc=58), Layout(("F18", "F23", "FP32")[i % 3]),
                              finish=bool(i % 2), arithmetic="value", finalization="ordered_direct_csr")
            r = simulate(w, order, config)
            self.assertEqual(r["status"], "ok")
            self.assertTrue(validate_csr(w, order, config, r["csr"])["passed"])

    def test_seeded_legacy_compatibility(self):
        rng = np.random.default_rng(812)
        for _ in range(200):
            x = rng.integers(0, 2, size=(8, 5))
            edges = [(int(b), int(c), 1.0) for b, c in zip(rng.integers(0, 8, 17), rng.integers(0, 4, 17))]
            w = workload(x, edges, cells=4, source="legacy")
            order = schedule(w, rng.permutation(len(edges)))
            cache, acc = int(rng.integers(0, 6))*8, int(rng.integers(5, 15))*8
            expected = legacy_traffic(w.counts, w.bins, w.cells, order.order, acc + cache, cache)
            result = simulate(w, order, Scenario("B0", Capacity(acc + cache, cache, acc)))
            self.assertEqual(result["traffic"], expected)
