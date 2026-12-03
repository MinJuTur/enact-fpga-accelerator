"""Phase 2 fixed-width reference packet for the EXP-012 logical input layout."""
from dataclasses import dataclass
from struct import Struct

import numpy as np

from experiments.exp012.formats import Layout

HEADER = Struct("<8sBB6x6Q")
MAGIC = b"ENACTX01"
ENTRY = np.dtype([("gene", "<u4"), ("count", "<u2")])
EDGE = np.dtype([("bin", "<u4"), ("cell", "<u4"), ("word", "<u4")])
MAX_U32 = (1 << 32) - 1


@dataclass(frozen=True)
class Packet:
    fraction: int
    bins: int
    cells: int
    features: int
    linked: np.ndarray
    pointers: np.ndarray
    entries: np.ndarray
    edges: np.ndarray

    @property
    def sizes(self):
        return dict(header=HEADER.size, linked_map=len(self.linked)*4,
                    pointers=len(self.pointers)*8, entries=len(self.entries)*ENTRY.itemsize,
                    edges=len(self.edges)*EDGE.itemsize)


def prepare_x(work):
    if max(*work.counts.shape, work.cell_count) > MAX_U32:
        raise ValueError("Workload dimensions exceed u32")
    X = work.counts
    linked = np.unique(work.bins)
    pointers = np.empty(len(linked)+1, dtype="<u8")
    pointers[0] = 0
    np.cumsum(np.diff(X.indptr)[linked], dtype=np.uint64, out=pointers[1:])
    mask = np.zeros(X.shape[0], dtype=bool)
    mask[linked] = True
    selected = np.repeat(mask, np.diff(X.indptr))
    entries = np.empty(int(pointers[-1]), dtype=ENTRY)
    entries["gene"], entries["count"] = X.indices[selected], X.data[selected]
    return linked.astype("<u4"), pointers, entries


def prepare_edges(work, schedule, fraction):
    order = schedule.order
    edges = np.empty(len(order), EDGE)
    edges["bin"], edges["cell"] = work.bins[order], work.cells[order]
    layout = Layout(f"F{fraction}")
    for i, (source, last) in enumerate(zip(order, schedule.last)):
        w = layout.encode(work.weights[source])
        edges["word"][i] = w.q | ((int(w.exact) | int(w.rounded) << 1 | int(last) << 2) << 24)
    return edges


def prepare(work, schedule, fraction):
    return Packet(fraction, work.counts.shape[0], work.cell_count, work.counts.shape[1],
                  *prepare_x(work), prepare_edges(work, schedule, fraction))


def validate(packet):
    p = packet
    if p.fraction not in (18, 23) or not all(0 <= n <= MAX_U32 for n in (p.bins, p.cells, p.features)):
        raise ValueError("Unsupported dimensions or precision")
    if any(a.dtype != dtype or a.ndim != 1 for a, dtype in (
        (p.linked, np.dtype("<u4")), (p.pointers, np.dtype("<u8")),
        (p.entries, ENTRY), (p.edges, EDGE),
    )):
        raise ValueError("Unexpected field type or width")
    if len(p.pointers) != len(p.linked)+1 or p.pointers[0] != 0 or p.pointers[-1] != len(p.entries) or np.any(
        p.pointers[1:] < p.pointers[:-1]
    ):
        raise ValueError("Invalid linked CSR pointers")
    if np.any(p.entries["gene"] >= p.features) or np.any(p.entries["count"] == 0):
        raise ValueError("Invalid X entry")
    increasing = p.entries["gene"][1:] > p.entries["gene"][:-1]
    boundaries = p.pointers[(p.pointers > 0) & (p.pointers < len(p.entries))]
    increasing[boundaries.astype(np.intp)-1] = True
    if not increasing.all():
        raise ValueError("Noncanonical gene order")
    bins, cells, words = (p.edges[k] for k in ("bin", "cell", "word"))
    if np.any(bins >= p.bins) or np.any(cells >= p.cells) or not np.array_equal(np.unique(bins), p.linked):
        raise ValueError("Invalid bin map or edge ID")
    if np.any(cells[1:] < cells[:-1]):
        raise ValueError("Noncanonical cell order")
    flags, q = words >> 24, words & 0xffffff
    last = np.r_[cells[1:] != cells[:-1], True] if len(cells) else np.empty(0, bool)
    unity = flags & 3
    if np.any(flags > 7) or np.any(unity == 3) or np.any(q >= 1 << p.fraction) or np.any((unity != 0) & (q != 0)):
        raise ValueError("Invalid q or flags")
    if not np.array_equal((flags & 4) != 0, last):
        raise ValueError("Invalid last-edge marks")


