"""B/C key retirement policies on the same verified B3 packet/cache/PE path."""
from collections import OrderedDict
from dataclasses import replace

import numpy as np

from .integrated_kernel import CellKernel, ExternalRow, capacity
from .interface_output import COORD, HEADER, MAGIC
from .key_last import Reader


EMPTY, SPILLED, DONE = 65535, 65534, 65533
SLOT_BYTES, ENTRY_BYTES, CONTROL = 16, 10, 64
C_ROW_BYTES = 8190


def partition(mode, policy, genes, slots_override=None, row_override=None):
    if policy not in ("B","C") or not 0 <= genes <= 65536:
        raise ValueError("Unsupported policy or gene width")
    base=capacity(mode)
    lookup=genes*2
    row=(C_ROW_BYTES if row_override is None else row_override*ENTRY_BYTES) if policy=="C" else 0
    usable=base.accumulator-lookup-CONTROL-row
    slots=usable//SLOT_BYTES if slots_override is None else slots_override
    if slots<=0 or slots>=DONE or slots*SLOT_BYTES>usable:
        needed=base.reserve+base.cache+lookup+CONTROL+row+max(1,slots)*SLOT_BYTES
        raise ValueError(f"Capacity requires {needed} B; available {base.total} B")
    accumulator=slots*SLOT_BYTES+row
    cap=replace(base,accumulator=accumulator,control=base.control+base.accumulator-accumulator)
    return cap,dict(lookup=lookup,slots=slots,slot_bytes=SLOT_BYTES,row=row,control_add=CONTROL,
                    unused=usable-slots*SLOT_BYTES)


