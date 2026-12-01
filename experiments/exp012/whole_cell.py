"""Whole-cell Model B state machine. Container objects stand in for logical storage."""
from collections import OrderedDict
from dataclasses import asdict, dataclass

import numpy as np

from .formats import CAPACITY, FORMATS, Capacity, Layout, align8
from .ledger import Ledger


@dataclass(frozen=True)
class Scenario:
    stage: str
    capacity: Capacity
    layout: Layout = Layout()
    finish: bool = False
    linked: bool = True
    arithmetic: str = "support"
    legacy_widths: bool = False
    x_width: int | None = None
    partial_width: int | None = None
    output_width: int | None = None
    ablation: str | None = None
    finalization: str = "temp_rows_then_csr"

    def __post_init__(self):
        if self.stage not in {"B0", "B1", "B2", "B3"} or self.arithmetic not in {"support", "value"}:
            raise ValueError("Invalid model stage or arithmetic")
        if self.stage != "B3" and self.finish:
            raise ValueError("Early finish requires explicit finalization")
        if self.stage == "B0" and self.arithmetic != "support":
            raise ValueError("B0 requires Legacy support")
        if self.ablation is not None and (self.stage != "B2" or self.ablation not in {"B2a", "B2b", "B2c"}):
            raise ValueError("Invalid B2 ablation")
        if self.physical != (self.capacity.staging is not None):
            raise ValueError("B2/B3 require physical staging and reserve")
        if self.finalization not in {"temp_rows_then_csr", "ordered_direct_csr"} or (
                self.finalization == "ordered_direct_csr" and self.stage != "B3"):
            raise ValueError("Unsupported finalization policy")
        if self.stage in {"B0", "B2", "B3"} and (
                self.legacy_widths or any(v is not None for v in (self.x_width, self.partial_width, self.output_width))):
            raise ValueError("Independent baseline widths are available only in B1")
        if any(v is not None and v <= 0 for v in (self.x_width, self.partial_width, self.output_width)):
            raise ValueError("Invalid entry width")

    @property
    def metadata(self):
        return self.stage in {"B2", "B3"}

    @property
    def on_chip_metadata(self):
        return self.metadata and self.ablation != "B2a"

    @property
    def physical(self):
        return self.metadata and self.ablation not in {"B2a", "B2b"}

    @property
    def ordered_direct(self):
        return self.finalization == "ordered_direct_csr"

    @property
    def explicit(self):
        return self.stage == "B3"

    @property
    def x_bytes(self):
        return self.x_width or (8 if self.stage == "B0" or self.legacy_widths else self.layout.x_bytes)

    @property
    def partial_bytes(self):
        return self.partial_width or (8 if self.stage == "B0" or self.legacy_widths else 4 + self.layout.value_bytes)

    @property
    def output_bytes(self):
        return self.output_width or self.partial_bytes


class Infeasible(Exception):
    def __init__(self, cell, required):
        self.cell, self.required = cell, required
        super().__init__(f"Cell {cell} needs {required} accumulator bytes")


class Occupancy:
    def __init__(self, cap, trace):
        self.cap = cap
        self.current = dict(cache=0, resident=0, reserved=0, staging=0, fifo=0, io=0,
                            control=cap.control, pe=0)
        self.peak = self.current | {"accumulator": 0, "total": cap.control}
        self.total = cap.control
        self.limits = dict(cache=cap.cache, resident=cap.accumulator, reserved=cap.accumulator,
                           staging=cap.staging or 0, fifo=cap.fifo, io=cap.io, control=cap.control, pe=cap.pe)
        self.checks = 0
        self.edge = None
        self.trace = [] if trace else None

    def change(self, event, **values):
        s, peaks, total = self.current, self.peak, self.total
        for key, value in values.items():
            if not 0 <= value <= self.limits[key]:
                raise AssertionError(f"{event}: {key} capacity exceeded: {value}")
            total += value - s[key]
            s[key] = value
            if value > peaks[key]:
                peaks[key] = value
        accumulator = s["resident"] + s["reserved"]
        if accumulator > self.cap.accumulator or total > self.cap.total:
            raise AssertionError(f"{event}: logical capacity exceeded: {s}")
        self.total = total
        if accumulator > peaks["accumulator"]:
            peaks["accumulator"] = accumulator
        if total > peaks["total"]:
            peaks["total"] = total
        self.checks += 1
        if self.trace is not None:
            self.trace.append({"edge": self.edge, "event": event, **s, "accumulator": accumulator, "total": total})


