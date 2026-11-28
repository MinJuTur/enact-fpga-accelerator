"""EXP-005: logical external sparse payload traffic under equal budgets."""
from src.enact_data import parser, load_patch, aggregate, report
from src.memory_model import coordinates, edge_order, traffic
import numpy as np


def main():
    p = parser(__doc__)
    p.add_argument('--finish-early', action='store_true', help='Separate sensitivity test: free completed cells early')
    args = p.parse_args()
    x, xr, w, degree, bi, ci, weights, ref = load_patch(args)
    if not np.all(weights > 0):
        raise ValueError('Support-only model requires strictly positive weights')
    xy = coordinates(args)
    orders = {mode: edge_order(bi, ci, xy, mode) for mode in ['row', 'tile', 'cell']}
    results = {}
    for label, matrix, budgets in [('all', x, [64, 256, 512]), ('reference', xr, [4, 8, 16, 32])]:
        output_bytes = 8 * aggregate(w, matrix).nnz
        rows = []
        for kib in budgets:
            for name, mode, cached in [('row', 'row', False), ('tile32', 'tile', False),
                                      ('cell', 'cell', False), ('cell_cached', 'cell', True)]:
                budget = kib*1024
                cache = budget//4 if cached else 0
                metrics = traffic(matrix, bi, ci, orders[mode], budget, cache, args.finish_early)
                if metrics['final_write'] != output_bytes:
                    raise ValueError('Final payload does not match aggregate nonzero count')
                if metrics['partial_read'] != metrics['partial_write']:
                    raise ValueError('Unbalanced partial payload reads/writes')
                rows.append(dict(mode=name, budget_kib=kib, cache_bytes=cache, **metrics))
        results[label] = rows
    report(args, dict(bytes_per_entry=8, finish_early=args.finish_early, results=results))


if __name__ == '__main__':
    main()
