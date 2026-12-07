"""Phase 7-A: finite gene index for the cell-level interface A.

The Phase 3 A model keeps one cell's accumulated states in a Python dict, so a gene lookup and the final gene
ordering cost nothing. This module replaces that with a structure that fits the existing accumulator region:

* an open-addressing hash table whose entries are already in the Layout capacity model
  (32-bit gene + 30/35-bit state), probed linearly, with an EMPTY gene marker;
* a gene-presence bitmap scanned in gene order at cell completion (see ``bounded_cell_drain``);
* an explicit entry limit (load factor 0.75) beyond which the existing external dense-row spill takes over.

``BoundedCellKernel`` runs the original ``CellKernel`` for input-side ledgers, cache, spill and output accounting and
feeds the same contribution stream to the finite index. Rows are emitted from the index drain, and every drained
row is compared with the original dict, so the index is exercised and checked on every cell.
"""
from dataclasses import replace

import numpy as np

from .bounded_cell_drain import PresenceBitmap, WORD_BYTES
from .integrated_kernel import CellKernel, PELayout, capacity

EMPTY = 0xFFFFFFFF
MULTIPLIER = 0x9E3779B1
INDEX_CONTROL_BYTES = 32
DEFAULT_SLOTS = 4096
DEFAULT_MAX_ENTRIES = 3072

COUNTERS = ("contributions", "lookup_probes", "hits", "inserts", "max_probe", "entry_writes", "bitmap_sets",
            "precheck_lookups", "precheck_probes", "drain_cells", "drain_scan_words", "scan_nonzero_words",
            "drain_entries", "drain_probes", "drain_clears", "flushes", "flush_entries", "flush_probes",
            "flush_scan_words", "flush_clears", "peak_entries", "stale_checks")


def entry_bits(layout):
    return 32 + layout.state_bits


def entries_for(layout, accumulator_bytes):
    """Largest entry count whose bit-packed row fits the accumulator bytes (Layout.accumulator)."""
    low, high = 0, accumulator_bytes * 8 // entry_bits(layout) + 1
    while low < high:
        middle = (low + high + 1) // 2
        if layout.accumulator(middle) <= accumulator_bytes:
            low = middle
        else:
            high = middle - 1
    return low