@dataclass(frozen=True)
class RowRecord:
    address: int
    entries: tuple


class WholeCell:
    def __init__(self, workload, schedule, scenario, *, trace=False, capture_csr=False):
        self.work, self.schedule, self.config = workload, schedule, scenario
        if (scenario.stage == "B0") != (workload.source == "legacy"):
            raise ValueError("B0 requires Legacy input and B1–B3 require Assignment C")
        self.layout = scenario.layout
        self.capture_csr = scenario.explicit or capture_csr
        self.ledger = Ledger(trace)
        self.memory = Occupancy(scenario.capacity, trace)
        self.resident, self.cache = OrderedDict(), OrderedDict()
        self.spilled, self.temporary, self.finalized = {}, {}, set()
        self.staged = None
        self.addresses, self.offsets = {}, dict(spill=0, temp=0)
        self.indptr, self.indices, self.values, self.overflow = [0], [], [], []
        self.external_live = dict(input=0, index=0, spill=0, temp=0, output=0)
        self.external_peak = self.external_live | {"total": 0}
        self.live_record_counts = dict(spill=0, temp=0)
        self.spill_cells, self.readback_cells = set(), set()
        self.peak_rows = dict(resident=0, spilled=0, temporary=0)
        self.arithmetic_statistics = dict(zero_weight=0, quantized_zero=0, exact_unity=0,
                                          rounded_unity=0, active_contributions=0)
        if scenario.ordered_direct:
            from .workload import schedule as build_schedule
            if not np.array_equal(schedule.last, build_schedule(workload, schedule.order).last):
                raise ValueError("Invalid direct CSR last-edge marks")
            ordered = workload.cells[schedule.order]
            if np.any(ordered[1:] < ordered[:-1]):
                raise ValueError("ordered_direct_csr requires nondecreasing cell ordinals")

    def external_change(self, area, delta):
        self.external_live[area] += delta
        if self.external_live[area] < 0:
            raise AssertionError("Negative external live bytes")
        for key, value in (self.external_live | {"total": sum(self.external_live.values())}).items():
            self.external_peak[key] = max(self.external_peak[key], value)

    def release_record(self, arena, record):
        if self.config.metadata:
            self.external_change(arena, -sum(self.row_bytes(len(record.entries))))
            self.live_record_counts[arena] -= 1
            if self.live_record_counts[arena] < 0:
                raise AssertionError("Negative external live record count")

    def initialize(self):
        if not self.config.metadata:
            return
        work, ledger = self.work, self.ledger
        rows = np.unique(work.bins) if self.config.linked else np.arange(work.counts.shape[0])
        entries = int(np.diff(work.counts.indptr)[rows].sum())
        header = FORMATS["schedule"]["patch_header_bytes"]
        x_meta = 8*(len(rows) + 1) + (4*len(rows) if self.config.linked else 0)
        x_payload = entries*self.config.x_bytes
        schedule = header + len(work.bins)*self.layout.edge_bytes
        ledger.add("h2d_x", x_payload, x_meta, entries)
        ledger.add("h2d_schedule", metadata=schedule)
        ledger.add("dma_preload", x_payload, x_meta + schedule)
        ledger.add("kernel_header", metadata=header)
        self.index_size = FORMATS["spill"]["index_entry_bytes"]
        cells, genes = work.cell_count, work.counts.shape[1]
        index = align8(x_payload + x_meta + schedule)
        spill = index + cells*self.index_size
        max_record = align8(self.layout.row_payload(genes) + self.layout.row_metadata(genes))
        temp = spill + len(work.bins)*max_record
        output = temp + cells*max_record
        pointers = output + FORMATS["output"]["header_bytes"]
        indices = pointers + 8*(cells + 1)
        values = align8(indices + 4*cells*genes)
        end = values + self.layout.value_bytes*cells*genes
        if end > 1 << 64:
            raise ValueError("DRAM logical region exceeds u64 addresses")
        self.addresses = dict(index=index, spill=spill, temp=temp, output=output,
                              pointers=pointers, indices=indices, values=values, end=end)
        self.external_change("input", x_payload + x_meta + schedule)
        self.external_change("index", cells*self.index_size)
        self.transfer("index_init", metadata=cells*self.index_size, copies=cells)

    def transfer(self, event, payload=0, metadata=0, entries=0, *, copies=1, output=False):
        if self.config.physical and payload + metadata:
            # A bounded record fragment traverses scratch or FIFO; no whole-row copy.
            area = "fifo" if output else "io"
            fragment = min(16, payload + metadata)
            self.memory.change("transfer_" + event, **{area: fragment})
            self.memory.change("transfer_release", **{area: 0})
        self.ledger.add(event, payload, metadata, entries, copies=copies)

    def index(self, action):
        if self.config.metadata:
            self.transfer("index_" + action, metadata=self.index_size)

    def input_row(self, bin_id, n, active):
        cap, m, ledger = self.config.capacity, self.memory, self.ledger
        if self.staged != bin_id:
            self.staged = None
            if self.config.physical:
                m.change("staging_invalidate", staging=0)
        if not active:
            ledger.add("zero_edge_skip")
            return
        if self.staged == bin_id:
            ledger.add("adjacent_hit")
            return
        if bin_id in self.cache:
            self.cache.move_to_end(bin_id)
            ledger.add("cache_hit")
        else:
            if self.config.metadata:
                self.transfer("x_pointer_read", metadata=16)
            size = (CAPACITY["input_cache_row_descriptor_bytes"] + CAPACITY["input_cache_on_chip_entry_bytes"]*n
                    if self.config.on_chip_metadata else n*self.config.x_bytes)
            if n and size <= cap.cache:
                while m.current["cache"] + size > cap.cache:
                    _, old = self.cache.popitem(last=False)
                    m.change("cache_evict", cache=m.current["cache"] - old)
                    ledger.add("cache_evict")
                m.change("cache_fill_reserved", cache=m.current["cache"] + size)
                self.cache[bin_id] = size
                ledger.add("cache_fill")
            self.transfer("input_read", n*self.config.x_bytes, entries=n)
        if not self.config.physical:
            self.staged = bin_id
        elif n*CAPACITY["input_cache_on_chip_entry_bytes"] <= cap.staging:
            self.staged = bin_id
            m.change("staging_fill", staging=n*CAPACITY["input_cache_on_chip_entry_bytes"])
        else:
            ledger.add("streamed_edge")

    def row_size(self, n):
        return self.layout.accumulator(n) if self.config.on_chip_metadata else n*self.config.partial_bytes

    def row_bytes(self, n):
        if self.config.metadata:
            return self.layout.row_payload(n), self.layout.row_metadata(n)
        return n*self.config.partial_bytes, 0

    def write_record(self, arena, event, row, *, encoded=False):
        payload, metadata = self.row_bytes(len(row))
        self.transfer(event, payload, metadata, len(row), output=True)
        address = -1
        if self.config.metadata:
            address = self.addresses[arena] + self.offsets[arena]
            self.offsets[arena] += align8(payload + metadata)
            boundary = "temp" if arena == "spill" else "output"
            if self.addresses[arena] + self.offsets[arena] > self.addresses[boundary]:
                raise AssertionError("DRAM record exceeds arena")
            self.external_change(arena, payload + metadata)
            self.live_record_counts[arena] += 1
            key = "spilled" if arena == "spill" else "temporary"
            self.peak_rows[key] = max(self.peak_rows[key], self.live_record_counts[arena])
        if encoded:
            entries = row
        elif self.config.arithmetic == "support":
            entries = tuple(sorted(row)) if self.config.metadata else tuple(row)
        else:
            entries = tuple((gene, self.layout.pack(row[gene])) for gene in sorted(row))
        return RowRecord(address, entries)

    def read_record(self, event, record):
        entries = record.entries
        payload, metadata = self.row_bytes(len(entries))
        self.transfer(event, payload, metadata, len(entries))
        if self.config.arithmetic == "support":
            return set(entries)
        return {gene: self.layout.unpack(value) for gene, value in entries}

    def reserve_row(self, cell, old_size, new_size):
        cap, m = self.config.capacity.accumulator, self.memory
        if new_size > cap:
            raise Infeasible(cell, new_size)
        delta = new_size - old_size
        while m.current["resident"] + delta > cap:
            # Current row is pinned outside the eviction list, but remains charged.
            victim = next(iter(self.resident))
            row = self.resident[victim]
            self.spilled[victim] = self.write_record("spill", "partial_write", row)
            if self.config.metadata:
                self.spill_cells.add(victim)
            self.index("update")
            del self.resident[victim]
            m.change("spill_release", resident=m.current["resident"] - self.row_size(len(row)))
        m.change("row_reserve", reserved=delta)

    def commit_row(self, event):
        m = self.memory
        m.change(event, resident=m.current["resident"] + m.current["reserved"], reserved=0)

    def update(self, cell, first, end, weight):
        counts, m = self.work.counts, self.memory
        row = self.resident.pop(cell, None)
        if row is None:
            self.index("read")
            previous = self.spilled.get(cell)
            if previous is not None:
                if self.config.metadata:
                    self.readback_cells.add(cell)
                self.reserve_row(cell, 0, self.row_size(len(previous.entries)))
                row = self.read_record("partial_read", previous)
                self.commit_row("reload_commit")
                self.index("update")
                del self.spilled[cell]
                self.release_record("spill", previous)
            else:
                row = set() if self.config.arithmetic == "support" else {}
        if self.config.arithmetic == "support" and not self.config.metadata:
            # Payload-only stages have no explicit staging or transient row buffer.
            genes = counts.indices[first:end].tolist()
            prior = len(row)
            growth = sum(gene not in row for gene in genes)
            self.reserve_row(cell, self.row_size(prior), self.row_size(prior + growth))
            row.update(genes)
            self.commit_row("update_commit")
        else:
            for offset in range(first, end):
                gene = int(counts.indices[offset])
                value = (None if self.config.arithmetic == "support" else
                         self.layout.product(int(counts.data[offset]), weight))
                if value == 0:
                    continue
                if gene not in row:
                    prior = self.row_size(len(row)) if row else 0
                    self.reserve_row(cell, prior, self.row_size(len(row) + 1))
                    if value is None:
                        row.add(gene)
                    else:
                        row[gene] = (0, False)
                    self.commit_row("insert_commit")
                if value is not None:
                    if self.config.physical:
                        m.change("pe_update", pe=16)
                    row[gene] = self.layout.accumulate(row[gene], value)
                    if self.config.physical:
                        m.change("pe_release", pe=0)
        if row:
            self.resident[cell] = row
            if self.config.metadata:
                self.peak_rows["resident"] = max(self.peak_rows["resident"], len(self.resident))

    def finalize(self, cell):
        if cell in self.finalized:
            raise AssertionError("Cell finalized twice")
        self.finalized.add(cell)
        row = self.resident.get(cell)
        prior = None
        if row is None:
            self.index("read")
            prior = self.spilled.get(cell)
            if prior is not None:
                self.readback_cells.add(cell)
                # DRAM-to-DRAM row copy is streamed through bounded scratch/FIFO.
                n = len(prior.entries)
                payload, metadata = self.row_bytes(n)
                self.transfer("partial_read", payload, metadata, n)
                self.memory.change("forward_fragment", io=min(16, payload + metadata))
                if self.config.ordered_direct:
                    self.emit_direct(cell, prior.entries, encoded=True)
                else:
                    self.temporary[cell] = self.write_record("temp", "temp_write", prior.entries, encoded=True)
                self.memory.change("forward_release", io=0)
                del self.spilled[cell]
                self.release_record("spill", prior)
        if self.config.ordered_direct and prior is None:
            self.emit_direct(cell, row or ())
        elif row:
            self.temporary[cell] = self.write_record("temp", "temp_write", row)
        if not self.config.ordered_direct or prior is not None:
            self.index("update")
        self.ledger.add("cell_finalized")
        if cell in self.resident:
            del self.resident[cell]
            self.memory.change("final_release", resident=self.memory.current["resident"] - self.row_size(len(row)))

    def append_row(self, row, *, encoded=False):
        if self.config.arithmetic == "value":
            items = ((gene, self.layout.unpack(raw)) for gene, raw in row) if encoded else (
                (gene, row[gene]) for gene in sorted(row))
            for gene, (value, overflow) in items:
                self.indices.append(gene)
                self.values.append(value)
                self.overflow.append(overflow)
        else:
            self.indices.extend(row if encoded else sorted(row))
        self.indptr.append(len(self.indices))

    def emit_output(self, row, *, encoded=False):
        n = len(row)
        self.append_row(row, encoded=encoded)
        z = len(self.indices)
        if (self.addresses["indices"] + 4*z > self.addresses["values"] or
                self.addresses["values"] + self.layout.value_bytes*z > self.addresses["end"] or
                len(self.indptr) > self.work.cell_count + 1):
            raise AssertionError("CSR write exceeds reserved output regions")
        self.external_change("output", (4 + self.layout.value_bytes)*n + 8)
        if n:
            self.transfer("final_write", self.layout.row_payload(n), 4*n, n, output=True)

    def emit_direct(self, cell, row, *, encoded=False):
        next_cell = len(self.indptr) - 1
        if cell < next_cell:
            raise AssertionError("Out-of-order CSR completion")
        for _ in range(next_cell, cell):
            self.emit_output(())
        self.emit_output(row, encoded=encoded)

    def drain(self):
        l = self.ledger
        if not self.config.explicit:
            for row in self.resident.values():
                self.transfer("final_write", len(row)*self.config.output_bytes if not self.config.metadata
                              else self.layout.row_payload(len(row)),
                              self.layout.row_metadata(len(row)) if self.config.metadata else 0, len(row), output=True)
            for record in self.spilled.values():
                n = len(record.entries)
                payload, metadata = self.row_bytes(n)
                # Only the byte classification changes. B1 may price final entries differently.
                if not self.config.metadata and self.config.output_bytes != self.config.partial_bytes:
                    l.add("legacy_repriced_partial", payload, entries=n)
                    l.add("legacy_repriced_final", self.config.output_bytes*n, entries=n)
                else:
                    l.add("legacy_reclassify", payload, metadata, n)
            if self.capture_csr:
                for cell in range(self.work.cell_count):
                    record = self.spilled.get(cell)
                    if record is not None:
                        self.append_row(record.entries, encoded=self.config.metadata or self.config.arithmetic == "value")
                    else:
                        self.append_row(self.resident.get(cell, ()))
            self.resident.clear()
            for record in self.spilled.values():
                self.release_record("spill", record)
            self.spilled.clear()
            return
        if not self.config.finish:
            for cell in range(self.work.cell_count):
                self.finalize(cell)
        elif len(self.finalized) != len(np.unique(self.work.cells)):
            raise AssertionError("Missing last-edge finalization")
        for cell in range(len(self.indptr) - 1, self.work.cell_count):
            if self.config.ordered_direct:
                self.emit_output(())
                continue
            self.index("read")
            record = self.temporary.get(cell)
            if record is not None:
                n = len(record.entries)
                payload, metadata = self.row_bytes(n)
                self.transfer("temp_read", payload, metadata, n)
                self.memory.change("forward_fragment", io=min(16, payload + metadata))
                self.emit_output(record.entries, encoded=True)
                self.memory.change("forward_release", io=0)
                del self.temporary[cell]
                self.release_record("temp", record)
            else:
                self.emit_output(())
        metadata = FORMATS["output"]["header_bytes"] + 8*len(self.indptr)
        self.external_change("output", FORMATS["output"]["header_bytes"] + 8)
        self.transfer("final_write", metadata=metadata, output=True)
        for event in ("d2h", "dma_readback"):
            l.add(event, self.layout.row_payload(len(self.indices)), metadata + 4*len(self.indices), len(self.indices))

    def run(self):
        self.initialize()
        self.memory.change("initial_state")
        l, w = self.ledger, self.work
        try:
            for position, edge in enumerate(self.schedule.order):
                l.edge = self.memory.edge = position + 1
                bin_id, cell = int(w.bins[edge]), int(w.cells[edge])
                first, end = map(int, w.counts.indptr[bin_id:bin_id + 2])
                weight = self.layout.encode(w.weights[edge]) if self.config.arithmetic == "value" else None
                active = bool(w.weights[edge] > 0) if weight is None else weight.active
                if self.capture_csr:
                    stats = self.arithmetic_statistics
                    stats["zero_weight"] += int(w.weights[edge] == 0)
                    stats["exact_unity"] += int(w.weights[edge] == 1)
                    stats["rounded_unity"] += int(weight is not None and weight.rounded)
                    stats["quantized_zero"] += int(weight is not None and not active and not weight.original_zero)
                    stats["active_contributions"] += (end - first) if active else 0
                if self.config.metadata:
                    self.transfer("schedule_read", metadata=self.layout.edge_bytes)
                self.input_row(bin_id, end - first, active)
                if active and end != first:
                    self.update(cell, first, end, weight)
                if self.config.finish and self.schedule.last[position]:
                    self.finalize(cell)
            l.edge = self.memory.edge = "drain"
            self.drain()
        except Infeasible as exc:
            return dict(status="infeasible", edge=l.edge, cell=exc.cell, required_bytes=exc.required,
                        peak=self.memory.peak, capacity_checks=self.memory.checks)
        if self.resident or self.spilled or self.temporary:
            raise AssertionError("Live rows remain after drain")
        self.cache.clear()
        self.staged = None
        self.memory.change("drained", resident=0, cache=0, staging=0)
        result = l.report(explicit=self.config.explicit, stage=self.config.stage)
        result.update(status="ok", capacity=asdict(self.config.capacity), peak=self.memory.peak,
                      capacity_checks=self.memory.checks, occupancy_trace=self.memory.trace,
                      live=dict(resident=0, spilled=0, temporary=0), address_regions=self.addresses,
                      dram_high_water=self.offsets)
        if self.config.metadata:
            if any(self.live_record_counts.values()):
                raise AssertionError("Live DRAM records remain")
            fixed = self.addresses["spill"]
            csr_alignment = align8(4*len(self.indices)) - 4*len(self.indices) if self.config.explicit else 0
            footprint = fixed + sum(self.offsets.values()) + self.external_live["output"] + csr_alignment
            if footprint > self.addresses["end"]:
                raise AssertionError("Compact footprint exceeds reserved address span")
            result["dram_capacity"] = dict(
                reserved_address_span_bytes=self.addresses["end"],
                append_high_water_bytes=self.offsets,
                live_bytes_at_end=self.external_live,
                live_peak_bytes=self.external_peak,
                compact_region_footprint_bytes=footprint,
                reserved_minus_compact_footprint_bytes=self.addresses["end"] - footprint,
                input_bytes=self.external_live["input"], index_bytes=self.external_live["index"],
                final_csr_bytes=self.external_live["output"], compact_csr_alignment_bytes=csr_alignment,
                peak_rows=self.peak_rows)
            result["spill_reload"] = dict(spilled_unique_rows=len(self.spill_cells),
                                           read_back_unique_rows=len(self.readback_cells),
                                           spill_events=result["events"].get("partial_write", {}).get("count", 0),
                                           read_back_events=result["events"].get("partial_read", {}).get("count", 0))
        if self.capture_csr:
            result["csr"] = dict(indptr=self.indptr, indices=self.indices,
                                 values=self.values, overflow=self.overflow)
            result["arithmetic_statistics"] = self.arithmetic_statistics | {"overflowed_keys": sum(self.overflow)}
        return result


def simulate(workload, order, scenario, *, trace=False, capture_csr=False):
    return WholeCell(workload, order, scenario, trace=trace, capture_csr=capture_csr).run()
