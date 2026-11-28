"""EXP-003: unit-weight bypass opportunity, not measured speedup."""
from src.enact_data import parser, load_patch, report
import numpy as np


def main():
    args = parser(__doc__).parse_args()
    x, xr, w, degree, bi, ci, weights, ref = load_patch(args)
    unique = degree[bi] == 1
    unit = weights == 1.0
    metrics = dict(connections=len(bi), unique_connections=int(unique.sum()),
                   exact_unit_weight_connections=int(unit.sum()))
    for key, matrix in [('all', x), ('reference', xr)]:
        n = np.diff(matrix.indptr)[bi]
        total = int(n.sum())
        bypass = int(n[unique].sum())
        exact = int(n[unit].sum())
        metrics[key] = dict(linked_input_nnz=int(np.diff(matrix.indptr)[degree > 0].sum()),
                            expanded_nnz=total, unique_bin_operations=bypass,
                            shared_bin_operations=total-bypass, exact_unit_weight_operations=exact,
                            unique_bin_bypass_fraction=bypass/total if total else None)
    report(args, metrics)


if __name__ == '__main__':
    main()
