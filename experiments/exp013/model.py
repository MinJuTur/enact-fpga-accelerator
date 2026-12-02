"""Spill-free grouped B3 model and independent pre-execution traffic estimate."""
from dataclasses import asdict, replace
from itertools import chain, groupby

import numpy as np

from experiments.exp012.formats import FORMATS, align8
from experiments.exp012.validation import array_hash, validate_csr
from experiments.exp012.whole_cell import Scenario, WholeCell, simulate
from experiments.exp012.workload import schedule

from .grouping import GROUP_HEADER, MEMBER_BYTES, MEMBER_STATE, build_plan


def compile_groups(prepared, plan):
    batches = [prepared.ordered_edges(group) for group in plan.groups]
    order = schedule(prepared.work, [e for batch in batches for e in batch])
    return batches, order


def bin_runs(work, edges):
    for b, edges_for_bin in groupby(edges, key=lambda edge: int(work.bins[edge])):
        yield b, list(edges_for_bin)


def breakdown(events):
    def size(*names):
        return sum(item["payload"] + item["metadata"] for name in names if (item := events.get(name)))

    return dict(x_payload=size("input_read"), x_pointer=size("x_pointer_read"),
                partial_read=size("partial_read"), partial_write=size("partial_write"),
                schedule_control=size("kernel_header", "schedule_read", "group_schedule_read"),
                address_index=size("index_init", "index_read", "index_update"),
                output=size("final_write"), output_reorder=size("temp_read", "temp_write"))


