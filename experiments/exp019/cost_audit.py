"""Observe real model offsets without retaining a patch-sized access trace."""
from collections import defaultdict
from hashlib import sha256
from struct import Struct

from .architecture_variants import DirtyKeyKernel
from .cost_model import granules
from .integrated_kernel import CellKernel
from .interface_kernel import KeyKernel


REQUEST = Struct("<BQQ")


class AccessAudit:
    def __init__(self):
        self.totals = defaultdict(lambda: dict(requests=0, logical_bytes=0, isolated64=0,
                                               adjacent64=0, crossings=0))
        self.examples = defaultdict(list)
        self.names = {}
        self.digest = sha256()
        self.previous = None

    def request(self, kind, offset, length):
        if not length:
            return
        ident = self.names.setdefault(kind, len(self.names))
        self.digest.update(REQUEST.pack(ident, offset, length))
        entry = self.totals[kind]
        rounded = granules(offset, length)
        entry["requests"] += 1
        entry["logical_bytes"] += length
        entry["isolated64"] += rounded
        entry["crossings"] += int(rounded > ((length + 63) // 64) * 64)
        end = offset + length
        same_line = self.previous == (kind, offset) and offset % 64 != 0
        entry["adjacent64"] += rounded - 64 * int(same_line)
        self.previous = (kind, end)
        if len(self.examples[kind]) < 12:
            self.examples[kind].append([offset, length])

    def report(self):
        return dict(traffic=dict(self.totals), examples=dict(self.examples), kind_ids=self.names,
                    ordered_sha256=self.digest.hexdigest())


class ObservedRow:
    def __init__(self, row, observer, kind):
        self.row, self.observer, self.kind = row, observer, kind

    def __getattr__(self, name):
        return getattr(self.row, name)

    def __len__(self):
        return len(self.row)

    def __iter__(self):
        # The existing model emits one logical full-array scan at drain.
        return iter(self.row)

    def read(self, gene):
        self.observer.request(self.kind + "_state_read", gene * self.width, self.width)
        return self.row.read(gene)

    def write(self, gene, data, fresh):
        suffix = "_state_write" if fresh else "_state_rewrite"
        self.observer.request(self.kind + suffix, gene * self.width, len(data))
        return self.row.write(gene, data, fresh)


class Observe:
    def __init__(self, *args, **kwargs):
        self.address_audit = AccessAudit()
        super().__init__(*args, **kwargs)

    def transfer(self, event, payload=0, metadata=0, entries=0, **kwargs):
        if event in {"dense_init_write", "dense_drain_read", "key_spill_init", "row_spill_init", "row_drain_read"}:
            self.address_audit.request(event, 0, payload)
        if event == "final_write" and getattr(self, "records", None) is not None:
            self.address_audit.request("b_record_write" if payload else "b_header_write",
                                       len(self.records) if payload else 0, payload or metadata)
        return super().transfer(event, payload, metadata, entries, **kwargs)

    def new_external(self, event):
        row = super().new_external(event)
        return ObservedRow(row, self.address_audit, "key" if event == "key_spill_init" else "row")

    def spill_current(self, cell):
        old = tuple(self.resident.get(cell, ()))
        super().spill_current(cell)
        for gene in old:
            self.address_audit.request("a_state_copy", gene * self.external.width, self.external.width)
        self.external = ObservedRow(self.external, self.address_audit, "a")

    def drain(self):
        super().drain()
        if getattr(self, "records", None) is not None:
            self.address_audit.request("b_dma_read", 0, len(self.records))


class ObservedCell(Observe, CellKernel):
    pass


class ObservedKey(Observe, KeyKernel):
    pass


class ObservedDirty(Observe, DirtyKeyKernel):
    pass


def reconcile(observer, result, demand, stats):
    trace, events = observer.report(), result["events"]
    traffic = trace["traffic"]

    def observed(*names):
        return sum(traffic.get(name, {}).get("logical_bytes", 0) for name in names)

    def payload(*names):
        return sum(events.get(name, {}).get("payload", 0) for name in names)

    matches = {
        "dense_init_write": (observed("dense_init_write"), payload("dense_init_write")),
        "dense_drain": (observed("dense_drain_read"), payload("dense_drain_read")),
        "dense_copy": (observed("a_state_copy"), payload("dense_spill_write")),
        "dense_accumulate_read": (observed("a_state_read"), payload("dense_reload_read")),
        "dense_accumulate_write": (observed("a_state_write", "a_state_rewrite"), payload("dense_update_write")),
        "key_and_row_initialization": (observed("key_spill_init", "row_spill_init"),
                                       payload("key_spill_init", "row_spill_init")),
        "key_spill_writes": (observed("key_state_write"), payload("partial_write")),
        "key_spill_reads": (observed("key_state_read"), payload("partial_read")),
        "key_clear": (observed("key_state_rewrite"), payload("key_spill_clear")),
        "c_row_copy_and_writes": (observed("row_state_write"), payload("row_spill_write")),
        "c_row_drain": (observed("row_drain_read"), payload("row_drain_read")),
    }
    if "b_dma_read" in traffic:
        matches["b_output_dram"] = (observed("b_record_write", "b_header_write"), demand["output"])
        matches["b_dma"] = (observed("b_dma_read"), demand["d2h_bytes"])
    if any(a != b for a, b in matches.values()):
        raise ValueError(f"Address audit does not match logical ledger: {matches}")
    sram = dict(lookup_read_bytes=2 * stats.get("lookup_reads", 0),
                lookup_write_bytes=2 * stats.get("lookup_writes", 0),
                lookup_reset_bytes=stats.get("lookup_reset_bytes", 0),
                bitmap_read_bytes=stats.get("bitmap_reads", 0), bitmap_write_bytes=stats.get("bitmap_writes", 0),
                state_read_bytes=8 * stats.get("slot_state_reads", 0),
                state_write_bytes=8 * stats.get("slot_state_writes", 0),
                row_read_bytes=stats.get("row_read", 0), row_write_bytes=stats.get("row_write", 0),
                fifo_ops=stats.get("fifo_ops", 0), free_ops=stats.get("free_ops", 0))
    return trace | dict(reconciled=matches, sram_logical_directions=sram)
