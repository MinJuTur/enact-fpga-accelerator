"""Event, capacity, dependency and Phase 3 serial-reference regressions."""

from dataclasses import replace
from pathlib import Path
import unittest

from .async_model import Infeasible, Job, Policy, STAGES, check_trace, simulate
from .model_inputs import PATCHES
from .phase4 import compare_modes, job_from, summarize, verify


def policy(mode="independent", slots=8, host=100, dram=100, sram=64, duplex=True, shared=False):
    return Policy(mode, slots, host, dram, sram, duplex, shared)


def job(name="a", prep=1, ingress=2, kernel=3, egress=2, post=1, i=6, o=8):
    return Job(name, (prep, 0, ingress, kernel, 0, egress, post), i, o, 10, 64, 20, 10,
               ingress, egress, ingress/2, kernel/2, egress/2)


def events(result):
    return {(e["patch"], e["stage"]): e for e in result["events"]}


def overlap(a, b):
    return max(a["start_ns"], b["start_ns"]) < min(a["end_ns"], b["end_ns"])


class AsyncModelTests(unittest.TestCase):
    def test_single_patch_phase3_components_and_zero_copy_timing(self):
        j = replace(job(), durations=(1, .2, 2, 3, .3, 2, 1))
        for mode in ("sync", "independent", "shared"):
            r = simulate([j], policy(mode))
            self.assertEqual(r["makespan_ns"], 9.5)
            self.assertEqual(r["first_ns"], 9.5)

    def test_no_overlap_serial_sum_for_uneven_sizes(self):
        jobs = [job(), job("b", prep=2, ingress=1, kernel=2, i=9, o=13)]
        r = simulate(jobs, policy("sync", slots=1))
        self.assertEqual(r["makespan_ns"], sum(sum(j.durations) for j in jobs))
        self.assertEqual(events(r)["b","prep"]["start_ns"], 9)
        self.assertEqual(r["peak"]["dram"], 22)

    def test_hand_calculated_independent_pipeline(self):
        r = simulate([job(), job("b")], policy())
        self.assertEqual(r["makespan_ns"], 12)
        self.assertEqual(r["first_ns"], 9)
        self.assertEqual(r["completion_intervals_ns"], [3])
        self.assertEqual(r["active"], 40)

    def test_link_duplex_and_single_engine(self):
        jobs = [job(prep=0, ingress=1, kernel=1, egress=4), job("b", prep=3, ingress=5)]
        dual = events(simulate(jobs, policy()))
        single = events(simulate(jobs, policy(duplex=False)))
        self.assertTrue(overlap(dual["a","egress"], dual["b","ingress"]))
        self.assertFalse(overlap(single["a","egress"], single["b","ingress"]))

    def test_host_prep_and_post_share_worker(self):
        r = simulate([job(), job("b", prep=10), job("c")], policy())
        pairs = events(r)
        self.assertFalse(overlap(pairs["a","post"], pairs["b","prep"]))
        self.assertTrue(all("host_worker" in e["resources"] for e in r["events"]
                            if e["stage"] in ("prep","post","ingress_stage","egress_stage")))
        self.assertGreaterEqual(r["makespan_ns"], r["locks_ns"]["host_worker"])

    def test_dram_reservations_prevent_kernel_dma_overlap(self):
        jobs = [job(), job("b")]
        ideal = events(simulate(jobs, policy()))
        shared = events(simulate(jobs, policy(shared=True)))
        self.assertTrue(overlap(ideal["a","kernel"], ideal["b","ingress"]))
        self.assertFalse(overlap(shared["a","kernel"], shared["b","ingress"]))

    def test_slots_backpressure_and_scope_of_release(self):
        jobs = [job(), job("b")]
        one = simulate(jobs, policy(slots=1))
        two = simulate(jobs, policy(slots=2))
        self.assertGreater(one["makespan_ns"], two["makespan_ns"])
        self.assertGreater(events(one)["b","prep"]["buffer_wait_ns"], 0)
        inventory = set()
        for e in one["buffer_trace"]:
            pair = (e["pool"], e["patch"])
            if e["action"]=="allocate":
                self.assertNotIn(pair, inventory)
                inventory.add(pair)
            else:
                inventory.remove(pair)
                self.assertIn((e["stage"], e["pool"]), {
                    ("ingress","host_input"), ("kernel","dram_input"), ("kernel","sram"),
                    ("egress","dram_output"), ("post","host_output")})
        self.assertFalse(inventory)

    def test_output_slot_delays_next_kernel(self):
        r = simulate([job(egress=10), job("b")], policy(slots=1))
        self.assertGreaterEqual(events(r)["b","kernel"]["start_ns"], events(r)["a","egress"]["end_ns"])
        self.assertGreater(events(r)["b","kernel"]["buffer_wait_ns"], 0)

    def test_capacity_exceedance_all_levels(self):
        for p in (policy(host=7), policy(dram=13), policy(sram=63)):
            with self.assertRaisesRegex(Infeasible, "capacity"):
                simulate([job()],p)

    def test_zero_events_and_zero_work(self):
        j=Job("a",(0,)*7,0,0,0,0)
        r=simulate([j,replace(j, patch="b")],policy(host=0,dram=0,sram=0))
        self.assertEqual(r["makespan_ns"], 0)
        self.assertEqual(r["completion_intervals_ns"], [0])
        self.assertEqual(len(r["events"]), 14)

    def test_detect_deadlock_and_bad_contract(self):
        jobs=[job(prep=0,ingress=1,kernel=5),job("b",prep=0,i=8,o=6)]
        with self.assertRaisesRegex(Infeasible, "Deadlock"):
            simulate(jobs,policy(host=10,dram=14))
        with self.assertRaisesRegex(ValueError,"Mixed"):
            simulate([job(), replace(job("b"), contract="different")],policy())

    def test_detect_unfinished_and_malformed_resource_trace(self):
        j=job()
        r=simulate([j],policy())
        with self.assertRaisesRegex(ValueError,"Missing"):
            check_trace([j],r["events"][:-1],policy(),r["makespan_ns"])
        with self.assertRaisesRegex(ValueError,"service exceeds"):
            simulate([replace(j,kernel_dram_ns=10)],policy())
        two = [job(), job("b")]
        res = simulate(two, policy())
        with self.assertRaisesRegex(ValueError,"dependency|bound"):
            check_trace(two, res["events"], policy(), res["makespan_ns"]-1)

    def test_summary_keeps_boundary_specific_metrics_and_omits_unrun_comparisons(self):
        row = dict(order="fixed", scenario="nominal", budget_kib=64, format="C3", memory="M1",
                   policy="shared_2", block=1, status="ok", makespan_ns=8, checked_projection_to_async=None)
        summary = summarize([dict(row, boundary="original_files"),
                             dict(row, boundary="prepared", checked_projection_to_async=1.25),
                             dict(row, boundary="preencoded_host")])
        self.assertIsNone(summary[0]["median_checked_projection_to_async"])
        self.assertEqual(summary[1]["median_checked_projection_to_async"], 1.25)
        self.assertEqual(compare_modes(summary[2:]), [])

    def test_verify_phase3_single_and_batch_no_overlap(self):
        root = Path(__file__).resolve().parents[2] / "results/tmp"
        phase3, host = root/"exp015-phase3-final", root/"exp015-phase2c-final"
        if not (phase3/"phase4-handoff.json").is_file():
            self.skipTest("No local Phase 3 replay artifacts")
        projections, service, joined, _ = verify(phase3,host)
        jobs = []
        for patch in PATCHES:
            row = projections[patch,64,"C3","M1","nominal","prepared","cpu_legacy",1]
            j=job_from(row, service[patch,64,"C3","M1","nominal"], joined[patch,64,"C3","M1"], "prepared")
            self.assertAlmostEqual(simulate([j], policy("sync",host=10**9,dram=10**9,sram=65536))["makespan_ns"],
                                   float(row["predicted_sync_ns"]))
            jobs.append(j)
        self.assertAlmostEqual(simulate(jobs,policy("sync",host=10**9,dram=10**9,sram=65536))["makespan_ns"],
                               sum(sum(j.durations) for j in jobs))


if __name__ == "__main__":
    unittest.main()
