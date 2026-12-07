"""Phase 3 Host adapter for the existing fixed-edge input formats."""
from time import perf_counter_ns

from experiments.exp012.workload import schedule
from experiments.exp014 import compressed, wire
from experiments.exp015.optimized_host import prepare_edges_vectorized


def encode(prepared, fraction, format_name):
    start = perf_counter_ns()
    work = prepared.work
    order = schedule(work, xy=prepared.xy, mode="cell_cached")
    packet = wire.Packet(fraction, work.counts.shape[0], work.cell_count,
                         work.counts.shape[1], *wire.prepare_x(work),
                         prepare_edges_vectorized(work, order, fraction))
    data, selected, sizes = compressed.encode(packet, compressed.FORMATS[format_name])
    if selected != compressed.FORMATS[format_name] or sum(sizes.values()) != len(data):
        raise ValueError("Ineligible format or unbalanced packet")
    return data, order, sizes, perf_counter_ns() - start


def audit(data, prepared, order, fraction):
    decoded = compressed.decode(data)
    if decoded.fraction != fraction:
        raise ValueError("Input precision mismatch")
    return wire.audit(prepared.work, order, decoded)
