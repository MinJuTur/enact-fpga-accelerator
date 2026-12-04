"""Hand-computable fixtures for the Phase 3 service and evidence boundaries."""
import unittest
from pathlib import Path

from .model import (capacity_status, conditional_threshold, device_service, dma,
                    kernel_bytes, validate_assumptions, validate_ledger)
from .model_inputs import load_inputs
from .phase3 import project, read_assumptions, summarize, trials

CONFIG = Path(__file__).with_name("phase3_assumptions.json")


def fixture():
    return dict(x_payload=40, x_pointer=8, partial_read=0, partial_write=0, schedule_control=76,
                address_index=12, output=96, output_reorder=0, kernel_bytes=232, raw_contributions=24,
                active_contributions=20, active_unity_contributions=12, active_nonunity_contributions=8,
                inactive_contributions=4, ingress_dram_bytes=100, preload_bytes=100, staging_read_bytes=0,
                staging_write_bytes=0, h2d_bytes=100, d2h_bytes=96, readback_bytes=96,
                edges=1, output_nnz=2, cells=1, row_retire=1, cache_misses=1,
                oversized_streamed_edges=0, map_probes=3, spill_events=0, reload_events=0,
                format="C3", schedule_start=36, schedule_end=48,
                map_lookup_bytes=12, kernel_including_map_sensitivity=244,
                x_amplified_packed16=64, x_amplified_section16=64,
                x_amplified_packed64=192, x_amplified_section64=192,
                cache_bytes=15960, accumulator_bytes=47880, reserve_bytes=1696, budget_kib=64,
                peak_accumulator=1000, peak_total_baseline_bytes=3000, peak_io_bytes=16)


