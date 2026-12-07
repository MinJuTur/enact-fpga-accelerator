"""Independent exact-ratio oracle over (cell, bin, gene, count, weight) rows."""
from fractions import Fraction
from operator import index


def coefficient(weight, fraction):
    # Fraction rounding applies ties-to-even using the exact binary64 ratio.
    ratio = Fraction.from_float(float(weight))
    if not 0 <= ratio <= 1:
        raise ValueError("Expected weight in [0, 1]")
    return round(ratio * (2 ** fraction))


def reference(rows, fraction, integer):
    totals = {}
    for cell, _, gene, count, weight in rows:
        if isinstance(count, bool) or not 0 <= index(count) <= 65535:
            raise ValueError("Expected u16 count")
        key = cell, gene
        totals[key] = totals.get(key, 0) + index(count) * coefficient(weight, fraction)
    cap = 2 ** (fraction + integer) - 1
    return {key: (min(value, cap), value > cap) for key, value in totals.items()}


def canonical_arrays(states, shape):
    """Produce canonical CSR arrays plus an aligned overflow array."""
    cells, genes = shape
    indptr, indices, values, flags = [0] * (cells + 1), [], [], []
    for (cell, gene), (value, overflow) in sorted(states.items()):
        if not (0 <= cell < cells and 0 <= gene < genes):
            raise ValueError("Output key outside CSR shape")
        if value:
            indptr[cell + 1] += 1
            indices.append(gene)
            values.append(value)
            flags.append(overflow)
    for cell in range(cells):
        indptr[cell + 1] += indptr[cell]
    return dict(indptr=indptr, indices=indices, values=values, overflow=flags)