def encode(packet):
    validate(packet)
    p = packet
    return b"".join((HEADER.pack(MAGIC, 1, p.fraction, p.bins, p.cells, p.features,
                                  len(p.linked), len(p.entries), len(p.edges)),
                     p.linked.tobytes(), p.pointers.tobytes(), p.entries.tobytes(), p.edges.tobytes()))


def decode(data):
    if not isinstance(data, bytes) or len(data) < HEADER.size:
        raise ValueError("Expected immutable packet bytes with complete header")
    magic, version, fraction, bins, cells, features, rows, nnz, n_edges = HEADER.unpack_from(data)
    if magic != MAGIC or version != 1 or any(data[10:16]):
        raise ValueError("Invalid packet header")
    sections = ((np.dtype("<u4"), rows), (np.dtype("<u8"), rows+1), (ENTRY, nnz), (EDGE, n_edges))
    if len(data) != HEADER.size + sum(dtype.itemsize*n for dtype, n in sections):
        raise ValueError("Packet length differs from header")
    offset = HEADER.size
    arrays = []
    for dtype, count in sections:
        arrays.append(np.frombuffer(data, dtype, count=count, offset=offset))
        offset += dtype.itemsize*count
    packet = Packet(fraction, bins, cells, features, *arrays)
    validate(packet)
    return packet


def audit(work, schedule, packet):
    """Compare decoded content to source identities and an integer-ratio quantizer."""
    X = work.counts
    if (packet.bins, packet.features, packet.cells) != (*X.shape, work.cell_count):
        raise ValueError("Dimensions differ from source")
    order = schedule.order
    if not np.array_equal(np.sort(order), np.arange(len(work.bins))):
        raise ValueError("Source schedule is not a permutation")
    if not all(np.array_equal(packet.edges[field], original[order]) for field, original in (
        ("bin", work.bins), ("cell", work.cells),
    )):
        raise ValueError("Edge identity, multiplicity or sequence mismatch")
    linked = np.unique(work.bins)
    sizes = np.diff(X.indptr)
    if not np.array_equal(packet.linked, linked) or not np.array_equal(np.diff(packet.pointers), sizes[linked]):
        raise ValueError("Linked map or row length mismatch")
    picked = np.repeat(np.isin(np.arange(X.shape[0]), linked), sizes)
    if not np.array_equal(packet.entries["gene"], X.indices[picked]) or not np.array_equal(
        packet.entries["count"], X.data[picked]
    ):
        raise ValueError("X content mismatch")
    scale = 1 << packet.fraction
    active = 0
    for i, edge in enumerate(order):
        w = float(work.weights[edge])
        num, den = w.as_integer_ratio()
        q, remainder = divmod(num*scale, den)
        q += 2*remainder > den or (2*remainder == den and q % 2 == 1)
        flags = (1 if w == 1 else 2 if q == scale else 0) | (4 if schedule.last[i] else 0)
        if int(packet.edges["word"][i]) != (flags << 24) | (0 if q == scale else q):
            raise ValueError("Independent q or flags mismatch")
        if q:
            active += int(sizes[work.bins[edge]])
    positions = np.searchsorted(packet.linked, packet.edges["bin"])
    words = packet.edges["word"]
    decoded_active = ((words & 0xffffff) != 0) | (((words >> 24) & 3) != 0)
    if active != int(np.diff(packet.pointers)[positions[decoded_active]].sum()):
        raise ValueError("Active contribution count mismatch")
    return active


def decoded_csr(packet):
    """Evaluate only decoded input, keeping one cell accumulator at a time."""
    p = packet
    pointers, genes, values, flags = [0], [], [], []
    row = {}
    cell = 0
    scale = 1 << p.fraction
    limit = (scale << 11) - 1
    for edge, linked_row in zip(p.edges, np.searchsorted(p.linked, p.edges["bin"])):
        word = int(edge["word"])
        q = scale if (word >> 24) & 3 else word & 0xffffff
        if q:
            a, b = p.pointers[linked_row:linked_row+2]
            for gene, count in p.entries[a:b]:
                g = int(gene)
                row[g] = row.get(g, 0) + int(count)*q
        if word & (4 << 24):
            target = int(edge["cell"])
            pointers.extend([len(genes)]*(target-cell))
            for g in sorted(row):
                genes.append(g)
                values.append(min(row[g], limit))
                flags.append(row[g] > limit)
            pointers.append(len(genes))
            row.clear()
            cell = target+1
    pointers.extend([len(genes)]*(p.cells-cell))
    return dict(indptr=pointers, indices=genes, values=values, overflow=flags)
