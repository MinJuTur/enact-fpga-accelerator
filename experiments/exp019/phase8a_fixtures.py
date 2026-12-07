"""Phase 8-A forced-limit fixtures for the production 4,096-slot / 3,072-entry bounded index.

The fixtures use the production partition (no test capacity override) and 18,085 gene columns, so the bitmap scan
width and the entry limit are the real ones. They force a spill with resident entries, exact-limit rows, a conservative
pre-check that must not spill, sticky overflow before a spill, and stale-state checks on following cells.
"""
from hashlib import sha256
import json
from types import SimpleNamespace

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.validation import independent_csr
from experiments.exp012.workload import Workload

from .bounded_cell_index import BoundedCellKernel, DEFAULT_MAX_ENTRIES
from .integrated_host import audit, encode
from .integrated_output import pack, unpack
from .phase3 import validate

GENES = 18085
CELLS = 6
EDGES = ((0, 0, 1.0), (1, 0, 0.5), (0, 1, 1.0), (2, 1, 0.5), (3, 2, 0.25), (4, 2, 0.75),
         (5, 3, 0.5), (6, 3, 0.5), (1, 4, 1e-9))
CASES = ((18, 4, "B0", "M0"), (23, 5, "B0", "M0"), (23, 8, "B0", "M0"), (18, 4, "C3", "M1"), (23, 8, "B0", "M1"))


def limit_workload():
    dense = np.zeros((7, GENES), dtype=np.int64)
    dense[0, :1536] = np.arange(1536) % 7 + 1
    dense[0, 0] = 65535                      # saturates at unity and sets the sticky overflow before a spill
    dense[1, 1536:3073] = np.arange(1537) % 5 + 1      # 1,537 genes: resident 1,536 + 1,537 exceeds the limit
    dense[2, 1536:3072] = 3                  # 1,536 genes: resident 1,536 + 1,536 equals the limit
    dense[3, :1536] = 2
    dense[4, :3072] = np.arange(3072) % 3 + 1          # overlapping row, pre-check must refine and not spill
    dense[5, 3100:3111] = 9
    x = csr_matrix(dense)
    x.sort_indices()
    bins = np.array([e[0] for e in EDGES])
    cells = np.array([e[1] for e in EDGES])
    weights = np.array([e[2] for e in EDGES])
    work = Workload(x, bins, cells, weights, CELLS)
    return SimpleNamespace(work=work, xy=np.column_stack((np.arange(7), np.zeros(7))))


def run_fixture(fraction, width, fmt, memory):
    prepared = limit_workload()
    data, order, _, _ = encode(prepared, fraction, fmt)
    audit(data, prepared, order, fraction)
    kernel = BoundedCellKernel(data, fraction, width, memory)
    result = kernel.run()
    shape = (CELLS, GENES)
    gold = independent_csr(prepared.work, order, f"F{fraction}", "value")[0]
    direct = validate(result["csr"], gold)
    payload = pack(result["csr"], shape, fraction, width)
    restored = unpack(payload, shape, fraction, width)
    wire = validate(restored, gold)
    ledger = kernel.index_ledger()
    demand = kernel.demands(result)
    digest = sha256(json.dumps(dict(out=sha256(payload).hexdigest(), ledger=ledger, d=demand, spilled=kernel.spilled_cells),
                                sort_keys=True, default=str).encode()).hexdigest()
    return dict(fraction=fraction, width=width, format=fmt, memory=memory, direct_equals_wire=direct == wire,
                spilled_cells=kernel.spilled_cells, external_segments=kernel.external_segments,
                max_entries=DEFAULT_MAX_ENTRIES, ledger=ledger, indptr=result["csr"]["indptr"],
                overflow_keys=int(restored["overflow"].sum()), output_sha256=sha256(payload).hexdigest(),
                partial_write=demand["partial_write"], partial_read=demand["partial_read"], d2h=len(payload),
                digest=digest)
