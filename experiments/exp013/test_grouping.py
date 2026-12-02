"""Hand-ledger, schedule, capacity and independent integer CSR fixtures."""
import unittest

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.formats import Capacity
from experiments.exp012.phase4 import Profile
from experiments.exp012.whole_cell import simulate
from experiments.exp012.workload import Workload

from .grouping import POLICIES, Footprint, Plan, Prepared, build_plan
from .model import baseline_config, choose, compile_groups, estimate, execute, validate
from .run import run_cases


def fixture(counts, edges, cells, *, xy=None, cache=0, acc=2048, staging=6, arithmetic="value"):
    bins, targets, weights = zip(*edges) if edges else ((), (), ())
    x = csr_matrix(np.asarray(counts, dtype=np.uint16))
    work = Workload(x, np.asarray(bins, dtype=np.int64), np.asarray(targets, dtype=np.int64),
                    np.asarray(weights, dtype=float), cells)
    coords = xy if xy is not None else [(0, i) for i in range(x.shape[0])]
    cap = Capacity(cache + acc + staging + 176, cache, acc, staging, 16, 16, 128, 16)
    config = baseline_config(cap, arithmetic)
    prepared = Prepared(work, coords)
    return prepared, Footprint(prepared, config), config


class GroupingTest(unittest.TestCase):
    def check_run(self, inputs, plan, *, trace=False):
        prepared, footprint, config = inputs
        result = execute(prepared, plan, footprint, config, trace=trace)
        self.assertEqual(result["status"], "ok")
        audit = validate(prepared, config, result)
        self.assertTrue(audit["passed"], audit)
        self.assertEqual(audit["value_mismatches"], 0)
        self.assertEqual(audit["overflow_mismatches"], 0)
        self.assertTrue(all(n == 0 for n in result["live"].values()))
        self.assertLessEqual(result["peak"]["total"], config.capacity.total)
        if plan.groups:
            self.assertEqual(result["processed_edges"], len(prepared.work.bins))
            self.assertEqual(result["output_rows"], prepared.work.cell_count)
            self.assertNotIn("partial_write", result["events"])
            self.assertNotIn("partial_read", result["events"])
        return result

    def test_singleton_matches_original_b3(self):
        inputs = fixture([[1, 2]], [(0, 0, .5), (0, 1, .5)], 2, cache=32)
        prepared, footprint, config = inputs
        plan = build_plan(prepared, footprint, "fixed2", config.capacity.accumulator, max_group=1)
        self.assertEqual(plan.policy, "cell_cached")
        result = self.check_run(inputs, plan)
        original = simulate(prepared.work, prepared.baseline, config)
        self.assertEqual({key: result[key] for key in original}, original)

    def test_disjoint_groups_and_ordered_waiting(self):
        inputs = fixture([[1, 0], [0, 2]], [(0, 1, 1), (1, 0, 1)], 2)
        result = self.check_run(inputs, Plan("fixed2", ((0, 1),), True), trace=True)
        self.assertEqual(result["breakdown"]["x_payload"], 12)
        self.assertEqual(result["breakdown"]["x_pointer"], 32)
        self.assertEqual(result["completed_waiting_rows_peak"], 1)
        self.assertEqual(result["csr"]["indices"], [1, 0])
        self.assertEqual(result["kernel_dram_total_bytes"], 324)
        self.assertEqual(choose(*inputs, "adaptive")[0].policy, "cell_cached")

    def test_multicast_two_and_three_manual_ledger(self):
        for cells, top_bytes, grouped_bytes in ((2, 328, 324), (3, 424, 396)):
            with self.subTest(cells=cells):
                inputs = fixture([[2, 3]], [(0, c, .25) for c in range(cells)], cells)
                base = self.check_run(inputs, Plan("cell_cached", (), True))
                plan, compiled, decision = choose(*inputs, "adaptive")
                group = self.check_run(inputs, plan)
                self.assertEqual(plan.groups, (tuple(range(cells)),))
                self.assertEqual(base["kernel_dram_total_bytes"], top_bytes)
                self.assertEqual(group["kernel_dram_total_bytes"], grouped_bytes)
                self.assertEqual(group["breakdown"]["x_payload"], 12)
                self.assertEqual(group["breakdown"]["x_pointer"], 16)
                self.assertEqual(group["bin_dispatches"], 1)
                self.assertEqual(group["fanout_updates"], cells*2)
                self.assertEqual(decision["estimates"][plan.policy]["predicted_gain"], top_bytes-grouped_bytes)
                self.assertEqual(estimate(*inputs, plan, compiled), group["breakdown"])
                self.assertEqual(group["events"]["streamed_edge"]["count"], 1)
                self.assertEqual(group["pcie"]["h2d_schedule"], 64+12*cells+16+4*cells)
                self.assertEqual(group["dma_dram"]["dma_preload"],
                                 group["pcie"]["h2d_x"]+group["pcie"]["h2d_schedule"])

    def test_cache_hits_and_cost_fallback(self):
        inputs = fixture([[2, 3]], [(0, 0, .5), (0, 1, .5)], 2, cache=28)
        prepared, footprint, config = inputs
        base = self.check_run(inputs, Plan("cell_cached", (), True))
        group = self.check_run(inputs, Plan("fixed2", ((0, 1),), True))
        self.assertEqual(base["events"]["cache_hit"]["count"], 1)
        self.assertEqual(base["breakdown"]["x_payload"], group["breakdown"]["x_payload"])
        self.assertEqual(base["breakdown"]["x_pointer"], group["breakdown"]["x_pointer"])
        self.assertEqual(group["kernel_dram_total_bytes"]-base["kernel_dram_total_bytes"], 24)
        selected, _, decision = choose(prepared, footprint, config, "adaptive")
        self.assertEqual(selected.policy, "cell_cached")
        self.assertEqual(decision["fallback_reason"], "no_positive_feasible_group")
        self.assertEqual(decision["estimates"]["fixed2"]["predicted_gain"], -24)
        mixed = fixture([[2, 3], [1, 0], [0, 1]],
                        [(0, 0, .5), (0, 1, .5), (1, 2, 1), (2, 3, 1)], 4)
        selected, _, decision = choose(*mixed, "adaptive")
        self.assertEqual(selected.policy, "cell_cached")
        fixed = decision["estimates"]["fixed2"]
        self.assertEqual(fixed["delta"]["x_payload"] + fixed["delta"]["x_pointer"], 28)
        self.assertEqual(fixed["predicted_gain"], -20)

    def test_capacity_exact_fit_one_byte_over_and_oversized_cell(self):
        for acc, expected in ((104, "ok"), (103, "infeasible")):
            inputs = fixture([[1]], [(0, 0, .5), (0, 1, .5)], 2, acc=acc)
            prepared, footprint, config = inputs
            plan = Plan("fixed2", ((0, 1),), True)
            self.assertEqual(footprint.required(plan.groups[0]), 104)
            self.assertEqual(execute(prepared, plan, footprint, config)["status"], expected)
            if expected == "ok":
                self.assertEqual(self.check_run(inputs, plan)["peak"]["accumulator"], acc)
            else:
                self.assertEqual(choose(*inputs, "adaptive")[0].policy, "cell_cached")
        prepared, footprint, config = fixture([[1]], [(0, 0, 1)], 1, acc=23)
        self.assertEqual(execute(prepared, Plan("cell_cached", (), True), footprint, config)["status"], "infeasible")
        split = fixture([[1]], [(0, c, .25) for c in range(4)], 4, acc=104)
        split_plan = choose(*split, "fixed4")[0]
        self.assertEqual(split_plan.groups, ((0, 1), (2, 3)))
        self.check_run(split, split_plan)

    def test_count_byte_spatial_and_nonordinal_output(self):
        inputs = fixture([[1, 0, 0, 0], [0, 1, 0, 0], [1, 1, 1, 1]],
                         [(0, 0, .5), (1, 0, .5), (2, 0, .5),
                          (0, 1, .5), (1, 1, .5), (2, 2, .5)], 3,
                         xy=[(0, 0), (0, 0), (0, 90)])
        prepared, footprint, config = inputs
        count, _ = choose(*inputs, "shared_count", max_group=2)[:2]
        size, _ = choose(*inputs, "shared_bytes", max_group=2)[:2]
        spatial, _ = choose(*inputs, "spatial", max_group=2)[:2]
        # Two one-entry reads are 44 B. The four-entry read is 40 B.
        self.assertEqual(count.groups[0], (0, 1))
        self.assertEqual(size.groups[0], (0, 1))
        self.assertEqual(spatial.groups[0], (0, 1))

        wide = fixture([[1, 0, 0, 0, 0], [0, 1, 0, 0, 0], [1, 1, 1, 1, 1]],
                       [(int(b), int(c), float(w)) for b, c, w in
                        zip(prepared.work.bins, prepared.work.cells, prepared.work.weights)], 3)
        count = choose(*wide, "shared_count", max_group=2)[0]
        size = choose(*wide, "shared_bytes", max_group=2)[0]
        self.assertEqual(count.groups[0], (0, 1))
        self.assertEqual(size.groups, ((0, 2), (1,)))
        self.assertFalse(size.ordered)
        result = self.check_run(wide, size)
        for event in ("temp_read", "temp_write"):
            tally = result["events"][event]
            self.assertEqual(tally["payload"]+tally["metadata"], 120)
        self.assertEqual(result["breakdown"]["address_index"], 192)
        self.assertEqual(result["breakdown"]["output"], 192)
        self.assertEqual(result["breakdown"]["output_reorder"], 240)
        with self.assertRaisesRegex(ValueError, "ordinal"):
            execute(wide[0], Plan("bad", size.groups, True), wide[1], wide[2])

    def test_group_boundary_rereads(self):
        inputs = fixture([[1, 2]], [(0, c, .25) for c in range(4)], 4)
        result = self.check_run(inputs, Plan("fixed2", ((0, 1), (2, 3)), True))
        self.assertEqual(result["events"]["x_pointer_read"]["count"], 2)
        self.assertEqual(result["breakdown"]["x_payload"], 24)
        self.assertEqual(result["fanout_updates"], 8)

    def test_q_zero_unity_empty_rows_and_sticky_overflow(self):
        inputs = fixture([[2048, 1], [1, 0], [0, 2], [0, 0], [3, 0]],
                         [(0, 0, 1), (1, 0, 1), (2, 1, 2**-20),
                          (3, 2, 1), (4, 4, 1), (1, 1, 0)], 5)
        result = self.check_run(inputs, Plan("spatial", ((0, 4), (1, 2, 3)), False))
        self.assertEqual(result["csr"], dict(indptr=[0, 2, 2, 2, 2, 3], indices=[0, 1, 0],
                                             values=[(1 << 29)-1, 1 << 18, 3 << 18],
                                             overflow=[True, False, False]))
        self.assertEqual(result["fanout_updates"], 4)

    def test_invalid_edge_assignment_and_batch_records(self):
        prepared, footprint, config = fixture([[1, 2]], [(0, 0, .5), (0, 1, .5)], 2)
        plan = Plan("fixed2", ((0, 1),), True)
        batches, order = compile_groups(prepared, plan)
        with self.assertRaisesRegex(ValueError, "permutation"):
            execute(prepared, plan, footprint, config, ([[batches[0][0]]*2], order))
        with self.assertRaisesRegex(ValueError, "partition"):
            execute(prepared, Plan("bad", ((0, 0),), True), footprint, config)
        profile = Profile()
        results = run_cases(prepared, [64, 512], ["support", "value"], ["cell_cached", "adaptive"], profile)
        self.assertEqual(len(results), 8)
        self.assertTrue(all(record["validation"]["passed"] for record in results))
        self.assertTrue(all("csr" not in record["result"] for record in results))
        self.assertTrue(all("group_boundaries" in record["result"]["input"]["schedule_sha256"]
                            for record in results))
        self.assertTrue(any(row["phase"] == "candidate_prediction" for row in profile.rows))
        matrix = run_cases(prepared, [64], ["value"], POLICIES, Profile())
        self.assertEqual(matrix[-1]["observed_static_oracle"]["policy"], "cell_cached")
        self.assertEqual(matrix[-1]["observed_static_oracle"]["adaptive_regret_bytes"], 0)

    def test_empty_workload_and_all_fixed_sizes(self):
        empty = fixture([[0, 0]], [], 4)
        result = self.check_run(empty, choose(*empty, "fixed4")[0])
        self.assertEqual(result["csr"]["indptr"], [0, 0, 0, 0, 0])
        inputs = fixture([[1, 2]], [(0, c, .5) for c in range(17)], 17)
        for size in (2, 4, 8, 16):
            plan = choose(*inputs, f"fixed{size}")[0]
            self.assertEqual(tuple(map(len, plan.groups)), (size,)*(16//size) + (1,))
            self.check_run(inputs, plan)


if __name__ == "__main__":
    unittest.main()
