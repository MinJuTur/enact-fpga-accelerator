"""Validated canonical output wire; F18 is byte compatible with EXP-015."""
from struct import Struct

import numpy as np

from experiments.exp015.output_wire import HEADER as F18_HEADER, MAGIC as F18_MAGIC


F23_HEADER = Struct("<8sBB6xQQQ24x")
F23_MAGIC = b"EX19CSR1"


def width_for(fraction, width):
    if (fraction, width) not in ((18,4), (23,5), (23,8)):
        raise ValueError("Invalid external format")
    return width


def pad_for(fraction, width, nnz):
    return 4 * (nnz % 2) if (fraction, width) == (23, 8) else 0


def pack(csr, shape, fraction, width):
    width_for(fraction, width)
    cells, genes = shape
    ptr, idx, values, flags = (np.asarray(csr[k], dtype=np.int64)
                               for k in ("indptr","indices","values","overflow"))
    nnz = len(idx)
    if (len(values) != nnz or len(flags) != nnz or np.any((flags < 0) | (flags > 1))
            or np.any((values <= 0) | (values >= 1 << (fraction + 11)))):
        raise ValueError("Invalid output values or flags")
    validate_indexes(ptr, idx, shape)
    words = (values | (flags << (fraction + 11))).astype("<u8")
    if fraction == 18:
        header = F18_HEADER.pack(F18_MAGIC,cells,genes,nnz)
    else:
        header = F23_HEADER.pack(F23_MAGIC,fraction,width,cells,genes,nnz)
    body = words.view("u1").reshape(nnz,8)[:,:width].tobytes()
    return b"".join((header,ptr.astype("<u8").tobytes(),idx.astype("<u4").tobytes(),
                     bytes(pad_for(fraction,width,nnz)),body))


def validate_indexes(ptr, idx, shape):
    cells, genes = shape
    if (len(ptr)!=cells+1 or ptr[0]!=0 or ptr[-1]!=len(idx)
            or np.any(ptr[1:]<ptr[:-1]) or np.any((idx<0)|(idx>=genes))):
        raise ValueError("Invalid CSR pointers or index")
    increasing = idx[1:]>idx[:-1]
    cuts = ptr[(ptr>0)&(ptr<len(idx))].astype(np.intp)
    increasing[cuts-1]=True
    if not increasing.all():
        raise ValueError("Noncanonical CSR")


def unpack(data, shape, fraction, width):
    width_for(fraction,width)
    if len(data)<64:
        raise ValueError("Truncated output header")
    if fraction==18:
        magic,cells,genes,nnz=F18_HEADER.unpack_from(data)
        valid=magic==F18_MAGIC and not any(data[32:64])
    else:
        magic,f,w,cells,genes,nnz=F23_HEADER.unpack_from(data)
        valid=(magic,f,w)==(F23_MAGIC,fraction,width) and not any(data[10:16]+data[40:64])
    pad=pad_for(fraction,width,nnz)
    offset=64+8*(cells+1)+4*nnz
    if not valid or (cells,genes)!=shape or len(data)!=offset+pad+width*nnz:
        raise ValueError("Invalid output contract or length")
    if any(data[offset:offset+pad]):
        raise ValueError("Invalid output alignment padding")
    ptr=np.frombuffer(data,"<u8",cells+1,64)
    idx=np.frombuffer(data,"<u4",nnz,64+8*(cells+1))
    validate_indexes(ptr,idx,shape)
    bytes_=np.zeros((nnz,8),dtype="u1")
    bytes_[:,:width]=np.frombuffer(data,"u1",nnz*width,offset+pad).reshape(nnz,width)
    words=bytes_.view("<u8").ravel()
    bits=fraction+11
    values=words&((1<<bits)-1)
    if np.any(words>>(bits+1)) or np.any(values==0):
        raise ValueError("Invalid value padding or zero output")
    return dict(indptr=ptr,indices=idx,values=values,overflow=(words>>bits).astype(bool))
