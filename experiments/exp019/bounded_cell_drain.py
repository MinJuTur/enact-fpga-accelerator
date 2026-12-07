"""Gene-presence bitmap that drains one cell accumulator in canonical gene order.

The bitmap replaces the unpriced ``sorted(row)`` of the Phase 3 A model. It is scanned word by word
(64 genes per word). Every word read, every nonzero word cleared and the entry probes needed to fetch
the value of each present gene are counted by the caller, so no comparison sort is needed.
"""
import numpy as np

WORD_BYTES = 8


class PresenceBitmap:
    def __init__(self, genes):
        if genes <= 0:
            raise ValueError("Invalid gene count")
        self.genes = genes
        self.words = (genes + 63) // 64
        self.bytes = self.words * WORD_BYTES
        self.bits = bytearray(self.bytes)

    def set(self, gene):
        self.bits[gene >> 3] |= 1 << (gene & 7)

    def is_set(self, gene):
        return bool(self.bits[gene >> 3] >> (gene & 7) & 1)

    def scan(self):
        """Return ascending gene ordinals, the words read and the nonzero words that must be cleared."""
        raw = np.frombuffer(self.bits, dtype=np.uint8)
        present = np.flatnonzero(np.unpackbits(raw, bitorder="little"))
        nonzero = int(np.count_nonzero(np.frombuffer(self.bits, dtype="<u8")))
        return present.tolist(), self.words, nonzero

    def clear(self):
        self.bits[:] = bytes(self.bytes)

    def population(self):
        return int(np.unpackbits(np.frombuffer(self.bits, dtype=np.uint8)).sum())
