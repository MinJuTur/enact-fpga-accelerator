"""Replay decoded B3 capacity and price accesses from actual wire sections."""
from dataclasses import asdict, replace
from hashlib import sha256
from struct import Struct

import numpy as np

from experiments.exp012.formats import Capacity, Layout
from experiments.exp012.validation import validate_csr
from experiments.exp012.whole_cell import WholeCell
from experiments.exp013.model import baseline_config, breakdown
from .packed_access import map_lookup

ACCESS = Struct("<IBII")
RESERVE_EXTRA = 96
IO_LIVE_BOUND = 100


def partition(budget, reserve_mode):
    cap = Capacity.partition(budget*1024, "1/4", metadata=True)
    if reserve_mode == "M0":
        return cap
    if reserve_mode != "M1":
        raise ValueError("Unknown reserve mode")
    cache = (cap.total-cap.reserve-RESERVE_EXTRA)//4
    return replace(cap, cache=cache, accumulator=cap.total-cap.reserve-RESERVE_EXTRA-cache,
                   control=cap.control+RESERVE_EXTRA)


class TracedB3(WholeCell):
    """Retain counts per bin, not an edge-sized event-object trace."""
    def __init__(self, work, order, config):
        super().__init__(work, order, config)
        self.misses = np.zeros(work.counts.shape[0], dtype=np.int64)
        self.access_hash = sha256()

    def input_row(self, bin_id, n, active):
        action = (0 if not active else 1 if self.staged == bin_id else 2 if bin_id in self.cache else 3)
        if action == 3:
            self.misses[bin_id] += 1
        super().input_row(bin_id, n, active)
        self.access_hash.update(ACCESS.pack(bin_id, action, n, self.memory.current["cache"]))


def ledger_and_trace(work, order, reference, budget, memory, archived):
    config = baseline_config(partition(budget, memory), "value")
    model = TracedB3(work, order, config)
    if archived is None:
        result = model.run()
        if result["status"] != "ok":
            raise ValueError(f"Infeasible B3 condition: {budget} {memory} {result}")
        check = validate_csr(work, order, config, result.pop("csr"), reference=reference)
        if not check["passed"]:
            raise ValueError("Executed B3 disagrees with independent CSR")
        result["breakdown"] = breakdown(result["events"])
        evidence = "executed_full_value"
    else:
        result, check = archived["result"], archived["validation"]
        if archived["configuration"]["scenario"] != asdict(config):
            raise ValueError("Archived B3 configuration changed")
        sizes = np.diff(work.counts.indptr)
        layout = Layout()
        for edge in order.order:
            b = int(work.bins[edge])
            model.input_row(b, int(sizes[b]), layout.encode(work.weights[edge]).active)
        evidence = "archived_full_value_and_fresh_access_trace"
    parts = result["breakdown"]
    if sum(parts.values()) != result["kernel_dram_total_bytes"] or any(result["live"].values()):
        raise ValueError("Unbalanced ledger or undrained accumulation")
    names = ("input_read", "x_pointer_read", "cache_hit", "adjacent_hit", "cache_evict",
             "cache_fill", "streamed_edge", "zero_edge_skip")
    for key in names:
        observed = asdict(model.ledger.events[key])
        if observed != result["events"].get(key, dict(count=0, payload=0, metadata=0, entries=0)):
            raise ValueError(f"Access trace differs from value ledger: {key}")
    if any(model.memory.peak[key] != result["peak"][key] for key in ("cache", "staging")):
        raise ValueError("Cache or staging peak differs from value ledger")
    return dict(result=result, validation=check, evidence=evidence,
                trace_sha256=model.access_hash.hexdigest(), misses=model.misses)


def aligned_span(start, length, align):
    """Independent request overfetch, with zero-length requests suppressed."""
    return np.where(length > 0, ((start+length+align-1)//align-start//align)*align, 0)


def priced_x(raw, misses, common=None):
    counts = misses[raw.linked]
    if int(counts.sum()) != int(misses.sum()):
        raise ValueError("Trace references a bin missing from the actual packet")
    starts = raw.pointers[:-1].astype(np.int64)
    sizes = np.diff(raw.pointers).astype(np.int64)
    entry = raw.entries.dtype.itemsize
    ptr = raw.pointers.dtype.itemsize
    probe_count = common["map_probes"] if common is not None else 0
    if common is None:
        for row in np.flatnonzero(counts):
            mapped, probes = map_lookup(raw.linked, int(raw.linked[row]))
            if mapped != row:
                raise ValueError("Sorted packet map failed lookup")
            probe_count += probes*int(counts[row])
    result = dict(x_payload=int(counts @ sizes)*entry, x_pointer=int(counts.sum())*2*ptr,
                  miss_lookups=int(counts.sum()), map_probes=probe_count, map_bytes=4*probe_count)
    for align in (16, 64):
        section_base = tuple(sum((size+align-1)//align*align for size in np.diff(raw.section_offsets[:i+1]))
                             for i in (2, 3))
        for suffix, ptr_base, x_base in (("packed", *raw.section_offsets[2:4]),
                                        ("section", *section_base)):
            x_amp = counts @ aligned_span(x_base+starts*entry, sizes*entry, align)
            ptr_amp = counts @ aligned_span(ptr_base+np.arange(len(counts))*ptr, 2*ptr, align)
            result[f"x_amplified_{suffix}{align}"] = int(x_amp+ptr_amp)
    return result
