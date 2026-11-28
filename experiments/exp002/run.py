"""EXP-002: reproduce ENACT reference W @ X in float64."""
from src.enact_data import parser, load_patch, aggregate, report
import numpy as np


def main():
    p = parser(__doc__)
    p.add_argument('--atol', type=float, default=1e-7)
    args = p.parse_args()
    if not np.isfinite(args.atol) or args.atol < 0:
        p.error('--atol must be finite and nonnegative')
    x, xr, w, degree, bi, ci, weights, ref = load_patch(args)
    y = aggregate(w, xr)
    target = ref.to_numpy(dtype=np.float64)
    if not np.isfinite(target).all():
        raise ValueError('Nonfinite reference values')
    delta = np.abs(y.toarray() - target)
    errors = int(np.count_nonzero(delta > args.atol))
    report(args, dict(shape=list(y.shape), reference_nnz=int(np.count_nonzero(target)),
                      reproduced_nnz=y.nnz, reference_sum=float(target.sum()),
                      reproduced_sum=float(y.sum()), max_abs_error=float(delta.max()),
                      atol=args.atol, errors_above_atol=errors, passed=errors == 0))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
