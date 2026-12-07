"""B's DRAM key records and independent Host canonicalization."""
from struct import Struct

import numpy as np


HEADER=Struct("<8sBB6xQQQ24x")
MAGIC=b"EX19KEY1"
COORD=Struct("<II")


def canonical(data,shape,fraction,width):
    if len(data)<64:
        raise ValueError("Truncated key stream")
    magic,f,w,cells,genes,n=HEADER.unpack_from(data)
    stride=8+width
    if (magic,f,w,cells,genes)!=(MAGIC,fraction,width,*shape) or len(data)!=64+n*stride:
        raise ValueError("Key stream shape, count or precision mismatch")
    if any(data[10:16]) or any(data[40:64]):
        raise ValueError("Nonzero key stream padding")
    dtype=np.dtype([("cell","<u4"),("gene","<u4"),("value","u1",(width,))])
    entries=np.frombuffer(data,dtype,offset=64)
    if np.any(entries["cell"]>=cells) or np.any(entries["gene"]>=genes):
        raise ValueError("Invalid key coordinate")
    order=np.lexsort((entries["gene"],entries["cell"]))
    cell=entries["cell"][order]
    idx=entries["gene"][order]
    if np.any((cell[1:]==cell[:-1])&(idx[1:]==idx[:-1])):
        raise ValueError("Duplicate key output")
    raw=np.zeros((n,8),dtype=np.uint8)
    raw[:,:width]=entries["value"][order]
    words=raw.view("<u8").ravel()
    bits=fraction+11
    values=words&((1<<bits)-1)
    if np.any(words>>(bits+1)) or np.any(values==0):
        raise ValueError("Invalid state padding or zero key")
    ptr=np.r_[0,np.bincount(cell,minlength=cells).cumsum()]
    temp=order.nbytes+cell.nbytes+idx.nbytes+raw.nbytes+values.nbytes+int(n*width)+ptr.nbytes
    return dict(indptr=ptr,indices=idx,values=values,overflow=(words>>bits).astype(bool)),temp
