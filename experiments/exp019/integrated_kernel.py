"""Packet-backed B3 with Phase 1-B arithmetic and cell-level retirement."""
from dataclasses import dataclass, replace
from types import SimpleNamespace

import numpy as np

from experiments.exp012.formats import Layout, Weight
from experiments.exp012.workload import Schedule
from experiments.exp013.model import baseline_config, breakdown
from experiments.exp014 import compressed, wire
from experiments.exp014.packed_access import map_lookup
from experiments.exp014.phase4_models import TracedB3, partition

from .integrated_output import pad_for, width_for
from .pe import Precision, accumulate, product
from .serialization import pack_state, unpack_state


CONTROL_DELTA = 16
INGRESS_BOUND = 84


@dataclass(frozen=True)
class PELayout(Layout):
    width: int = 4

    @property
    def value_bytes(self):
        return width_for(self.fraction,self.width)

    def row_metadata(self, n):
        return 8+4*n+pad_for(self.fraction,self.width,n)

    def encode(self, word):
        word=int(word)
        return Weight(word&0xffffff,bool(word&(1<<24)),bool(word&(2<<24)),False)

    def product(self, count, weight):
        return product(count, int(weight.q), weight.exact or weight.rounded, self.precision)

    def accumulate(self, state, contribution):
        return accumulate(state,contribution,self.precision)

    @property
    def precision(self):
        return _PRECISIONS[self.fraction]

    def pack(self,state):
        return pack_state(self.fraction,self.width,state)

    def unpack(self,raw):
        return unpack_state(self.fraction,self.width,raw)


_PRECISIONS = {f: Precision(f) for f in (18,23)}


def capacity(mode):
    base=partition(64,mode)
    return replace(base,accumulator=base.accumulator-CONTROL_DELTA,
                   control=base.control+CONTROL_DELTA)