class Grouped(WholeCell):
    """Reuse B3 input, transfer and CSR primitives with a group-level accumulator."""

    def __init__(self, prepared, plan, footprint, config, order, *, trace=False):
        # The base ordered-direct state machine is used only for ungrouped execution.
        super().__init__(prepared.work, order, replace(config, finalization="temp_rows_then_csr"),
                         trace=trace)
        self.prepared, self.plan, self.footprint = prepared, plan, footprint
        self.fanout_updates = self.group_bin_reads = self.group_meta_peak = 0
        self.waiting_row_peak = 0

    def initialize(self):
        super().initialize()
        size = self.plan.metadata
        # Reserve a separate group schedule region after B3's CSR arena.
        start = align8(self.addresses["end"])
        if start + size > 1 << 64:
            raise ValueError("Group schedule exceeds u64 logical DRAM space")
        self.addresses.update(group_schedule=start, group_schedule_end=start + size)
        for name in ("h2d_schedule", "dma_preload"):
            self.ledger.add(name, metadata=size, copies=0)
        self.external_change("input", size)

    def complete_row(self, cell, row):
        if cell in self.finalized:
            raise AssertionError("Duplicate completed row")
        self.finalized.add(cell)
        if self.plan.ordered:
            self.emit_direct(cell, row)
        elif row:
            self.temporary[cell] = self.write_record("temp", "temp_write", row)
            self.index("update")
        self.ledger.add("cell_finalized")
        return self.layout.accumulator(len(row)) if row else 0

    def process_group(self, group, edges):
        cap, memory, work = self.config.capacity, self.memory, self.work
        header = GROUP_HEADER + MEMBER_STATE * len(group)
        self.transfer("group_schedule_read", metadata=GROUP_HEADER + MEMBER_BYTES*len(group))
        rows = {c: {} for c in group}
        pending = {c: len(self.prepared.by_cell[c]) for c in group}
        for c in group:
            if self.prepared.by_cell[c]:
                self.index("read")
        memory.change("group_open", resident=header)
        self.group_meta_peak = max(self.group_meta_peak, header)
        row_bytes = 0
        seen_edges = 0
        next_output = 0
        runs = bin_runs(work, edges)
        # A zero-edge first step completes empty rows without issuing an X access.
        for b, members in chain(((None, ()),), runs):
            state_bytes = header + self.layout.edge_bytes * len(members)
            memory.change("fanout_open", resident=row_bytes + state_bytes)
            self.group_meta_peak = max(self.group_meta_peak, state_bytes)
            self.transfer("schedule_read", metadata=self.layout.edge_bytes * len(members), copies=len(members))
            active = [(int(work.cells[e]), self.layout.encode(work.weights[e])
                       if self.config.arithmetic == "value" else None)
                      for e in members if self.footprint.active[e]]
            first, end = map(int, work.counts.indptr[b:b+2]) if b is not None else (0, 0)
            if b is not None:
                self.input_row(b, end-first, bool(active))
            self.group_bin_reads += bool(active)
            self.fanout_updates += (end-first)*len(active)
            seen_edges += len(members)
            # A streamed entry is consumed by all retained targets before the next entry.
            if active and end > first and self.staged is None:
                memory.change("stream_entry", staging=self.layout.x_bytes)
            for i in range(first, end) if active else ():
                gene = int(work.counts.indices[i])
                count = int(work.counts.data[i])
                for c, weight in active:
                    row = rows[c]
                    if gene not in row:
                        old = self.layout.accumulator(len(row)) if row else 0
                        row_bytes += self.layout.accumulator(len(row)+1) - old
                        memory.change("group_insert", resident=row_bytes + state_bytes)
                    if weight is None:
                        row[gene] = None
                    else:
                        memory.change("pe_update", pe=16)
                        row[gene] = self.layout.accumulate(row.get(gene, (0, False)),
                                                           self.layout.product(count, weight))
                        memory.change("pe_release", pe=0)
            for e in members:
                pending[int(work.cells[e])] -= 1
            if self.plan.ordered:
                ready = []
                while next_output < len(group) and pending[group[next_output]] == 0:
                    ready.append(group[next_output])
                    next_output += 1
            else:
                ready = [c for c in rows if pending[c] == 0]
            memory.change("fanout_release", resident=row_bytes + header,
                          staging=memory.current["staging"] if self.staged is not None else 0)
            for c in ready:
                row_bytes -= self.complete_row(c, rows.pop(c))
                memory.change("output_release", resident=row_bytes + header)
            self.waiting_row_peak = max(self.waiting_row_peak,
                                        sum(bool(row) and pending[c] == 0 for c, row in rows.items()))
        if rows or row_bytes:
            raise AssertionError("Group closed with incomplete rows")
        memory.change("group_close", resident=0)
        return seen_edges

    def drain_groups(self):
        for cell in range(self.work.cell_count) if not self.plan.ordered else ():
            record = self.temporary.pop(cell, None)
            self.index("read")
            if record is None:
                self.emit_output(())
                continue
            n = len(record.entries)
            payload, metadata = self.row_bytes(n)
            self.transfer("temp_read", payload, metadata, n)
            self.memory.change("forward_fragment", io=min(16, payload + metadata))
            self.emit_output(record.entries, encoded=True)
            self.memory.change("forward_release", io=0)
            self.release_record("temp", record)
        n = len(self.indices)
        metadata = FORMATS["output"]["header_bytes"] + 8*len(self.indptr)
        self.external_change("output", FORMATS["output"]["header_bytes"] + 8)
        self.transfer("final_write", metadata=metadata, output=True)
        for event in ("d2h", "dma_readback"):
            self.ledger.add(event, self.layout.row_payload(n), metadata + 4*n, n)

    def run_groups(self, batches):
        self.initialize()
        count = 0
        for group, edges in zip(self.plan.groups, batches, strict=True):
            self.ledger.edge = self.memory.edge = group[0]
            count += self.process_group(group, edges)
        self.ledger.edge = self.memory.edge = "drain"
        self.drain_groups()
        if (count != len(self.work.bins) or len(self.finalized) != self.work.cell_count
                or len(self.indptr) != self.work.cell_count + 1 or self.temporary
                or any(self.live_record_counts.values())):
            raise AssertionError("Incomplete grouped execution or drain")
        self.cache.clear()
        self.staged = None
        self.memory.change("drained", cache=0, staging=0, control=0)
        self.finalized.clear()
        csr = dict(indptr=self.indptr, indices=self.indices, values=self.values, overflow=self.overflow)
        return self.ledger.report(explicit=True) | dict(
            status="ok", csr=csr, capacity=asdict(self.config.capacity), peak=self.memory.peak,
            capacity_checks=self.memory.checks, occupancy_trace=self.memory.trace,
            group_metadata_peak=self.group_meta_peak, bin_dispatches=self.group_bin_reads,
            completed_waiting_rows_peak=self.waiting_row_peak,
            fanout_updates=self.fanout_updates, processed_edges=count, output_rows=len(self.indptr)-1,
            live=dict(self.memory.current, temporary=0, spilled=0),
            address_regions=self.addresses, dram_live_peak=self.external_peak,
            dram_high_water=self.offsets)


def baseline_config(capacity, arithmetic):
    if (capacity.staging or 0) < 6:
        raise ValueError("Grouped streaming requires room for one packed X entry")
    return Scenario("B3", capacity, finish=True, arithmetic=arithmetic, finalization="ordered_direct_csr")


def estimate(prepared, footprint, config, plan, compiled=None):
    """Replay only X access metadata. Price output with a capped row-nnz upper bound."""
    work = prepared.work
    reader = WholeCell(work, prepared.baseline, config)
    if not plan.groups:
        for e in prepared.baseline.order:
            b = int(work.bins[e])
            reader.input_row(b, int(prepared.sizes[b]), bool(footprint.active[e]))
    else:
        for batch in compiled[0]:
            for b, edges in bin_runs(work, batch):
                reader.input_row(b, int(prepared.sizes[b]), any(footprint.active[e] for e in edges))
    idx = FORMATS["spill"]["index_entry_bytes"]
    output = (FORMATS["output"]["header_bytes"] + 8*(work.cell_count+1)
              + config.output_bytes*sum(footprint.row_nnz))
    index = idx*(work.cell_count + sum(bool(edges) for edges in prepared.by_cell))
    reorder = 0
    if not plan.ordered:
        index += idx*(work.cell_count + sum(n > 0 for n in footprint.row_nnz))
        reorder = 2*sum(config.layout.row_payload(n) + config.layout.row_metadata(n)
                        for n in footprint.row_nnz if n)
    # Direct B3 has at most one live cell. The grouped plan has a spill-free certificate.
    return dict(x_payload=reader.ledger.size("input_read"), x_pointer=reader.ledger.size("x_pointer_read"),
                partial_read=0, partial_write=0, schedule_control=FORMATS["schedule"]["patch_header_bytes"]
                + config.layout.edge_bytes*len(work.bins) + plan.metadata,
                address_index=index, output=output, output_reorder=reorder)


