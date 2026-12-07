"""Run address instrumentation only on fixtures and specified development inputs."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path

from experiments.exp012.formats import Capacity
from experiments.exp012.validation import independent_csr
from experiments.exp015.host import prepare_patch

from .cost_audit import ObservedCell, ObservedDirty, ObservedKey, reconcile
from .integrated_host import encode
from .integrated_output import pack, unpack
from .architecture_variants import canonical_packed_order
from .key_last import prepare
from .phase1b import equal
from .phase3 import validate
from .phase5 import PRIOR, RAW, case_id, read, save, verify_prepared
from .test_integration import fixture


AUDITS = (("patch_5_5", "C", 23, "C3", "M1", 5), ("patch_5_5", "C", 23, "C3", "M1", 8),
          ("patch_3_5", "B", 23, "C3", "M1", 5))


def audit_case(prepared, policy, f, fmt, memory, width, *, force=False, patch=None):
    data, order, _, _ = encode(prepared, f, fmt)
    shape = prepared.work.cell_count, prepared.work.counts.shape[1]
    if policy == "A":
        cap = Capacity(1912, 256, 56, 1024, 256, 128, 128, 64) if force else None
        kernel = ObservedCell(data, f, width, memory, cap=cap)
    else:
        last, _ = prepare(data)
        if force:
            kernel = ObservedKey(data, last, f, width, memory, policy, slots=1, row=1)
        else:
            kernel = ObservedDirty(data, last, f, width, memory, policy, shape[1])
    result = kernel.run()
    demands = kernel.demands(result)
    if policy == "B":
        payload = bytes(kernel.records)
        csr, _ = canonical_packed_order(payload, shape, f, width)
    else:
        payload = pack(result["csr"], shape, f, width)
        csr = unpack(payload, shape, f, width)
    hashes = validate(csr, independent_csr(prepared.work, order, f"F{f}", "value")[0])
    equal(len(payload), demands["d2h_bytes"], "Actual output payload")
    output_sha = sha256(payload).hexdigest()
    if patch is not None:
        name = case_id(("baseline", policy, f, fmt, memory, width))
        anchor = read(RAW / "exp019-phase5/development-v2" / patch / (name + ".json"))
        equal(hashes, anchor["hashes"], "Phase 5 full CSR")
        equal(output_sha, anchor["output_sha256"], "Phase 5 wire")
    stats = getattr(kernel, "stats", {})
    return dict(policy=policy, f=f, width=width, memory=memory, format=fmt,
                patch=patch, force=force, output_sha256=output_sha, stats=stats,
                sram_peak=result["peak"]["total"], demand=demands,
                **reconcile(kernel.address_audit, result, demands, stats))


def run_real(root, out, spec):
    patch, *case = spec
    name = "-".join(map(str, spec))
    prepared = prepare_patch(root, patch)
    verify_prepared(prepared, read(PRIOR / "phase2b/input-fingerprints.json")[patch])
    save(out / (name + ".json"), audit_case(prepared, *case, patch=patch))
    print(name, "PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(RAW.resolve() / "exp019-phase6a"):
        parser.error("Write checkpoints under results/tmp/exp019-phase6a")
    args.output.mkdir(parents=True, exist_ok=True)
    synthetic = [audit_case(fixture(), policy, f, "C3", "M1", width, force=True)
                 for policy in ("A", "B", "C") for f, width in ((18, 4), (23, 5), (23, 8))]
    save(args.output / "fixtures.json", synthetic)
    with ProcessPoolExecutor(max_workers=3) as pool:
        for task in [pool.submit(run_real, args.data_root, args.output, spec) for spec in AUDITS]:
            task.result()


if __name__ == "__main__":
    main()
