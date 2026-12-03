"""Packed EXP-014 v2 input formats, with the v1 reference left intact."""
from dataclasses import dataclass
from struct import Struct

import numpy as np

from . import wire

HEADER = Struct("<8sBBBBI6Q")
U32 = Struct("<I")
PAIR = Struct("<II")
ENTRY16 = np.dtype([("gene", "<u2"), ("count", "<u2")])
MAX_U64 = (1 << 64) - 1


@dataclass(frozen=True)
class Format:
    gene16: bool = False
    pointer32: bool = False
    schedule: int = 0

    def __post_init__(self):
        if self.schedule not in range(4):
            raise ValueError("Unknown schedule format")

    @property
    def identifier(self):
        return int(self.gene16) | int(self.pointer32) << 1 | self.schedule << 2

    @property
    def entry_dtype(self):
        return ENTRY16 if self.gene16 else wire.ENTRY

    @property
    def pointer_dtype(self):
        return np.dtype("<u4" if self.pointer32 else "<u8")


FORMATS = {
    "B0": Format(), "C1": Format(gene16=True), "C2": Format(pointer32=True),
    "C3": Format(True, True), "C4": Format(schedule=1), "C5": Format(schedule=2),
    "C6": Format(schedule=3), "C7": Format(True, True, 3),
}


def select_format(request, features, max_gene, max_offset):
    if not (0 <= features <= wire.MAX_U32 and -1 <= max_gene < features and 0 <= max_offset <= MAX_U64):
        raise ValueError("Invalid feature dimension, gene or pointer range")
    return Format(request.gene16 and features <= 65536 and max_gene < 65536,
                  request.pointer32 and max_offset <= wire.MAX_U32, request.schedule)


def checked_address(base, offset, stride):
    if not (0 <= base <= MAX_U64 and 0 <= offset <= MAX_U64 and stride in (4, 6)):
        raise ValueError("Invalid payload address operands")
    address = base + offset*stride
    if address > MAX_U64:
        raise ValueError("Payload address exceeds u64")
    return address


def encode_schedule(edges, mode):
    if not mode:
        return edges.tobytes(), 0, 0
    cells = edges["cell"]
    flags = (edges["word"] >> 24).astype(np.uint8)
    grouped, skip_unity = bool(mode & 2), bool(mode & 1)
    n = len(edges)
    run_start = np.zeros(n, dtype=bool)
    if grouped and n:
        run_start[0] = True
        run_start[1:] = cells[1:] != cells[:-1]
    starts = np.flatnonzero(run_start)
    lengths = np.diff(np.r_[starts, n]) if grouped else np.empty(0, dtype=int)
    if np.any(lengths > wire.MAX_U32) or len(starts) > wire.MAX_U32:
        raise ValueError("Cell run count or length exceeds u32")
    has_q = ((flags & 3) == 0) if skip_unity else np.ones(n, dtype=bool)
    # For S2 preserve the v1 q-before-flags order after removing cell.
    fixed = 5 if grouped else 9
    widths = fixed + 3*has_q + 8*run_start
    total = int(widths.sum())
    offsets = np.cumsum(widths, dtype=np.int64)-widths
    dest = np.empty(total, dtype=np.uint8)
    for column, values in enumerate((cells[starts], lengths.astype("<u4"))):
        view = np.ascontiguousarray(values, dtype="<u4").view(np.uint8).reshape(-1, 4)
        dest[offsets[starts, None]+4*column+np.arange(4)] = view
    body = offsets + 8*run_start
    bins = np.ascontiguousarray(edges["bin"]).view(np.uint8).reshape(-1, 4)
    dest[body[:, None]+np.arange(4)] = bins
    if not grouped:
        ids = np.ascontiguousarray(cells).view(np.uint8).reshape(-1, 4)
        dest[body[:, None]+4+np.arange(4)] = ids
    words = np.ascontiguousarray(edges["word"]).view(np.uint8).reshape(-1, 4)
    flag_offset = fixed-1 if skip_unity else fixed+2
    q_offset = fixed if skip_unity else fixed-1
    dest[body+flag_offset] = flags
    dest[body[has_q, None]+q_offset+np.arange(3)] = words[has_q, :3]
    return dest.tobytes(), len(starts), 8*len(starts)


class ChunkReader:
    """Keep a view of the current input chunk and at most one partial field."""
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.current = memoryview(b"")

    def take(self, size):
        if len(self.current) >= size:
            result = self.current[:size]
            self.current = self.current[size:]
            return result
        partial = bytearray(self.current)
        self.current = memoryview(b"")
        while len(partial) < size:
            self.current = memoryview(next(self.chunks, b""))
            if not self.current:
                raise ValueError("Truncated schedule field")
            consumed = min(size-len(partial), len(self.current))
            partial.extend(self.current[:consumed])
            self.current = self.current[consumed:]
        return partial

    def finish(self):
        if self.current or any(self.chunks):
            raise ValueError("Trailing schedule bytes")


def edge_stream(chunks, mode, edge_count, run_count):
    """Yield canonical edges from nonempty chunks, with bounded parser state."""
    reader = ChunkReader(chunks)
    grouped, omit = bool(mode & 2), bool(mode & 1)
    remaining = runs = 0
    previous = -1
    for i in range(edge_count):
        if grouped and remaining == 0:
            cell, remaining = PAIR.unpack(reader.take(8))
            runs += 1
            if cell <= previous or not 0 < remaining <= edge_count-i or runs > run_count:
                raise ValueError("Invalid cell run header")
            previous = cell
        if grouped:
            bin_id = U32.unpack(reader.take(4))[0]
        else:
            bin_id, cell = PAIR.unpack(reader.take(8))
        if omit:
            flags = reader.take(1)[0]
            q = 0 if flags & 3 else int.from_bytes(reader.take(3), "little")
        else:
            word = U32.unpack(reader.take(4))[0]
            flags, q = word >> 24, word & 0xffffff
        if grouped:
            remaining -= 1
            if bool(flags & 4) != (remaining == 0):
                raise ValueError("Run length and last flag disagree")
        yield bin_id, cell, q | flags << 24
    if remaining or runs != run_count:
        raise ValueError("Run or edge count mismatch")
    reader.finish()


