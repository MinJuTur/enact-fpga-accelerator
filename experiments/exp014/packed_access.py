"""Packet-backed logical access replay with the original B3 row-cache policy."""
from hashlib import sha256
from struct import Struct
from types import SimpleNamespace

import numpy as np

from experiments.exp012.formats import Capacity
from experiments.exp012.whole_cell import WholeCell
from experiments.exp012.workload import schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire

ACCESS = Struct("<IBII")


def map_lookup(linked, bin_id):
    """Sorted u32 linked-to-original map, charged by each candidate probe."""
    lo, hi, probes = 0, len(linked), 0
    while lo < hi:
        mid = (lo+hi)//2
        value = int(linked[mid])
        probes += 1
        if value == bin_id:
            return mid, probes
        if value < bin_id:
            lo = mid+1
        else:
            hi = mid
    raise ValueError("Missing linked row")


def replay(data, decoded, budget):
    raw = codec.storage(data)
    capacity = Capacity.partition(budget*1024, "1/4", metadata=True)
    config = baseline_config(capacity, "value")
    work = SimpleNamespace(source="assignment_c", cells=decoded.edges["cell"], cell_count=decoded.cells,
                           bins=decoded.edges["bin"])
    cache = WholeCell(work, schedule(work), config)
    # The reference control plane exposes row sizes. Misses independently fetch
    # the two stored pointers and verify the decoded payload at its real offset.
    sizes = np.diff(decoded.pointers)
    positions = np.searchsorted(decoded.linked, decoded.edges["bin"])
    body = raw.schedule_bytes
    chunks = (body[i:i+64] for i in range(0, len(body), 64))
    trace = sha256()
    map_probes = payload_bytes = pointer_bytes = misses = oversized = 0
    sizes_stride = raw.entries.dtype.itemsize
    pointer_stride = raw.pointers.dtype.itemsize
    for i, ((bin_id, cell, word), pos) in enumerate(zip(
        codec.edge_stream(chunks, raw.format.schedule, raw.edge_count, raw.run_count), positions, strict=True
    )):
        actual = tuple(map(int, decoded.edges[i]))
        if actual != (bin_id, cell, word):
            raise ValueError("Replay edge differs from validated packet")
        n = int(sizes[pos])
        active = bool((word & 0xffffff) or ((word >> 24) & 3))
        action = (0 if not active else 1 if cache.staged == bin_id else 2 if bin_id in cache.cache else 3)
        if action == 3:
            mapped, probes = map_lookup(raw.linked, bin_id)
            a, b = map(int, raw.pointers[mapped:mapped+2])
            start = codec.checked_address(raw.section_offsets[3], a, sizes_stride)
            end = codec.checked_address(raw.section_offsets[3], b, sizes_stride)
            if mapped != pos or b-a != n or end > raw.section_offsets[4]:
                raise ValueError("Bad row address in packet replay")
            row = np.frombuffer(data, dtype=raw.entries.dtype, count=n, offset=start)
            if not np.array_equal(row.astype(wire.ENTRY, copy=False), decoded.entries[a:b]):
                raise ValueError("Miss payload did not restore expected X")
            map_probes += probes
            payload_bytes += end-start
            pointer_bytes += 2*pointer_stride
            misses += 1
        cache.input_row(bin_id, n, active)
        oversized += int(active and n*6 > capacity.staging)
        trace.update(ACCESS.pack(bin_id, action, n, cache.memory.current["cache"]))
    ledger = cache.ledger
    if misses*16 != ledger.size("x_pointer_read") or payload_bytes*6 != ledger.size("input_read")*sizes_stride:
        raise ValueError("Storage replay differs from original B3 cache model")
    return dict(budget_kib=budget, capacity=dict(total=capacity.total, cache=capacity.cache,
                accumulator=capacity.accumulator, reserve=capacity.reserve),
                trace_sha256=trace.hexdigest(), misses=misses, cache_hits=ledger.events["cache_hit"].count,
                adjacent_hits=ledger.events["adjacent_hit"].count,
                evictions=ledger.events["cache_evict"].count, oversized_active_edges=oversized,
                cache_peak=cache.memory.peak["cache"], staging_peak=cache.memory.peak["staging"],
                raw_x_payload=payload_bytes, raw_x_pointer=pointer_bytes, map_probes=map_probes,
                map_read_bytes=4*map_probes, schedule_and_header_bytes=len(body)+codec.HEADER.size)