class DeviceModelTest(unittest.TestCase):
    def setUp(self):
        _, config = read_assumptions(CONFIG)
        self.p = config["nominal"]
        self.r = fixture()

    def test_dma_byte_units_and_fixed_chunk_cost(self):
        p = dict(self.p, descriptor_bytes=32, descriptor_ns=2, dma_startup_ns=5,
                 host_staging_ns=2, dram_gbs=4)
        stream = dma(100, 80, 5, p)
        self.assertEqual((stream["link_ns"], stream["dram_ns"], stream["descriptors"]), (20, 20, 4))
        self.assertEqual(stream["total_ns"], 34)
        self.assertEqual(dma(100, 80, 5, dict(p, dma_merge="serial"))["total_ns"], 54)
        self.assertEqual(dma(0, 0, 5, p)["total_ns"], 0)
        with self.assertRaises(ValueError):
            dma(100, 80, 0, p)

    def test_full_device_serial_reference(self):
        p = dict(self.p, dma_merge="serial", kernel_merge="serial")
        s = device_service(self.r, p)
        self.assertAlmostEqual(s["kernel_ns"], sum(s["services_ns"].values()) + p["fill_drain_ns"])
        self.assertAlmostEqual(s["device_ns"], s["ingress"]["total_ns"]+s["kernel_ns"]+s["egress"]["total_ns"])
        with self.assertRaisesRegex(ValueError, "Invalid Host"):
            project(dict(cpu_ns=12, host_prep_ns=-1, host_post_ns=1), 2)

    def test_issue_ii_and_accumulator_bottleneck(self):
        p = dict(self.p, pe_lanes=2, clock_mhz=100, ii=2, issue_utilization=1,
                 accumulate_mops=1, fill_drain_ns=5)
        s = device_service(self.r, p)
        self.assertEqual(s["pe_effective_mops"], 100)
        self.assertEqual((s["multiplier_ns"], s["bypass_ns"], s["services_ns"]["issue"]), (80, 120, 200))
        self.assertEqual(s["services_ns"]["accumulate"], 20005)
        self.assertEqual(s["kernel_bottleneck"], "accumulate")
        self.assertEqual(s["kernel_ns"], 20010)
        independent = device_service(self.r, dict(p, unity_issue="independent", unity_rate_mops=300))
        self.assertEqual(independent["services_ns"]["issue"], 80)
        self.assertEqual(independent["kernel_ns"], s["kernel_ns"])

    def test_map_and_amplification_replace_only_x_and_schedule_span(self):
        validate_ledger(self.r)
        self.assertEqual(kernel_bytes(self.r, "logical"), 232)
        self.assertEqual(kernel_bytes(self.r, "map"), 244)
        self.assertEqual(kernel_bytes(self.r, "packed16"), 252)
        self.assertEqual(kernel_bytes(self.r, "section16"), 252)
        # Move an equally long schedule across a packed granule boundary.
        r = dict(self.r, schedule_start=60, schedule_end=72)
        self.assertEqual(kernel_bytes(r, "packed64"), 492)
        self.assertEqual(kernel_bytes(r, "section64"), 428)
        p = device_service(r, self.p, "section64")
        self.assertEqual(p["ingress"]["link_bytes"], 100)
        self.assertEqual(p["work"]["map_probes"], 0)
        self.assertEqual(device_service(r, self.p, "map")["work"]["map_probes"], 3)

    def test_output_and_empty_work(self):
        empty = dict.fromkeys(self.r, 0)
        empty["format"] = "C3"
        self.assertEqual(device_service(empty, self.p)["device_ns"], 0)
        empty.update(output=72, kernel_bytes=72, d2h_bytes=72, readback_bytes=72)
        modeled = device_service(empty, self.p)
        self.assertEqual(modeled["work"]["output_pointers"], 1)
        self.assertGreater(modeled["services_ns"]["emit"], 0)

    def test_invalid_input_and_capacity(self):
        for name, value in (("dram_gbs", 0), ("ii", -2), ("emit_mops", float("inf")),
                            ("issue_utilization", 1.2), ("descriptor_bytes", 1.2)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_assumptions(dict(self.p, **{name: value}))
        for key in ("kernel_bytes", "active_contributions", "ingress_dram_bytes"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_ledger(dict(self.r, **{key: self.r[key]+1}))
        with self.assertRaisesRegex(ValueError, "Missing"):
            validate_ledger({})
        self.assertEqual(capacity_status(self.r, self.p), "logical_fits_additional_resources_unverified")
        self.assertEqual(capacity_status(dict(self.r, budget_kib=128), self.p), "unsupported_capacity")
        self.assertEqual(capacity_status(dict(self.r, peak_io_bytes=45), self.p), "logical_capacity_exceeded")
        self.assertEqual(capacity_status(self.r, dict(self.p, extra_sram_bytes=1)), "additional_capacity_exceeded")

    def test_conditional_threshold_and_irreducible_floor(self):
        self.assertEqual(conditional_threshold(self.r, self.p, -1, "link")["status"], "nonpositive_host_budget")
        self.assertEqual(conditional_threshold(self.r, self.p, 4, "dram")["status"], "fixed_service_floor")
        p = dict(self.p, dma_merge="serial")
        target = device_service(self.r, p, scales={"link": 0.25})["device_ns"]
        tie = conditional_threshold(self.r, p, target, "link")
        self.assertAlmostEqual(tie["scale"], 0.25)

    def test_paired_median_and_component_median_differ(self):
        rows = [project(dict(cpu_ns=cpu, host_prep_ns=prep, host_post_ns=1), 1)
                for cpu, prep in ((100, 99), (10, 2), (9, 10))]
        summary = summarize(rows)
        self.assertEqual(summary["median_budget_ns"], 0)
        self.assertEqual(summary["component_median_budget_ns"], -1)
        self.assertEqual(summary["faster_count"], 1)

    def test_counterfactual_does_not_change_measured_pair(self):
        host = dict(common_ns=20, deltas={"format_exclusive": [3, 5]},
                    measured={"cpu_legacy": [dict(block=1, cpu_ns=10, prep_ns=9, post_ns=3)]})
        x, = trials(host, "B0", "controlled_files", "cpu_legacy")
        self.assertEqual((x["common_added_ns"], x["observed_c3_prep_ns"], x["host_prep_ns"]), (20, 9, 25))
        self.assertIn("independent", x["host_pair_evidence"])
        self.assertEqual(host["measured"]["cpu_legacy"][0]["prep_ns"], 9)
        with self.assertRaisesRegex(ValueError, "Missing candidate"):
            list(trials(host, "C3", "original_files", "cpu_checked_sort"))

    def test_published_sensitivity_and_unreplicated_host_join(self):
        root = Path(__file__).resolve().parents[2] / "results/tmp"
        if not all((root / scope / "host-handoff.json").is_file()
                   for scope in ("exp015-phase2c-final", "exp015-phase2b")):
            self.skipTest("Portable unit checkout without Phase 2 Host artifacts")
        rows, hosts, report = load_inputs(root/"exp015-phase2c-final", root/"exp015-phase2b")
        self.assertEqual((len(rows), len(hosts), report["sensitivity_checks"]), (24, 4, 96))
        self.assertEqual(len({r["host_observation_id"] for r in rows}), 4)


if __name__ == "__main__":
    unittest.main()