class ExternalRow:
    """Spilled cell state indexed by gene in off-chip DRAM."""
    def __init__(self, genes, layout):
        self.width=layout.value_bytes
        self.data=bytearray(genes*self.width)
        self.nnz=0

    def read(self,gene):
        offset=gene*self.width
        return bytes(self.data[offset:offset+self.width])

    def write(self,gene,payload,was_zero):
        offset=gene*self.width
        self.data[offset:offset+self.width]=payload
        self.nnz+=int(was_zero)

    def __len__(self):
        return self.nnz

    def __iter__(self):
        for gene in range(len(self.data)//self.width):
            raw=self.read(gene)
            if any(raw):
                yield gene,raw


class CellKernel(TracedB3):
    def __init__(self, data, fraction, width, memory, *, cap=None, events=False):
        self.raw=compressed.storage(data)
        raw=self.raw
        if raw.fraction!=fraction or raw.format not in (compressed.FORMATS["B0"],compressed.FORMATS["C3"]):
            raise ValueError("Packet precision or format mismatch")
        # Full decoding validates untrusted wire syntax. Its materialized X is
        # released here; the execution loop reads from the resident wire bytes.
        compressed.decode(data)
        edges=np.frombuffer(raw.schedule_bytes,wire.EDGE,count=raw.edge_count)
        lengths=np.zeros(raw.bins,dtype=np.int64)
        lengths[raw.linked]=np.diff(raw.pointers)
        self.lengths=lengths
        counts=SimpleNamespace(shape=(raw.bins,raw.features),indptr=np.r_[0,lengths.cumsum()])
        work=SimpleNamespace(source="assignment_c",bins=edges["bin"],cells=edges["cell"],
                             weights=edges["word"],cell_count=raw.cells,counts=counts)
        order=Schedule(np.arange(len(edges)),(edges["word"]&(4<<24))!=0)
        config=replace(baseline_config(cap or capacity(memory),"value"),
                       layout=PELayout(f"F{fraction}",width=width))
        super().__init__(work,order,config)
        self.packet_bytes=len(data)
        self.rows={}
        self.staged_row=None
        self.selected=None
        self.external=None
        self.external_cell=None
        self.external_segments=0
        self.map_probes=0
        self.lifecycle=[] if events else None
        self.terms={"raw":0,"unity":0,"multiply":0,"zero":0}
        self.last_committed_edge=None

    def input_row(self, bin_id, n, active):
        pos=self.memory.edge-1
        if self.lifecycle is not None and self.schedule.last[pos]:
            self.lifecycle.append((int(self.work.cells[pos]),"edge_received",self.memory.edge))
        self.terms["raw"]+=n
        old_staged=self.staged
        hit=bin_id in self.rows
        super().input_row(bin_id,n,active)
        if not active:
            self.terms["zero"]+=n
            if self.staged is None:
                self.staged_row=None
            self.selected=None
            return
        if old_staged==bin_id:
            self.selected=self.staged_row
        elif hit:
            self.selected=self.rows[bin_id]
        else:
            mapped, probes=map_lookup(self.raw.linked,bin_id)
            self.map_probes+=probes
            a,b=map(int,self.raw.pointers[mapped:mapped+2])
            if b-a!=n:
                raise ValueError("Wire pointer disagrees with row extent")
            raw_row=self.raw.entries[a:b]
            # A fitting cache/staging row is materialized at its decoded width.
            # Oversized uncached rows use a wire-backed view and scalar reads.
            self.selected=raw_row.astype(wire.ENTRY,copy=True) if (
                bin_id in self.cache or self.staged==bin_id) else raw_row
        self.staged_row=self.selected if self.staged==bin_id else None
        if bin_id in self.cache:
            self.rows[bin_id]=self.selected
        for victim in self.rows.keys()-self.cache.keys():
            del self.rows[victim]

    def update(self,cell,first,end,weight):
        row=self.selected
        if row is None or len(row)!=end-first:
            raise ValueError("Active edge has no decoded X row")
        self.terms["unity" if weight.exact or weight.rounded else "multiply"]+=len(row)
        resident=self.resident.get(cell)
        count=len(resident) if resident else 0
        limit=self.config.capacity.accumulator
        if self.external is None and self.row_size(count+len(row))>limit:
            growth=sum(int(g) not in resident for g in row["gene"]) if resident else len(row)
            if self.row_size(count+growth)>limit:
                self.spill_current(cell)
        if self.external is not None:
            if cell!=self.external_cell:
                raise ValueError("External row crossed a cell boundary")
            for gene,x in row:
                self.update_external(int(gene),int(x),weight)
        else:
            self.work.counts.indices=row["gene"]
            self.work.counts.data=row["count"]
            super().update(cell,0,len(row),weight)
        self.last_committed_edge=self.memory.edge

    def spill_current(self,cell):
        if self.config.capacity.io<16:
            raise ValueError("Insufficient spill scratch")
        old=self.resident.pop(cell,None)
        self.external=ExternalRow(self.work.counts.shape[1],self.layout)
        self.external_cell=cell
        self.external_segments+=1
        self.external_change("spill",len(self.external.data))
        self.transfer("dense_init_write",len(self.external.data),metadata=16)
        if old:
            for gene,state in old.items():
                self.external.write(gene,self.layout.pack(state),True)
            self.transfer("dense_spill_write",len(old)*self.layout.width,entries=len(old))
            self.memory.change("dense_spill_release",resident=0)

    def update_external(self,gene,x,weight):
        row=self.external
        current=self.layout.unpack(row.read(gene))
        self.transfer("dense_reload_read",row.width,entries=1)
        self.memory.change("pe_update",pe=16)
        result=self.layout.accumulate(current,self.layout.product(x,weight))
        self.memory.change("pe_release",pe=0)
        row.write(gene,self.layout.pack(result),current[0]==0)
        self.transfer("dense_update_write",row.width,entries=1)

    def finalize(self,cell):
        if self.lifecycle is not None:
            self.lifecycle.append((cell,"updates_committed",self.last_committed_edge))
            self.lifecycle.append((cell,"drain",self.memory.edge))
        if self.external is None:
            super().finalize(cell)
        else:
            if cell!=self.external_cell or cell in self.finalized:
                raise ValueError("Bad external cell retirement")
            row=self.external
            self.transfer("dense_drain_read",len(row.data))
            self.emit_direct(cell,row,encoded=True)
            self.ledger.add("cell_finalized")
            self.finalized.add(cell)
            self.external_change("spill",-len(row.data))
            self.external=self.external_cell=None
        if self.lifecycle is not None:
            self.lifecycle.append((cell,"output_accepted_and_released",self.memory.edge))
        self.last_committed_edge=None

    def drain(self):
        if self.external is not None:
            raise ValueError("Live spilled row at patch end")
        super().drain()
        pad=pad_for(self.layout.fraction,self.layout.width,len(self.indices))
        if pad:
            self.transfer("final_write",metadata=pad,output=True)
            self.external_change("output",pad)
            for event in ("d2h","dma_readback"):
                self.ledger.add(event,metadata=pad,copies=0)
        self.rows.clear()
        self.selected=self.staged_row=None

    def demands(self,result):
        if result["status"]!="ok":
            raise ValueError(f"Kernel did not finish: {result['status']}")
        parts=breakdown(result["events"])
        parts["partial_read"]+=self.ledger.size("dense_reload_read","dense_drain_read")
        parts["partial_write"]+=self.ledger.size("dense_init_write","dense_spill_write","dense_update_write")
        if sum(parts.values())!=result["kernel_dram_total_bytes"]:
            raise ValueError("Kernel ledger does not reconcile")
        parts["x_payload"]=self.ledger.events["input_read"].entries*self.raw.entries.dtype.itemsize
        miss=self.ledger.events["x_pointer_read"].count
        parts["x_pointer"]=miss*2*self.raw.pointers.dtype.itemsize
        return parts|{"kernel_bytes":sum(parts.values()),"h2d_bytes":self.packet_bytes,
                      "d2h_bytes":result["pcie"]["d2h"],"ingress_dram_bytes":self.packet_bytes,
                      "preload_bytes":self.packet_bytes,"readback_bytes":result["dma_dram"]["dma_readback"],
                      "staging_write_bytes":0,"staging_read_bytes":0,
                      "format":"B0" if self.raw.format==compressed.FORMATS["B0"] else "C3",
                      "edges":self.raw.edge_count,"cells":self.raw.cells,
                      "output_nnz":len(self.indices),"row_retire":len(self.finalized),
                      "spill_events":self.ledger.events["partial_write"].count+self.external_segments,
                      "reload_events":self.ledger.events["partial_read"].count+self.ledger.events["dense_reload_read"].count,
                      "cache_misses":miss,"cache_hits":self.ledger.events["cache_hit"].count,
                      "cache_evictions":self.ledger.events["cache_evict"].count,
                      "adjacent_hits":self.ledger.events["adjacent_hit"].count,
                      "oversized_streamed_edges":self.ledger.events["streamed_edge"].count,
                      "map_probes":self.map_probes,"map_lookup_bytes":4*self.map_probes,
                      "raw_contributions":self.terms["raw"],"active_contributions":self.terms["unity"]+self.terms["multiply"],
                      "active_unity_contributions":self.terms["unity"],
                      "active_nonunity_contributions":self.terms["multiply"],
                      "inactive_contributions":self.terms["zero"],
                      "peak_accumulator":result["peak"]["accumulator"],"peak_total_baseline_bytes":result["peak"]["total"],
                      "peak_io_bytes":result["peak"]["io"],"budget_kib":64}
