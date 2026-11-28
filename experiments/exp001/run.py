"""EXP-001: real patch characteristics and output sparsity."""
from src.enact_data import parser, load_patch, aggregate, report
import numpy as np


def main():
    args = parser(__doc__).parse_args()
    x, xr, w, degree, bi, ci, weights, ref = load_patch(args)
    linked = int(np.count_nonzero(degree))
    shared = int(np.count_nonzero(degree > 1))
    metrics = dict(bins=x.shape[0], cells=w.shape[0], connections=len(bi),
                   bin_degree_histogram=np.bincount(degree).tolist(), linked_bins=linked,
                   shared_bins=shared, shared_fraction_all=shared / len(degree),
                   shared_fraction_linked=shared / linked if linked else None)
    for key, matrix in [('all', x), ('reference', xr)]:
        y = aggregate(w, matrix)
        metrics[key] = dict(genes=matrix.shape[1], input_nnz=matrix.nnz,
                            output_nnz=y.nnz, output_sparsity=1-y.nnz/(y.shape[0]*y.shape[1]))
    report(args, metrics)


if __name__ == '__main__':
    main()