class KeyKernel(CellKernel):
    def __init__(self,data,sideband,fraction,width,memory,policy,*,slots=None,row=None):
        from experiments.exp014.compressed import storage
        raw=storage(data)
        cap,self.partition=partition(memory,policy,raw.features,slots,row)
        super().__init__(data,fraction,width,memory,cap=cap)
        self.policy=policy
        self.lasts=Reader(sideband)
        self.sideband_bytes=len(sideband)
        self.lookup=np.full(raw.features,EMPTY,dtype=np.uint16)
        self.slot_states=[None]*self.partition["slots"]
        self.free=list(reversed(range(len(self.slot_states))))
        self.pending=OrderedDict()
        self.key_spill=None
        self.spill_live=0
        self.row_limit=self.partition["row"]//ENTRY_BYTES
        self.row={}
        self.row_spill=None
        self.records=bytearray(64) if policy=="B" else None
        self.accepted=0
        self.ordinal=0
        self.completed=0
        self.early=0
        self.lead_edges=0
        self.cell_end=np.zeros(raw.cells,dtype=np.int64)
        # Simulation assertion table derived from the existing cell flags. It
        # is used only to measure release lead, never to decide retirement.
        self.cell_end[self.work.cells[self.schedule.last]]=np.flatnonzero(self.schedule.last)+1
        self.stats=dict(allocations=0,reuses=0,spills=0,reloads=0,peak_slots=0,
                        peak_pending=0,peak_row_bytes=0,peak_row_entries=0,
                        peak_overlap_bytes=0,spill_cells=0,row_spill_cells=0,
                        lookup_reads=0,lookup_writes=0,lookup_reset_bytes=0,
                        slot_state_reads=0,slot_state_writes=0,free_ops=0,
                        fifo_ops=0,row_write=0,row_read=0,sort_work=0,
                        staged_records=0,staging_peak=0)
        self.used_addresses=set()

    def account_live(self):
        residents=len(self.pending)
        row=len(self.row)*ENTRY_BYTES
        total=residents*SLOT_BYTES+row
        self.memory.change("key_live",resident=total)
        s=self.stats
        s["peak_slots"]=max(s["peak_slots"],residents)
        s["peak_pending"]=max(s["peak_pending"],residents+self.spill_live)
        s["peak_row_bytes"]=max(s["peak_row_bytes"],row)
        s["peak_row_entries"]=max(s["peak_row_entries"],len(self.row))
        s["peak_overlap_bytes"]=max(s["peak_overlap_bytes"],total)

    def lookup_write(self,gene,value):
        self.lookup[gene]=value
        self.stats["lookup_writes"]+=1

    def new_external(self,event):
        row=ExternalRow(self.raw.features,self.layout)
        self.external_change("spill",len(row.data))
        self.transfer(event,len(row.data),metadata=16)
        return row

    def allocate(self,gene,loc):
        s=self.stats
        if self.free:
            addr=self.free.pop()
            s["free_ops"]+=1
        else:
            victim,addr=self.pending.popitem(last=False)
            s["fifo_ops"]+=1
            if self.key_spill is None:
                self.key_spill=self.new_external("key_spill_init")
                s["spill_cells"]+=1
            self.key_spill.write(victim,self.layout.pack(self.slot_states[addr]),True)
            self.transfer("partial_write",self.layout.width,entries=1)
            self.lookup_write(victim,SPILLED)
            s["spills"]+=1
            self.spill_live+=1
            self.slot_states[addr]=None
        if self.slot_states[addr] is not None:
            raise ValueError("Uncleared slot at allocation")
        prior=(0,False)
        if loc==SPILLED:
            raw=self.key_spill.read(gene)
            self.key_spill.write(gene,bytes(self.layout.width),False)
            self.transfer("partial_read",self.layout.width,entries=1)
            self.transfer("key_spill_clear",self.layout.width)
            prior=self.layout.unpack(raw)
            if prior[0]==0:
                raise ValueError("Missing nonzero spilled state")
            self.spill_live-=1
            s["reloads"]+=1
        self.slot_states[addr]=prior
        self.pending[gene]=addr
        self.lookup_write(gene,addr)
        s["allocations"]+=1
        s["reuses"]+=int(addr in self.used_addresses)
        self.used_addresses.add(addr)
        s["fifo_ops"]+=1
        self.account_live()
        return addr

    def accept(self,cell,gene,state):
        s=self.stats
        if self.policy=="B":
            payload=COORD.pack(cell,gene)+self.layout.pack(state)
            # One bounded FIFO fragment is accepted into append-only DRAM.
            s["staging_peak"]=max(s["staging_peak"],len(payload))
            self.transfer("final_write",len(payload),entries=1,output=True)
            self.records.extend(payload)
            self.external_change("output",len(payload))
            s["staged_records"]+=1
        elif self.row_spill is not None or len(self.row)==self.row_limit:
            if self.row_spill is None:
                self.row_spill=self.new_external("row_spill_init")
                s["row_spill_cells"]+=1
                for g,past in self.row.items():
                    self.row_spill.write(g,self.layout.pack(past),True)
                self.transfer("row_spill_write",len(self.row)*self.layout.width)
                s["row_read"]+=len(self.row)*ENTRY_BYTES
                self.row.clear()
            self.row_spill.write(gene,self.layout.pack(state),True)
            self.transfer("row_spill_write",self.layout.width)
            self.account_live()
        else:
            self.row[gene]=state
            s["row_write"]+=ENTRY_BYTES
            self.account_live()
        self.accepted+=1

    def update(self,cell,first,end,weight):
        s=self.stats
        row=self.selected
        if len(row)!=end-first:
            raise ValueError("Missing issued X row")
        self.terms["unity" if weight.exact or weight.rounded else "multiply"]+=len(row)
        for gene,count in row:
            gene=int(gene)
            loc=int(self.lookup[gene])
            s["lookup_reads"]+=1
            if loc==DONE:
                raise ValueError("Contribution after key last")
            addr=self.allocate(gene,loc) if loc in (EMPTY,SPILLED) else loc
            state=self.layout.accumulate(self.slot_states[addr],self.layout.product(int(count),weight))
            self.slot_states[addr]=state
            s["slot_state_reads"]+=1
            s["slot_state_writes"]+=1
            if self.lasts.take():
                self.accept(cell,gene,state)
                lead=int(self.cell_end[cell])-self.memory.edge
                self.early+=int(lead>0)
                self.lead_edges+=lead
                self.slot_states[addr]=None
                del self.pending[gene]
                self.lookup_write(gene,DONE)
                self.free.append(addr)
                s["slot_state_writes"]+=1
                s["free_ops"]+=1
                s["fifo_ops"]+=1
                self.completed+=1
                self.account_live()

    def finalize(self,cell):
        if not self.schedule.last[self.memory.edge-1]:
            raise ValueError("Premature cell drain")
        if (self.pending or self.spill_live or len(self.free)!=len(self.slot_states)
                or self.completed!=self.accepted):
            raise ValueError("Cell closed with unfinished key or output")
        if self.policy=="C":
            if self.row_spill is not None:
                self.transfer("row_drain_read",len(self.row_spill.data))
                self.emit_direct(cell,self.row_spill,encoded=True)
                self.external_change("spill",-len(self.row_spill.data))
                self.row_spill=None
            else:
                n=len(self.row)
                self.stats["row_read"]+=n*ENTRY_BYTES
                self.stats["sort_work"]+=n*max(0,n-1).bit_length()
                self.emit_direct(cell,self.row)
                self.row.clear()
        if self.key_spill is not None:
            self.external_change("spill",-len(self.key_spill.data))
            self.key_spill=None
        self.lookup.fill(EMPTY)
        self.stats["lookup_reset_bytes"]+=self.partition["lookup"]
        self.finalized.add(cell)
        self.ledger.add("cell_finalized")
        self.account_live()

    def drain(self):
        self.lasts.finish()
        if (self.completed!=self.lasts.keys or self.pending or self.row or self.row_spill is not None
                or self.key_spill is not None or any(x is not None for x in self.slot_states)
                or len(self.free)!=len(self.slot_states)):
            raise ValueError("Unconsumed output or live slot at termination")
        self.transfer("last_read",self.sideband_bytes)
        if self.policy=="C":
            super().drain()
        else:
            self.records[:64]=HEADER.pack(MAGIC,self.layout.fraction,self.layout.width,
                                           self.raw.cells,self.raw.features,self.completed)
            self.transfer("final_write",metadata=64,output=True)
            self.external_change("output",64)
            for event in ("d2h","dma_readback"):
                self.ledger.add(event,payload=len(self.records))
            self.rows.clear()
            self.selected=self.staged_row=None

    def demands(self,result):
        # Reuse the common pricing and checks, with interface-specific events
        # folded into their existing categories only for this calculation.
        events=result["events"]
        extra={"partial_write":self.ledger.size("key_spill_init","key_spill_clear","row_spill_init","row_spill_write"),
               "partial_read":self.ledger.size("row_drain_read"),
               "schedule_read":self.sideband_bytes}
        mapped={k:dict(v) for k,v in events.items()}
        for name,value in extra.items():
            mapped.setdefault(name,dict(count=0,payload=0,metadata=0,entries=0))["metadata"]+=value
        demand=super().demands(result|{"events":mapped})
        demand["h2d_bytes"]+=self.sideband_bytes
        demand["ingress_dram_bytes"]+=self.sideband_bytes
        demand["preload_bytes"]+=self.sideband_bytes
        demand["output_nnz"]=self.completed
        demand["row_retire"]=self.raw.cells
        return demand