def encode(packet, request):
    if request == FORMATS["B0"]:
        return wire.encode(packet), request, dict(packet.sizes, run_headers=0, padding=0)
    wire.validate(packet)
    p = packet
    selected = choose(p, request)
    return _encode_selected(p, selected)


def choose(packet, request):
    genes = packet.entries["gene"]
    return select_format(request, packet.features, int(genes.max()) if len(genes) else -1,
                         int(packet.pointers[-1]))


def _encode_selected(p, selected):
    """Pack a canonical packet after validation and format selection."""
    if selected == FORMATS["B0"]:
        data = wire.encode(p)
        return data, selected, dict(p.sizes, run_headers=0, padding=0)
    parts, sizes = packet_parts(p, selected)
    return b"".join(parts), selected, sizes


def packet_parts(p, selected):
    """Materialize wire sections from an already validated canonical packet."""
    edges, runs, run_headers = encode_schedule(p.edges, selected.schedule)
    counts = (p.bins, p.cells, p.features, len(p.linked), len(p.entries), len(p.edges))
    header = (HEADER.pack(wire.MAGIC, 2, p.fraction, selected.identifier, 0, runs, *counts)
              if selected.identifier else wire.HEADER.pack(wire.MAGIC, 1, p.fraction, *counts))
    pointers = p.pointers.astype(selected.pointer_dtype, copy=False).tobytes()
    entries = p.entries.astype(selected.entry_dtype, copy=False).tobytes()
    linked = p.linked.tobytes()
    return (header, linked, pointers, entries, edges), dict(
        header=len(header), linked_map=len(linked), pointers=len(pointers), entries=len(entries),
        edges=len(edges)-run_headers, run_headers=run_headers, padding=0)


@dataclass(frozen=True)
class Storage:
    format: Format
    fraction: int
    bins: int
    cells: int
    features: int
    linked: np.ndarray
    pointers: np.ndarray
    entries: np.ndarray
    schedule_bytes: memoryview
    edge_count: int
    run_count: int
    section_offsets: tuple


def storage(data):
    if not isinstance(data, bytes) or len(data) < HEADER.size:
        raise ValueError("Expected complete immutable packet")
    magic, version, fraction, fmt, reserved, runs, bins, cells, features, rows, nnz, edges = HEADER.unpack_from(data)
    if (magic != wire.MAGIC or version not in (1, 2) or reserved or fmt > 15
            or (version == 1 and (fmt or runs)) or (version == 2 and fmt == 0)):
        raise ValueError("Invalid format identifier, version or reserved field")
    selected = Format(bool(fmt & 1), bool(fmt & 2), fmt >> 2)
    if (fraction not in (18, 23) or max(bins, cells, features) > wire.MAX_U32 or rows > bins
            or (selected.gene16 and features > 65536) or (selected.pointer32 and nnz > wire.MAX_U32)
            or (selected.schedule & 2 and not (int(edges > 0) <= runs <= min(cells, edges)))
            or (not selected.schedule & 2 and runs)):
        raise ValueError("Invalid header dimensions, precision or runs")
    dtypes = (np.dtype("<u4"), selected.pointer_dtype, selected.entry_dtype)
    counts = (rows, rows+1, nnz)
    offsets = (HEADER.size, HEADER.size+4*rows)
    offsets += (offsets[-1]+(rows+1)*dtypes[1].itemsize,)
    end = offsets[-1]+nnz*dtypes[2].itemsize
    minimum = (5 if selected.schedule & 2 else 9) + (0 if selected.schedule & 1 else 3)
    tail = len(data)-end-8*runs
    if not minimum*edges <= tail <= (minimum+(3 if selected.schedule & 1 else 0))*edges:
        raise ValueError("X section or schedule length exceeds packet bounds")
    arrays = [np.frombuffer(data, dtype, count=count, offset=offset)
              for dtype, count, offset in zip(dtypes, counts, offsets)]
    return Storage(selected, fraction, bins, cells, features, *arrays, memoryview(data)[end:],
                   edges, runs, (0, *offsets, end, len(data)))


def decode(data, chunk_size=None):
    if chunk_size is not None and chunk_size <= 0:
        raise ValueError("Chunk size must be positive")
    raw = storage(data)
    if raw.format == FORMATS["B0"] and chunk_size is None:
        return wire.decode(data)
    body = raw.schedule_bytes
    if not raw.format.schedule and chunk_size is None:
        edges = np.frombuffer(body, dtype=wire.EDGE)
    else:
        size = (len(body) or 1) if chunk_size is None else chunk_size
        chunks = (body[i:i+size] for i in range(0, len(body), size))
        edges = np.fromiter(edge_stream(chunks, raw.format.schedule, raw.edge_count, raw.run_count), dtype=wire.EDGE)
    packet = wire.Packet(raw.fraction, raw.bins, raw.cells, raw.features, raw.linked,
                         raw.pointers.astype("<u8", copy=False), raw.entries.astype(wire.ENTRY, copy=False), edges)
    wire.validate(packet)
    return packet
