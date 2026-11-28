"""EXP-004: peak active sparse accumulator payload with last-edge release."""
from src.enact_data import parser, load_patch, report
from src.memory_model import coordinates, edge_order, peak_active
import numpy as np


def main():
    args = parser(__doc__).parse_args()
    x, xr, w, degree, bi, ci, weights, ref = load_patch(args)
    if not np.all(weights > 0):
        raise ValueError('Support-only model requires strictly positive weights')
    xy = coordinates(args)
    results = {}
    for label, matrix in [('all', x), ('reference', xr)]:
        results[label] = {}
        for name, mode, tile in [('row', 'row', 32), ('tile16', 'tile', 16),
                                 ('tile32', 'tile', 32), ('tile64', 'tile', 64),
                                 ('cell', 'cell', 32)]:
            order = edge_order(bi, ci, xy, mode, tile)
            results[label][name] = peak_active(matrix, bi, ci, order, w.shape[0])
    report(args, dict(bytes_per_entry=8, results=results))


if __name__ == '__main__':
    main()
