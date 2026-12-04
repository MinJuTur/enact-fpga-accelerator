"""Regressions for frozen held-out connections and non-preemptive post priority."""

import unittest

from .async_model import Infeasible, simulate
from .phase5 import AXES, HELD, PATCHES
from .phase5_evaluate import run_sequence, sample, scenarios
from .phase5_host import evidence
from .test_async_model import job, policy


class Phase5Test(unittest.TestCase):
    def test_explicit_post_first_matches_downstream_policy(self):
        jobs = [job("a", prep=5, ingress=1, kernel=1, egress=1),
                job("b", prep=13, ingress=1), job("c", prep=10)]
        p = policy("shared", slots=2, duplex=False, shared=True)
        result = simulate(jobs, p)
        self.assertEqual(result, simulate(jobs, p, post_first=True))
        events = {(e["patch"],e["stage"]):e for e in result["events"]}
        self.assertLess(events["a","post"]["ready_ns"], events["c","prep"]["end_ns"])
        self.assertEqual(events["a","post"]["start_ns"], events["c","prep"]["end_ns"])

    def test_held_out_scope_and_evidence_keys(self):
        self.assertTrue(set(HELD).isdisjoint(PATCHES))
        for patch in HELD:
            proof, packets, rows = evidence(patch)
            self.assertEqual(len(rows), 6)
            self.assertEqual(set(packets), {("B0",), ("C3",)})
            for row in rows:
                self.assertEqual(row["csr_values_sha256"], proof["csr"][row["format"]]["sha256"]["values"])

    def test_held_out_sample_uses_measured_format_and_adds_common_once(self):
        h = {"p": ({("prepared",1,"B0"):{"wall_ns":30},
                    ("prepared",1,"C3"):{"wall_ns":40},
                    ("prepared",1,"post"):{"wall_ns":5},
                    ("prepared",1,"cpu_legacy"):{"wall_ns":20}}, 60)}
        b0 = sample(h, "p", "controlled_files", "B0", 1)
        self.assertEqual((b0["cpu_ns"], b0["host_prep_ns"], b0["host_post_ns"]), (80, 90, 5))
        self.assertEqual(sample(h,"p","prepared","C3",1)["host_prep_ns"], 40)

    def test_byte_cap_keeps_rejections(self):
        c3 = [job("a", i=4, o=6), job("b", i=5, o=6)]
        b0 = [job("a", i=9, o=6), job("b", i=10, o=6)]
        self.assertEqual(run_sequence(c3,64,"tight_bytes",c3)[1], 11)
        with self.assertRaises(Infeasible):
            run_sequence(b0,64,"tight_bytes",c3)

    def test_infinite_issue_and_internal_stream_are_separate_axes(self):
        axes = {"sensitivity":{"issue":AXES["issue"],"internal_gbs":[4]}}
        rows = {name:(p,scale,internal) for name,p,scale,internal in scenarios(axes, {})}
        self.assertEqual(rows["issue=infinite"][1]["issue"], float("inf"))
        self.assertEqual(rows["internal_gbs=4"], ({}, {}, 4))
