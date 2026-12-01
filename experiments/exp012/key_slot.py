"""Format-aware key-slot simulation with host-planned CSR scatter."""
from collections import OrderedDict
from dataclasses import asdict, dataclass
from time import perf_counter_ns

import numpy as np

from .formats import CAPACITY, FORMATS, Capacity, Layout, align8, rounded_bytes
from .ledger import Ledger
from .validation import array_hash
from .whole_cell import Occupancy


SCHEDULE_WORD_BYTES = 8   # u63 CSR position, low bit marks the last contribution
INDEX_BYTES = 16          # u64 spill address, u8 live status, 7 B padding
KEY_BYTES = 8             # u63 canonical CSR ordinal (injective logical cell/gene ID)
HEADER_BYTES = 64


@dataclass(frozen=True)
class SlotScenario:
    capacity: Capacity
    layout: Layout = Layout()
    policy: str = "fifo"
    finish: bool = False
    arithmetic: str = "support"
    linked: bool = True
    fixed_slots: int | None = None

    def __post_init__(self):
        if self.capacity.staging is None or self.policy not in {"fifo", "lru"} or self.arithmetic not in {"support", "value"}:
            raise ValueError("Invalid Model C staging, replacement or arithmetic policy")
        if self.fixed_slots is not None and not 1 <= self.fixed_slots < 2**32:
            raise ValueError("Fixed slot count must be positive and fit u32 links")

    @property
    def slots(self):
        stride = align8(KEY_BYTES + rounded_bytes(self.layout.state_bits) + 1 + 8)
        maximum = min(self.capacity.accumulator // stride, 2**32 - 1)
        actual = maximum if self.fixed_slots is None else self.fixed_slots
        addr = max(1, (max(1, actual) - 1).bit_length())
        weight = self.layout.spec.get("weight_bits", self.layout.fraction)
        return dict(mode="budget" if self.fixed_slots is None else "fixed",
                    stride_bytes=stride, budget_max=maximum, actual=actual,
                    address_bits=addr, pe_word_bits=16 + weight + 4 + addr,
                    reserved_slot_bytes=actual*stride)


@dataclass(frozen=True)
class KeyPlan:
    weights: tuple
    edge_ptr: np.ndarray
    words: np.ndarray
    keys: tuple
    indptr: np.ndarray
    statistics: dict
    elapsed_ns: int

    def evidence(self):
        return dict(active_contributions=len(self.words), output_keys=len(self.keys),
                    host_contribution_words_bytes=self.words.nbytes,
                    host_edge_ptr_bytes=self.edge_ptr.nbytes,
                    output_symbolic_bytes=self.indptr.nbytes + 4*len(self.keys),
                    edge_ptr_sha256=array_hash(self.edge_ptr, "<u8"),
                    position_last_words_sha256=array_hash(self.words, "<u8"),
                    row_pointer_sha256=array_hash(self.indptr, "<u8"),
                    host_symbolic_plan_elapsed_ns=self.elapsed_ns,
                    time_scope="local software symbolic planning only")


def build_key_plan(work, order, config):
    """Host prepass: plan every valid contribution, then assign canonical CSR positions."""
    if work.source != "assignment_c":
        raise ValueError("Model C requires Assignment C input")
    if (work.cell_count >= 2**32 or max(work.counts.shape) >= 2**32 or
            not np.array_equal(np.sort(order.order), np.arange(len(work.bins)))):
        raise ValueError("Model C requires a valid permutation and u32 bin/cell/gene ordinals")
    start = perf_counter_ns()
    last = {}
    contributions, edge_ptr, weights = [], [0], []
    stats = dict(zero_weight=0, quantized_zero=0, exact_unity=0,
                 rounded_unity=0, active_contributions=0)
    for edge in order.order:
        w = float(work.weights[edge])
        weight = config.layout.encode(w) if config.arithmetic == "value" else None
        active = w > 0 if weight is None else weight.active
        weights.append(weight if active else False)
        stats["zero_weight"] += w == 0
        stats["exact_unity"] += w == 1
        stats["quantized_zero"] += weight is not None and not active and w != 0
        stats["rounded_unity"] += weight is not None and weight.rounded
        if active:
            b, c = int(work.bins[edge]), int(work.cells[edge])
            first, end = work.counts.indptr[b:b+2]
            for gene in work.counts.indices[first:end]:
                key = c, int(gene)
                last[key] = len(contributions)
                contributions.append(key)
        edge_ptr.append(len(contributions))
    keys = tuple(sorted(last))
    if len(keys) >= 2**63:
        raise ValueError("CSR position exceeds u63")
    positions = {key: i for i, key in enumerate(keys)}
    words = np.fromiter((2*positions[key] + (i == last[key]) for i, key in enumerate(contributions)),
                        dtype="<u8", count=len(contributions))
    counts = np.bincount(np.fromiter((c for c, _ in keys), dtype=np.int64), minlength=work.cell_count)
    indptr = np.concatenate(([0], np.cumsum(counts, dtype=np.int64)))
    stats["active_contributions"] = len(words)
    return KeyPlan(tuple(weights), np.asarray(edge_ptr, dtype="<u8"), words, keys, indptr, stats,
                   perf_counter_ns() - start)


class KeySlots:
    def __init__(self, work, order, config, plan, *, trace=False):
        self.work, self.order, self.config, self.plan = work, order, config, plan
        self.layout = config.layout
        self.slots = config.slots
        self.ledger = Ledger(trace)
        self.memory = Occupancy(config.capacity, trace)
        self.cache = OrderedDict()
        self.staged = None
        # Software proxies for bounded associative slots/links and DRAM directory.
        self.resident = OrderedDict()
        self.free = list(reversed(range(self.slots["actual"])))
        self.spilled = {}
        self.output = [None]*len(plan.keys)
        self.victims = [] if trace else None
        self.external = dict(input=0, index=0, partial=0, output=0)
        self.external_total = 0
        self.external_peak = self.external | {"total": 0}
        self.rows_peak = dict(resident=0, spilled=0)
        self.spill_keys, self.reload_keys = set(), set()
        self.written_keys = 0
        self.released_keys = 0
        self.append = 0

    def live_bytes(self, area, delta):
        self.external[area] += delta
        if self.external[area] < 0:
            raise AssertionError("Negative DRAM live bytes")
        self.external_total += delta
        if self.external[area] > self.external_peak[area]:
            self.external_peak[area] = self.external[area]
        if self.external_total > self.external_peak["total"]:
            self.external_peak["total"] = self.external_total

    def transfer(self, event, payload=0, metadata=0, entries=0, *, output=False, copies=1):
        if payload + metadata:
            area = "fifo" if output else "io"
            self.memory.change("transfer_" + event, **{area: min(16, payload + metadata)})
            self.memory.change("transfer_release", **{area: 0})
        self.ledger.add(event, payload, metadata, entries, copies=copies)

    def initialize(self):
        w, l = self.work, self.ledger
        rows = np.unique(w.bins) if self.config.linked else np.arange(w.counts.shape[0])
        x_entries = int(np.diff(w.counts.indptr)[rows].sum())
        x_payload = x_entries*self.layout.x_bytes
        x_meta = 8*(len(rows) + 1) + (4*len(rows) if self.config.linked else 0)
        schedule_bytes = HEADER_BYTES + len(w.bins)*self.layout.edge_bytes + len(self.plan.words)*SCHEDULE_WORD_BYTES
        pointer_bytes = 8*len(self.plan.indptr)
        z = len(self.plan.keys)
        symbolic_output = pointer_bytes + 4*z
        index = align8(x_payload + x_meta + schedule_bytes)
        partial = index + INDEX_BYTES*z
        # Every eviction is preceded by an admission. At most one admission per contribution.
        output = partial + len(self.plan.words)*align8(KEY_BYTES + self.layout.value_bytes)
        pointer = output + HEADER_BYTES
        indices = pointer + pointer_bytes
        values = align8(indices + 4*z)
        end = values + self.layout.value_bytes*z
        if end > 2**64:
            raise ValueError("Model C DRAM reservation exceeds u64")
        self.regions = dict(index=index, partial=partial, output=output, pointers=pointer,
                            indices=indices, values=values, end=end)
        self.live_bytes("input", x_payload + x_meta + schedule_bytes)
        self.live_bytes("output", symbolic_output)
        l.add("h2d_x", x_payload, x_meta, x_entries)
        l.add("h2d_schedule", metadata=schedule_bytes + symbolic_output)
        l.add("dma_preload", x_payload, x_meta + schedule_bytes + symbolic_output)
        self.transfer("kernel_header", metadata=HEADER_BYTES)
        self.transfer("index_init", metadata=INDEX_BYTES*z, copies=z)
        self.live_bytes("index", INDEX_BYTES*z)

    def input_row(self, bin_id, length, active):
        m, l, c = self.memory, self.ledger, self.config.capacity
        if self.staged != bin_id:
            self.staged = None
            m.change("staging_invalidate", staging=0)
        if not active:
            l.add("zero_edge_skip")
            return
        if self.staged == bin_id:
            l.add("adjacent_hit")
            return
        entry_bytes = CAPACITY["input_cache_on_chip_entry_bytes"]*length
        if bin_id in self.cache:
            self.cache.move_to_end(bin_id)
            l.add("cache_hit")
        else:
            self.transfer("x_pointer_read", metadata=16)
            size = CAPACITY["input_cache_row_descriptor_bytes"] + entry_bytes
            if length and size <= c.cache:
                while m.current["cache"] + size > c.cache:
                    _, old = self.cache.popitem(last=False)
                    m.change("cache_evict", cache=m.current["cache"] - old)
                    l.add("cache_evict")
                m.change("cache_fill_reserved", cache=m.current["cache"] + size)
                self.cache[bin_id] = size
                l.add("cache_fill")
            self.transfer("input_read", length*self.layout.x_bytes, entries=length)
        if entry_bytes <= c.staging:
            self.staged = bin_id
            m.change("staging_fill", staging=entry_bytes)
        else:
            l.add("streamed_edge")

    def spill(self):
        key_id, (slot, state) = next(iter(self.resident.items()))
        if self.victims is not None:
            self.victims.append(dict(edge=self.ledger.edge, key_id=key_id, slot=slot))
        size = self.layout.value_bytes
        address = self.regions["partial"] + self.append
        self.append += align8(KEY_BYTES + size)
        if self.regions["partial"] + self.append > self.regions["output"] or key_id in self.spilled:
            raise AssertionError("Spill record exceeds region or duplicates a live key")
        self.transfer("partial_write", size, KEY_BYTES, 1, output=True)
        self.live_bytes("partial", KEY_BYTES + size)
        self.spilled[key_id] = address, self.layout.pack(state)
        self.spill_keys.add(key_id)
        self.rows_peak["spilled"] = max(self.rows_peak["spilled"], len(self.spilled))
        self.transfer("index_update", metadata=INDEX_BYTES)
        self.free_slot(key_id)

    def free_slot(self, key_id):
        slot, _ = self.resident.pop(key_id)
        self.free.append(slot)
        self.memory.change("slot_release", resident=len(self.resident)*self.slots["stride_bytes"])

    def read_partial(self, key_id):
        address, raw = self.spilled[key_id]
        if not self.regions["partial"] <= address < self.regions["output"]:
            raise AssertionError("Invalid partial record address")
        self.transfer("partial_read", self.layout.value_bytes, KEY_BYTES, 1)
        self.reload_keys.add(key_id)
        return self.layout.unpack(raw)

    def clear_partial(self, key_id):
        self.transfer("index_update", metadata=INDEX_BYTES)
        del self.spilled[key_id]
        self.live_bytes("partial", -(KEY_BYTES + self.layout.value_bytes))

    def update(self, key_id, contribution):
        if self.output[key_id] is not None:
            raise AssertionError("Finalized key reappeared")
        m = self.memory
        self.ledger.add("slot_lookup")
        if key_id in self.resident:
            slot, state = self.resident[key_id]
            if self.config.policy == "lru":
                self.resident.move_to_end(key_id)
        else:
            self.transfer("index_read", metadata=INDEX_BYTES)
            if not self.free:
                self.spill()
            slot = self.free.pop()
            m.change("slot_reserve", reserved=self.slots["stride_bytes"])
            state = (0, False)
            if key_id in self.spilled:
                state = self.read_partial(key_id)
                self.clear_partial(key_id)
            m.change("slot_commit", resident=(len(self.resident) + 1)*self.slots["stride_bytes"], reserved=0)
        m.change("pe_update", pe=16)
        # Support-only state is presence, encoded as a constant in partial payload.
        self.resident[key_id] = slot, (1, False) if contribution is None else self.layout.accumulate(state, contribution)
        m.change("pe_release", pe=0)
        self.rows_peak["resident"] = max(self.rows_peak["resident"], len(self.resident))

    def finalize(self, key_id, *, early=False):
        record = self.resident.get(key_id)
        needs_read = record is None
        if needs_read:
            self.transfer("index_read", metadata=INDEX_BYTES)
            state = self.read_partial(key_id)
            self.memory.change("forward_fragment", io=min(16, KEY_BYTES + self.layout.value_bytes))
        else:
            _, state = record
        if (self.output[key_id] is not None or self.regions["indices"] + 4*(key_id+1) > self.regions["values"] or
                self.regions["values"] + self.layout.value_bytes*(key_id+1) > self.regions["end"]):
            raise AssertionError("Duplicate or out-of-bounds CSR scatter")
        self.transfer("final_key", self.layout.value_bytes, entries=1, output=True)
        self.live_bytes("output", self.layout.value_bytes)
        self.output[key_id] = state
        self.written_keys += 1
        if early:
            self.released_keys += 1
            self.ledger.add("key_release")
        if needs_read:
            self.memory.change("forward_release", io=0)
            self.clear_partial(key_id)
        else:
            self.free_slot(key_id)

    def run(self):
        self.initialize()
        w, plan, l, m = self.work, self.plan, self.ledger, self.memory
        for i, edge in enumerate(self.order.order):
            l.edge = m.edge = i + 1
            b, c = int(w.bins[edge]), int(w.cells[edge])
            first, end = map(int, w.counts.indptr[b:b+2])
            weight = plan.weights[i]
            self.transfer("schedule_read", metadata=self.layout.edge_bytes)
            self.input_row(b, end - first, weight is not False)
            begin, stop = map(int, plan.edge_ptr[i:i+2])
            for j in range(begin, stop):
                key_id, last = divmod(int(plan.words[j]), 2)
                x = first + j - begin
                if plan.keys[key_id] != (c, int(w.counts.indices[x])):
                    raise AssertionError("Contribution metadata does not match input")
                self.transfer("contribution_schedule_read", metadata=SCHEDULE_WORD_BYTES)
                value = None if weight is None else self.layout.product(int(w.counts.data[x]), weight)
                self.update(key_id, value)
                if last and self.config.finish:
                    self.finalize(key_id, early=True)
        l.edge = m.edge = "drain"
        if not self.config.finish:
            for key_id in range(len(plan.keys)):
                self.finalize(key_id)
        if (self.resident or self.spilled or self.written_keys != len(self.output) or
                len(self.free) != self.slots["actual"]):
            raise AssertionError("Incomplete CSR or live states after drain")
        self.transfer("final_header", metadata=HEADER_BYTES, output=True)
        self.live_bytes("output", HEADER_BYTES)
        z = len(plan.keys)
        for event in ("d2h", "dma_readback"):
            l.add(event, self.layout.value_bytes*z, HEADER_BYTES + 8*len(plan.indptr) + 4*z, z)
        m.change("drained", cache=0, staging=0)
        self.cache.clear()
        self.staged = None
        numeric = self.config.arithmetic == "value"
        flags = [entry[1] for entry in self.output] if numeric else []
        result = l.report(explicit=True, stage="C")
        output_bytes = self.external["output"]
        compact = self.regions["partial"] + self.append + output_bytes + align8(4*z) - 4*z
        if compact > self.regions["end"]:
            raise AssertionError("Compact Model C footprint exceeds reserved address span")
        result.update(status="ok", capacity=asdict(self.config.capacity), slots=self.slots,
                      peak=m.peak, capacity_checks=m.checks, occupancy_trace=m.trace,
                      victim_trace=self.victims, live=dict(resident=0, spilled=0, temporary=0),
                      address_regions=self.regions,
                      dram_capacity=dict(reserved_address_span_bytes=self.regions["end"],
                                         append_high_water_bytes=self.append,
                                         compact_region_footprint_bytes=compact,
                                         live_peak_bytes=self.external_peak, live_bytes_at_end=self.external,
                                         final_csr_bytes=output_bytes, peak_slots_and_spills=self.rows_peak),
                      key_plan=plan.evidence(), final_output_keys=z, last_release_count=self.released_keys,
                      spill_reload=dict(spilled_unique_keys=len(self.spill_keys),
                                        read_back_unique_keys=len(self.reload_keys),
                                        spill_events=result["events"].get("partial_write", {}).get("count", 0),
                                        read_back_events=result["events"].get("partial_read", {}).get("count", 0)),
                      output_and_schedule_bytes=dict(host_preloaded_csr_metadata=8*len(plan.indptr) + 4*z,
                                                     host_contribution_words=SCHEDULE_WORD_BYTES*len(plan.words),
                                                     kernel_contribution_words=l.size("contribution_schedule_read"),
                                                     kernel_output_write=l.size("final_key", "final_header")),
                      arithmetic_statistics=plan.statistics | {"overflowed_keys": sum(flags)},
                      csr=dict(indptr=plan.indptr.tolist(), indices=[g for _, g in plan.keys],
                               values=[entry[0] for entry in self.output] if numeric else [], overflow=flags))
        return result


def simulate_key_slots(work, order, config, *, trace=False):
    slots = config.slots
    if not slots["actual"] or slots["actual"] > slots["budget_max"]:
        return dict(status="infeasible", reason="slot reservation exceeds usable accumulator budget",
                    capacity=asdict(config.capacity), slots=slots)
    return KeySlots(work, order, config, build_key_plan(work, order, config), trace=trace).run()