def bounded_partition(memory, layout, *, slots=DEFAULT_SLOTS, max_entries=DEFAULT_MAX_ENTRIES, genes=18085):
    """Carry the fixed index structures inside the existing 64 KiB accumulator region.

    ``Capacity`` is only a bookkeeping carrier: the live row limit becomes ``Layout.accumulator(max_entries)`` and the
    rest of the original accumulator bytes is parked in ``control`` (table remainder, bitmap, index control) and
    in ``pe`` (unused, never live), so no region the original model checks is enlarged except by those fixed items.
    """
    base = capacity(memory)
    table = (slots * entry_bits(layout) + 7) // 8
    bitmap = ((genes + 63) // 64) * WORD_BYTES
    live_limit = layout.accumulator(max_entries)
    fixed = table + bitmap + INDEX_CONTROL_BYTES
    if fixed > base.accumulator or live_limit > table:
        raise ValueError("Index structures do not fit the accumulator region")
    needed = (table - live_limit) + bitmap + INDEX_CONTROL_BYTES
    unused = base.accumulator - fixed
    cap = replace(base, accumulator=live_limit, control=base.control + needed, pe=base.pe + unused)
    detail = dict(memory=memory, slots=slots, max_entries=max_entries, entry_bits=entry_bits(layout),
                  table_bytes=table, bitmap_bytes=bitmap, index_control_bytes=INDEX_CONTROL_BYTES,
                  live_row_limit_bytes=live_limit, fixed_index_bytes=fixed, unused_accumulator_bytes=unused,
                  original_accumulator_bytes=base.accumulator, cache=base.cache, staging=base.staging,
                  fifo=base.fifo, io=base.io, base_control=base.control, pe=base.pe,
                  total=base.total, reserved_used=base.cache + base.reserve + base.accumulator - unused)
    return cap, detail


class BoundedCellIndex:
    def __init__(self, layout, *, slots=DEFAULT_SLOTS, max_entries=DEFAULT_MAX_ENTRIES, genes=18085):
        if slots & (slots - 1) or not 0 < max_entries < slots:
            raise ValueError("Slots must be a power of two above the entry limit")
        self.layout = layout
        self.slots, self.max_entries = slots, max_entries
        self.mask = slots - 1
        self.shift = 32 - (slots.bit_length() - 1)
        self.keys = [EMPTY] * slots
        self.values = [0] * slots
        self.flags = [False] * slots
        self.bitmap = PresenceBitmap(genes)
        self.maximum = layout.precision.maximum
        self.fraction = layout.fraction
        self.entry_bytes = (entry_bits(layout) + 7) // 8
        self.n = 0
        self.stats = dict.fromkeys(COUNTERS, 0)

    def home(self, gene):
        return ((gene * MULTIPLIER) & 0xFFFFFFFF) >> self.shift

    def find(self, gene):
        """Slot of ``gene`` or the EMPTY slot where it would be inserted, and the probes used."""
        keys, mask = self.keys, self.mask
        slot = ((gene * MULTIPLIER) & 0xFFFFFFFF) >> self.shift
        probes = 1
        while keys[slot] != gene and keys[slot] != EMPTY:
            slot = (slot + 1) & mask
            probes += 1
        return slot, probes

    def count_missing(self, genes):
        s = self.stats
        missing = 0
        for gene in genes.tolist():
            slot, probes = self.find(gene)
            s["precheck_lookups"] += 1
            s["precheck_probes"] += probes
            missing += self.keys[slot] == EMPTY
        return missing

    def apply(self, row, weight):
        """Accumulate one X row (unique genes) with one edge weight. Product zero contributions are skipped."""
        s = self.stats
        xs = row["count"].astype(np.int64)
        bypass = bool(weight.exact or weight.rounded)
        products = (xs << self.fraction) if bypass else xs * int(weight.q)
        keys, values, flags = self.keys, self.values, self.flags
        mask, shift, maximum = self.mask, self.shift, self.maximum
        probes_total = hits = inserts = longest = 0
        for gene, product in zip(row["gene"].tolist(), products.tolist()):
            if product == 0:
                continue
            slot = ((gene * MULTIPLIER) & 0xFFFFFFFF) >> shift
            probes = 1
            key = keys[slot]
            while key != gene and key != EMPTY:
                slot = (slot + 1) & mask
                probes += 1
                key = keys[slot]
            probes_total += probes
            if probes > longest:
                longest = probes
            if key == EMPTY:
                if self.n >= self.max_entries:
                    raise AssertionError("Index entry limit exceeded after the spill pre-check")
                keys[slot] = gene
                value, flag = 0, False
                self.n += 1
                self.bitmap.set(gene)
                inserts += 1
            else:
                value, flag = values[slot], flags[slot]
                hits += 1
            total = value + product
            if total > maximum:
                values[slot], flags[slot] = maximum, True
            else:
                values[slot], flags[slot] = total, flag
        s["contributions"] += hits + inserts
        s["lookup_probes"] += probes_total
        s["hits"] += hits
        s["inserts"] += inserts
        s["bitmap_sets"] += inserts
        s["entry_writes"] += hits + inserts
        if longest > s["max_probe"]:
            s["max_probe"] = longest
        if self.n > s["peak_entries"]:
            s["peak_entries"] = self.n

    def _extract(self, prefix):
        s = self.stats
        genes, words, nonzero = self.bitmap.scan()
        if len(genes) != self.n:
            raise AssertionError("Presence bitmap and entry count disagree")
        out, slots, probes_total = [], [], 0
        for gene in genes:
            slot, probes = self.find(gene)
            if self.keys[slot] != gene:
                raise AssertionError("Present gene missing from table")
            out.append((gene, (self.values[slot], self.flags[slot])))
            slots.append(slot)
            probes_total += probes
        for slot in slots:  # clear only after every lookup, so probe chains stay intact while draining
            self.keys[slot], self.values[slot], self.flags[slot] = EMPTY, 0, False
        self.bitmap.clear()
        self.n = 0
        s[prefix + "scan_words"] += words
        s[prefix + "probes"] += probes_total
        s[prefix + "clears"] += len(slots)
        s[prefix + "entries"] += len(slots)
        if prefix == "drain_":
            s["scan_nonzero_words"] += nonzero
            s["drain_cells"] += 1
        else:
            s["flushes"] += 1
        return out

    def drain(self):
        """Canonical gene-ordered rows of the current cell; leaves an empty table and an empty bitmap."""
        if self.n == 0:
            return []
        return self._extract("drain_")

    def flush(self):
        """Move all entries out for an external spill; same scan and clear costs as a drain."""
        if self.n == 0:
            return {}
        rows = self._extract("flush_")
        return dict(rows)

    def assert_empty(self):
        if self.n or any(k != EMPTY for k in self.keys) or any(self.bitmap.bits):
            raise AssertionError("Stale index state")
        self.stats["stale_checks"] += 1


class SortedProjection:
    """Counters for a sorted-array accumulator (alternative S), driven by the executed contribution stream.

    Nothing is accumulated here; it only reproduces how a sorted array would be searched and shifted.
    """

    def __init__(self):
        self.entries = []
        self.stats = dict(lookups=0, search_steps=0, inserts=0, shift_moves=0, drain_reads=0, peak_entries=0)

    def add(self, genes):
        entries, s = self.entries, self.stats
        for gene in genes:
            low, high, steps = 0, len(entries), 0
            while low < high:
                middle = (low + high) // 2
                steps += 1
                if entries[middle] < gene:
                    low = middle + 1
                else:
                    high = middle
            s["lookups"] += 1
            s["search_steps"] += steps + 1
            if low < len(entries) and entries[low] == gene:
                continue
            s["inserts"] += 1
            s["shift_moves"] += len(entries) - low
            entries.insert(low, gene)
        if len(entries) > s["peak_entries"]:
            s["peak_entries"] = len(entries)

    def reset(self):
        self.stats["drain_reads"] += len(self.entries)
        self.entries.clear()


class BoundedCellKernel(CellKernel):
    """CellKernel whose emitted rows come from the finite index (Phase 7-A)."""

    def __init__(self, data, fraction, width, memory, *, slots=DEFAULT_SLOTS, max_entries=DEFAULT_MAX_ENTRIES,
                 cap=None, events=False, project_sorted=False):
        layout = PELayout(f"F{fraction}", width=width)
        self.partition_detail = None
        if cap is None:
            cap, self.partition_detail = bounded_partition(memory, layout, slots=slots, max_entries=max_entries)
        super().__init__(data, fraction, width, memory, cap=cap, events=events)
        limit = entries_for(self.layout, self.config.capacity.accumulator)
        self.cell_index = BoundedCellIndex(self.layout, slots=slots, max_entries=limit,
                                           genes=self.work.counts.shape[1])
        self.spilled_cells = []
        self.projection = SortedProjection() if project_sorted else None

    def _project(self, row, weight):
        bypass = bool(weight.exact or weight.rounded)
        counts = row["count"].astype(np.int64)
        products = (counts << self.cell_index.fraction) if bypass else counts * int(weight.q)
        self.projection.add([g for g, p in zip(row["gene"].tolist(), products.tolist()) if p])

    def update(self, cell, first, end, weight):
        index, row = self.cell_index, self.selected
        if self.external is None:
            if index.n + len(row) > index.max_entries:
                growth = index.count_missing(row["gene"])
                if index.n + growth > index.max_entries:
                    mirror = self.resident.get(cell) or {}
                    if index.flush() != mirror:
                        raise AssertionError("Index and reference row differ at spill")
                    index.assert_empty()
                    if self.projection is not None:
                        self.projection.reset()
                    super().update(cell, first, end, weight)
                    if self.external is None:
                        raise AssertionError("Reference kernel did not spill with the index")
                    self.spilled_cells.append(cell)
                    return
            super().update(cell, first, end, weight)
            index.apply(row, weight)
            if self.projection is not None:
                self._project(row, weight)
            return
        super().update(cell, first, end, weight)

    def finalize(self, cell):
        if self.external is None:
            drained = self.cell_index.drain()
            reference = self.resident.get(cell)
            expected = sorted(reference.items()) if reference else []
            if drained != expected:
                raise AssertionError(f"Index drain differs from reference row in cell {cell}")
            if drained:
                self.resident[cell] = dict(drained)
            self.cell_index.assert_empty()
            if self.projection is not None:
                self.projection.reset()
        super().finalize(cell)

    def drain(self):
        super().drain()
        self.cell_index.assert_empty()

    def index_ledger(self):
        stats = dict(self.cell_index.stats)
        stats.update(entry_bytes=self.cell_index.entry_bytes, slots=self.cell_index.slots,
                     max_entries=self.cell_index.max_entries, spilled_cells=len(self.spilled_cells))
        if self.projection is not None:
            stats["sorted_projection"] = dict(self.projection.stats)
        return stats