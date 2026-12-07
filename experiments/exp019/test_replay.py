"""Differential checks for the native execution layer."""
import numpy as np

from .pe import Precision, quantize
from .pe_control import ORDERS, SEED, mark_last, permutation as original_order, run
from .reference import reference
from .stream import from_rows, mark_and_verify, permutation
from .test_pe_control import FIXTURE


def differential(engine, rows, genes, fractions=(16, 18, 23), capacities=(0, 1, 8)):
    data = from_rows(rows, genes)
    tested = 0
    for name in ORDERS:
        order = permutation(data, name, SEED)
        if order.tolist() != original_order(rows, name):
            raise ValueError("Order mismatch against Phase 1-B")
        ordered = [rows[pos] for pos in order]
        last = mark_and_verify(data.keys, order, len(data.key_codes))
        for fraction in fractions:
            for integer in (6, 11):
                precision = Precision(fraction, integer)
                encoded = [quantize(row[-1], precision) for row in rows]
                q = np.array([(1 << fraction) if w.bypass else w.q for w in encoded], np.uint32)
                words = mark_last(ordered, precision)
                if last.tolist() != [word.last for word in words]:
                    raise ValueError("Last mismatch against Phase 1-B")
                exact = reference(rows, fraction, integer)
                for capacity in capacities:
                    old = run(words, precision, capacity or None)
                    if old.output != exact:
                        raise ValueError("Phase 1-B output differs from Python integer oracle")
                    output, emitted, stats = engine.run(data.keys, data.count, q, order, last,
                                                        len(data.key_codes), fraction, integer, capacity)
                    flag = 1 << (fraction + integer)
                    observed = {divmod(int(data.key_codes[key]), genes):
                                (int(output[key]) & (flag - 1), bool(int(output[key]) & flag))
                                for key in emitted}
                    if list(observed.items()) != list(old.output.items()):
                        raise ValueError("Native output state or emit order differs from Phase 1-B")
                    expected = (old.spills, old.reloads, old.peak_slots, old.allocated_slots, old.reuses)
                    if tuple(stats[k] for k in ("spills", "reloads", "peak_resident",
                                                "physical_slots", "reuses")) != expected:
                        raise ValueError("Native FIFO/slot statistics differ from Phase 1-B")
                    tested += 1
    return tested


def synthetic(engine):
    # Re-access of A must not refresh its FIFO position before C arrives.
    fifo = [(0, pos, key, 1, 1.) for pos, key in enumerate((0, 1, 0, 2, 1, 0, 2))]
    return differential(engine, FIXTURE, 3) + differential(engine, fifo, 3, (18,), (2,))