def execute(prepared, plan, footprint, config, compiled=None, *, trace=False):
    work = prepared.work
    if not plan.groups:
        result = simulate(work, prepared.baseline, config, trace=trace)
        order = prepared.baseline
    else:
        members = sorted(c for group in plan.groups for c in group)
        if members != list(range(work.cell_count)):
            raise ValueError("Groups must partition every cell exactly once")
        if any(not group or tuple(sorted(group)) != group for group in plan.groups):
            raise ValueError("Group rows must have increasing ordinals")
        if plan.ordered and any(a[-1] >= b[0] for a, b in zip(plan.groups, plan.groups[1:])):
            raise ValueError("Ordered group output requires increasing ordinal ranges")
        if any(footprint.required(group) > config.capacity.accumulator for group in plan.groups):
            return {"status": "infeasible", "reason": "group bound exceeds accumulator partition"}
        batches, order = compiled or compile_groups(prepared, plan)
        flat = [e for batch in batches for e in batch]
        checked = schedule(work, flat)
        if (len(batches) != len(plan.groups) or not np.array_equal(flat, order.order)
                or not np.array_equal(order.last, checked.last)
                or any(not all(int(work.cells[e]) in group for e in batch)
                       for group, batch in zip(plan.groups, batches))):
            raise ValueError("Group edge batches do not match assigned cells")
        result = Grouped(prepared, plan, footprint, config, order, trace=trace).run_groups(batches)
    boundaries = np.cumsum([0] + [len(g) for g in plan.groups], dtype=np.int64)
    result["input"] = prepared.signatures | {"schedule_sha256": dict(
        permutation=array_hash(order.order, "<u8"), last=array_hash(order.last, "|u1"),
        group_boundaries=array_hash(boundaries, "<u8"),
        group_cells=array_hash([c for g in plan.groups for c in g], "<u4"))}
    if result["status"] == "ok":
        result["breakdown"] = breakdown(result["events"])
        if sum(result["breakdown"].values()) != result["kernel_dram_total_bytes"]:
            raise AssertionError("Unclassified kernel DRAM traffic")
    return result


def validate(prepared, config, result, *, reference=None):
    return validate_csr(prepared.work, prepared.canonical, config, result["csr"], reference=reference)


def choose(prepared, footprint, config, policy, *, max_group=16, lookahead=32, baseline=None):
    base_plan = build_plan(prepared, footprint, "cell_cached", config.capacity.accumulator)
    if baseline is None:
        baseline = estimate(prepared, footprint, config, base_plan)
    if policy == "cell_cached":
        return base_plan, None, {"baseline": baseline, "estimates": {}}
    candidates = (("fixed2", "fixed4", "fixed8", "fixed16", "spatial", "shared_count", "shared_bytes")
                  if policy == "adaptive" else (policy,))
    estimates = {}
    selected = (base_plan, None)
    rank = (0, 0, 0)
    for name in candidates:
        plan = build_plan(prepared, footprint, name, config.capacity.accumulator,
                          max_group=max_group, lookahead=lookahead)
        if plan is None:
            estimates[name] = {"status": "infeasible"}
            if policy != "adaptive":
                selected = None, None
            continue
        compiled = compile_groups(prepared, plan) if plan.groups else None
        cost = estimate(prepared, footprint, config, plan, compiled) if compiled else baseline
        delta = {key: baseline[key] - cost[key] for key in baseline}
        gain = sum(delta.values())
        estimates[name] = dict(status="ok" if compiled else "singleton_fallback", cost=cost,
                               delta=delta, predicted_gain=gain, ordered=plan.ordered,
                               groups=len(plan.groups), max_group_size=max(map(len, plan.groups), default=1))
        candidate_rank = (gain, -(cost["output"] + cost["output_reorder"]),
                          -estimates[name]["max_group_size"])
        if policy != "adaptive" or (compiled and gain > 0 and candidate_rank > rank):
            selected, rank = (plan, compiled), candidate_rank
    reason = ("no_positive_feasible_group" if policy == "adaptive" and not selected[0].groups
              else None)
    return selected[0], selected[1], dict(baseline=baseline, estimates=estimates, fallback_reason=reason)
