"""Byte accounting by event and boundary, with optional fixture traces."""
from collections import defaultdict
from dataclasses import dataclass, asdict


@dataclass
class Tally:
    count: int = 0
    payload: int = 0
    metadata: int = 0
    entries: int = 0


class Ledger:
    def __init__(self, trace=False):
        self.events = defaultdict(Tally)
        self.trace = [] if trace else None
        self.edge = None

    def add(self, event, payload=0, metadata=0, entries=0, *, copies=1):
        if min(payload, metadata, entries, copies) < 0:
            raise ValueError("Negative ledger event")
        entry = self.events[event]
        entry.count += copies
        entry.payload += payload
        entry.metadata += metadata
        entry.entries += entries
        if self.trace is not None:
            self.trace.append(dict(edge=self.edge, event=event, payload=payload,
                                   metadata=metadata, entries=entries, copies=copies))

    def size(self, *events):
        return sum(self.events[key].payload + self.events[key].metadata for key in events if key in self.events)

    def report(self, *, explicit=False, stage=None):
        traffic = {key: self.size(key) for key in ("input_read", "partial_read", "partial_write", "final_write")}
        # Legacy classification is a reporting adjustment. Physical event history is retained.
        terminal = self.size("legacy_reclassify")
        repriced = self.size("legacy_repriced_partial")
        traffic["partial_write"] -= terminal + repriced
        traffic["final_write"] += terminal + self.size("legacy_repriced_final")
        traffic["total"] = sum(traffic.values())
        pcie = {key: self.size(key) for key in ("h2d_x", "h2d_schedule", "d2h")}
        dma = {key: self.size(key) for key in ("dma_preload", "dma_readback")}
        exclusions = set(pcie) | set(dma) | {"legacy_reclassify", "legacy_repriced_partial", "legacy_repriced_final"}
        accounted = sum(v.payload + v.metadata for k, v in self.events.items() if k not in exclusions)
        payload = sum(v.payload for k, v in self.events.items() if k not in exclusions)
        metadata = sum(v.metadata for k, v in self.events.items() if k not in exclusions)
        if payload + metadata != accounted:
            raise AssertionError("Kernel ledger does not balance")
        result = dict(schema_version=2, pcie=pcie, dma_dram=dma, accounted_kernel_bytes=accounted,
                      kernel_payload_bytes=payload, kernel_metadata_bytes=metadata,
                      events={k: asdict(v) for k, v in self.events.items()}, trace=self.trace)
        if explicit:
            result["kernel_dram_total_bytes"] = accounted
        else:
            result.update(traffic=traffic, comparison_basis="legacy_payload" if stage == "B0" else "synthetic_ablation",
                          terminal_adjustment="reprice" if repriced else "legacy_reclassification")
        return result
