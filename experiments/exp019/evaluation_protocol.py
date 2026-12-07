"""Frozen matrix, reservations, execution adapters and read-only seal checks."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from experiments.exp010.validation import fingerprint

from .integrated_kernel import capacity
from .interface_kernel import CONTROL, ENTRY_BYTES, SLOT_BYTES, partition
from .phase5 import REPO, patch_inputs, read


POLICIES = {
    "A": dict(execution_group="baseline", lookup="none", row_entries=0, decoder="AC"),
    "B": dict(execution_group="B", lookup="dirty-32", row_entries=0, decoder="B-packed-sort"),
    "C": dict(execution_group="C", lookup="dirty-32", row_entries=819, decoder="AC"),
}


def reservations():
    for policy in POLICIES:
        for memory in ("M0", "M1"):
            base = capacity(memory)
            if policy == "A":
                cap = base
                detail = dict(lookup=0, bitmap=0, slots=0, slot_bytes=0, row=0, unused=0, added_control=0)
            else:
                detail = dict(lookup=18085 * 2, bitmap=80, slot_bytes=SLOT_BYTES,
                              row=POLICIES[policy]["row_entries"] * ENTRY_BYTES, added_control=CONTROL)
                available = base.accumulator - sum(detail[k] for k in ("lookup", "bitmap", "row", "added_control"))
                detail["slots"], detail["unused"] = divmod(available, SLOT_BYTES)
                cap, _ = partition(memory, policy, 18085, slots_override=detail["slots"],
                                   row_override=POLICIES[policy]["row_entries"])
            if cap.reserve + cap.cache + cap.accumulator != 65536:
                raise ValueError("Invalid frozen allocation")
            yield dict(interface=policy, memory=memory, **asdict(cap), reserve=cap.reserve,
                       historical_reserve=base.reserve, **detail)


def matrix(patches, scenarios):
    for patch in patches:
        for role, widths, formats in (
            ("primary", ((18, 4), (23, 8)), (("B0", "M0"), ("C3", "M1"))),
            ("storage_sensitivity", ((23, 5),), (("B0", "M0"), ("C3", "M1"))),
            ("partition_control", ((18, 4), (23, 8), (23, 5)), (("B0", "M1"),)),
        ):
            for policy, variant in POLICIES.items():
                for fraction, width in widths:
                    for fmt, memory in formats:
                        yield dict(patch=patch, cohort="new architecture holdout", role=role,
                                   case_id=f"{patch}-{policy}-F{fraction}-{fmt}-{memory}-{width}B",
                                   interface=policy, fraction=fraction, integers=11, format=fmt, route="B",
                                   memory=memory, state_width=width, **variant,
                                   host_benchmark=f"{fraction}-{fmt} and {variant['decoder']}-{fraction}-{width}",
                                   scenarios="|".join(scenarios), acceptance="all_CSR_arrays_bit_exact_and_64KiB",
                                   status="PLANNED")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_seal(folder, data_root=None):
    for name in ("evaluation-protocol", "source-manifest"):
        expected = (folder / (name + ".sha256")).read_text(encoding="ascii").split()[0]
        if digest(folder / (name + ".json")) != expected:
            raise ValueError(f"Broken seal: {name}")
    protocol = read(folder / "evaluation-protocol.json")
    pinned = read(folder / "source-manifest.json")
    if protocol["source_manifest_sha256"] != digest(folder / "source-manifest.json"):
        raise ValueError("Source manifest does not belong to protocol")
    for path, expected in pinned.items():
        if digest(REPO / path) != expected:
            raise ValueError(f"Source or archived evidence changed: {path}")
    for name, expected in protocol["artifact_sha256"].items():
        if digest(folder / name) != expected:
            raise ValueError(f"Frozen artifact changed: {name}")
    if data_root is not None:
        h5 = fingerprint({"h5": data_root / "input_files/filtered_feature_bc_matrix.h5"})["h5"]
        for patch, expected in protocol["input_fingerprints"].items():
            if patch_inputs(data_root, patch, h5) != expected["files"]:
                raise ValueError(f"Input changed: {patch}")
    return protocol


def runtime_case(row):
    """Adapt role-labeled matrix row to the proven Phase 5 runner contract."""
    return (row["execution_group"], row["interface"], row["fraction"], row["format"],
            row["memory"], row["state_width"])
