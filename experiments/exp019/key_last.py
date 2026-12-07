"""Host-built packed key last and independent sort-based validation."""
from struct import Struct
from time import perf_counter_ns

import numpy as np
from experiments.exp014 import compressed, wire


HEADER=Struct("<8sQQ40x")
MAGIC=b"EX19LAST"


def prepare(data):
    start=perf_counter_ns()
    raw=compressed.storage(data)
    edges=np.frombuffer(raw.schedule_bytes,wire.EDGE,count=raw.edge_count)
    words=edges["word"]
    active=(words&0xffffff != 0)|(words&(3<<24) != 0)
    edge=edges[active]
    mapped=np.searchsorted(raw.linked,edge["bin"])
    lengths=np.diff(raw.pointers).astype(np.int64)[mapped]
    ends=np.cumsum(lengths)
    size=int(ends[-1]) if len(ends) else 0
    offsets=np.arange(size)-np.repeat(ends-lengths,lengths)
    locations=np.repeat(raw.pointers[mapped].astype(np.int64),lengths)+offsets
    genes=raw.entries["gene"][locations].astype(np.int64)
    keys=np.repeat(edge["cell"].astype(np.int64),lengths)*raw.features+genes
    # Walk each contiguous cell in its existing issue order. A dense
    # generation table is reused across cells; absolute positions are unique.
    last_table=np.full(raw.features,-1,dtype=np.int64)
    flags=np.zeros(size,dtype=bool)
    cuts=np.r_[0,np.flatnonzero(np.diff(keys//raw.features))+1,size] if size else [0]
    for a,b in zip(cuts[:-1],cuts[1:]):
        g=genes[a:b]
        pos=np.arange(a,b)
        np.maximum.at(last_table,g,pos)
        flags[a:b]=last_table[g]==pos
    count=int(flags.sum())
    payload=HEADER.pack(MAGIC,size,count)+np.packbits(flags,bitorder="little").tobytes()
    elapsed=perf_counter_ns()-start
    # Independent stable sort. Reconstructing each emitted coordinate from the
    # canonical decoded X verifies the issue count and multiplicity.
    decoded=compressed.decode(data)
    aux_lengths=np.diff(decoded.pointers).astype(np.int64)[mapped]
    aux_locations=np.repeat(decoded.pointers[mapped].astype(np.int64),aux_lengths)+offsets
    checked=np.repeat(edge["cell"].astype(np.int64),aux_lengths)*raw.features+decoded.entries["gene"][aux_locations]
    if not np.array_equal(keys,checked):
        raise ValueError("Independent wire expansion disagrees with issue stream")
    verify(keys,flags)
    temp=sum(x.nbytes for x in (active,edge,mapped,lengths,ends,offsets,locations,genes,keys,last_table,flags))
    return payload,{"active":size,"keys":count,"prepare_ns":elapsed,
                    "host_live_array_bytes":temp,"metadata_bytes":len(payload),
                    "validation":"independent decoded coordinates and stable last positions"}


def verify(keys,flags):
    order=np.argsort(keys,kind="stable")
    expected=np.zeros(len(keys),bool)
    if len(order):
        sorted_keys=keys[order]
        expected[order[np.r_[sorted_keys[1:]!=sorted_keys[:-1],True]]]=True
    if not np.array_equal(flags,expected):
        raise ValueError("Last position or multiplicity mismatch")


class Reader:
    def __init__(self,payload):
        if len(payload)<64:
            raise ValueError("Truncated sideband")
        magic,self.size,self.keys=HEADER.unpack_from(payload)
        if (magic!=MAGIC or any(payload[24:64]) or len(payload)!=64+(self.size+7)//8
                or self.keys>self.size or (self.size%8 and payload[-1]>>int(self.size%8))):
            raise ValueError("Invalid sideband")
        self.body=memoryview(payload)[64:]
        self.pos=0
        self.lasts=0

    def take(self):
        if self.pos>=self.size:
            raise ValueError("Sideband ended early")
        bit=(self.body[self.pos//8]>>(self.pos%8))&1
        self.pos+=1
        self.lasts+=bit
        return bit

    def finish(self):
        if (self.pos,self.lasts)!=(self.size,self.keys):
            raise ValueError("Sideband count mismatch")
