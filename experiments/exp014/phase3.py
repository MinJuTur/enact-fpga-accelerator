"""Verify Phase 3 wire formats on two representative development patches."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp012.formats import Capacity
from experiments.exp012.phase4 import Profile
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, input_signatures, patch_inputs, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire
from .packed_access import replay

ROOT = Path(__file__).resolve().parents[2]
PATCHES = ("patch_3_2", "patch_3_5")
PHASE2_NAMES = dict(zip(codec.FORMATS, ("S0/X0", "X1", "X3", "X1+X3", "S1", "S2", "S3", "S3+X1+X3")))
WARMUPS = 1
REPEATS = 3


def equal_packet(a, b):
    return ((a.fraction, a.bins, a.cells, a.features) == (b.fraction, b.bins, b.cells, b.features)
            and all(np.array_equal(getattr(a, name), getattr(b, name))
                    for name in ("linked", "pointers", "entries", "edges")))


def timing(profile, label, packet, request):
    raw, chosen, sizes = codec.encode(packet, request)
    codec.decode(raw)
    for i in range(REPEATS):
        with profile.stage(label, f"choose_{i+1}"):
            checked = codec.choose(packet, request)
        with profile.stage(label, f"encode_{i+1}"):
            raw, chosen, sizes = codec.encode(packet, request)
        with profile.stage(label, f"decode_{i+1}"):
            restored = codec.decode(raw)
        if chosen != checked:
            raise ValueError("Format selection disagrees with header")
    return raw, chosen, sizes, restored


def run(data_root, output):
    previous = ROOT/"results/exp014/phase2"
    archived = json.loads((previous/"workload-details.json").read_text())["patches"]
    access_archive = json.loads((previous/"cache-replay.json").read_text())["patches"]
    phase1 = json.loads((ROOT/"results/exp014/b3-value-64.json").read_text())
    with (previous/"candidates.csv").open(newline="", encoding="utf-8") as f:
        predictions = {(r["patch"], r["precision"], r["format"]): int(r["candidate_bytes"])
                       for r in csv.DictReader(f) if r["alignment"] == "packed"}
    with (ROOT/"results/exp013/final/condition-manifest.csv").open(newline="", encoding="utf-8") as f:
        prior_reference = {(r["patch"], int(r["budget_kib"])): r
                           for r in csv.DictReader(f) if r["policy"] == "cell_cached" and r["arithmetic"] == "value"}
    profile = Profile()
    metadata = provenance()
    metadata["phase3_source_sha256"] = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    output.mkdir(parents=True, exist_ok=False)
    packet_rows, boundary_rows, inputs, access, validation = [], [], {}, {}, {}
    for patch in PATCHES:
        with profile.stage(patch, "input_fingerprint_and_load"):
            fingerprints = patch_inputs(data_root, patch)
            inputs[patch] = dict(fingerprints=fingerprints)
            source = archived[patch]
            scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root, patch=patch))
            work = scopes["all"]
        with profile.stage(patch, "schedule"):
            order = schedule(work, xy=xy, mode="cell_cached")
            signs = input_signatures(work, order)
            exp011 = compare_exp011(work, patch, "all", signs)
        if any(source[k] != v for k, v in (("fingerprints", fingerprints), ("signatures", signs), ("exp011", exp011))):
            raise ValueError("Input or B3 schedule drift from Phase 2")
        inputs[patch].update(signatures=signs, exp011=exp011)
        oracle = None
        if patch == "patch_3_2":
            with profile.stage(patch, "independent_F18_oracle"):
                oracle = independent_csr(work, order, "F18", "value")
        for fraction in (18, 23):
            mode = f"F{fraction}"
            with profile.stage(f"{patch}/{mode}", "prepare_packet"):
                packet = wire.prepare(work, order, fraction)
            base = sum(packet.sizes.values())
            for name, request in codec.FORMATS.items():
                label = f"{patch}/{mode}/{name}"
                data, selected, sizes, restored = timing(profile, label, packet, request)
                if not equal_packet(packet, restored):
                    raise ValueError(f"Decoded packet differs: {label}")
                contributions = wire.audit(work, order, restored)
                prior = source["modes"][str(fraction)]["measured"]
                data_sha = sha256(data).hexdigest()
                if name == "B0" and (data_sha != prior["sha256"] or base != prior["total_bytes"]):
                    raise ValueError("Reference wire bytes changed")
                if contributions != prior["active"]:
                    raise ValueError("Active contribution count differs from Phase 2")
                expected = predictions[patch, mode, PHASE2_NAMES[name]]
                if len(data) != sum(sizes.values()) or len(data) != expected or selected != request:
                    raise ValueError(f"Unexplained size or fallback difference: {label}")
                raw = codec.storage(data)
                offsets = raw.section_offsets
                pad = {align: sum((-(b-a))%align for a,b in zip(offsets, offsets[1:])) for align in (16,64)}
                entry_stride = raw.entries.dtype.itemsize
                pointer_stride = raw.pointers.dtype.itemsize
                packet_rows.append(dict(patch=patch, precision=mode, format=name, identifier=selected.identifier,
                                        gene_bits=(entry_stride-2)*8, pointer_bits=pointer_stride*8,
                                        run_count=raw.run_count, baseline_bytes=base, packet_bytes=len(data),
                                        phase2_bytes=expected, difference_bytes=len(data)-expected,
                                        gain_bytes=base-len(data), gain_percentage=100*(base-len(data))/base,
                                        **sizes, section16_padding=pad[16], section64_padding=pad[64],
                                        section16_bytes=len(data)+pad[16], section64_bytes=len(data)+pad[64],
                                        section_offsets=":".join(map(str,offsets)),
                                        active_contributions=contributions, packet_sha256=data_sha,
                                        round_trip="source_audit_passed"))
                if patch == "patch_3_2" and fraction == 18 and name in ("B0", "C7"):
                    cfg = baseline_config(Capacity.partition(65536, "1/4", metadata=True), "value")
                    with profile.stage(label, "decoded_csr"):
                        csr = wire.decoded_csr(restored)
                        check = validate_csr(work, order, cfg, csr, reference=oracle)
                    del csr
                    if not check["passed"] or check["sha256"] != phase1["results"][0]["validation"]["sha256"]:
                        raise ValueError("Decoded CSR differs from the oracle or Phase 1")
                    validation[label] = check
                    for budget in (64, 512):
                        with profile.stage(label, f"packet_access_{budget}"):
                            trace = replay(data, restored, budget)
                        old = access_archive[patch][str(budget)]
                        if (trace["misses"] != old["x_misses"]
                                or trace["raw_x_payload"]*6 != int(old["x_payload_b"])*entry_stride
                                or trace["raw_x_pointer"]*8 != int(old["x_pointer_b"])*pointer_stride
                                or trace["schedule_and_header_bytes"] != sizes["header"]+sizes["edges"]+sizes["run_headers"]):
                            raise ValueError("Packet-backed traffic disagrees with archived cache replay")
                        key = f"{budget}KiB/{name}"
                        access[key] = trace
                        if name == "C7":
                            original = access[f"{budget}KiB/B0"]
                            counters = ("trace_sha256", "map_probes", "cache_hits", "adjacent_hits", "evictions",
                                        "oversized_active_edges", "cache_peak", "staging_peak")
                            if any(original[k] != trace[k] for k in counters):
                                raise ValueError("Cache behavior changed")
                for budget in (64,512):
                    old = access_archive[patch][str(budget)] if fraction == 18 else None
                    for path in ("A", "B"):
                        baseline_kernel = int(old["kernel_dram_b"]) if old else None
                        x = int(old["x_payload_b"]) if old else None
                        pointer = int(old["x_pointer_b"]) if old else None
                        sched = int(old["schedule_control_b"]) if old else None
                        kernel = baseline_kernel
                        if old and path == "B":
                            x = x//6*entry_stride
                            pointer = pointer//8*pointer_stride
                            sched = sizes["header"]+sizes["edges"]+sizes["run_headers"]
                            kernel += x+pointer+sched-sum(int(old[k]) for k in (
                                "x_payload_b", "x_pointer_b", "schedule_control_b"))
                        representative = access.get(f"{budget}KiB/{name}") if patch=="patch_3_2" and fraction==18 else None
                        mapped = representative["map_read_bytes"] if representative else None
                        ref = prior_reference.get((patch,budget)) if old else None
                        boundary_rows.append(dict(patch=patch, precision=mode, format=name, budget_kib=budget,
                            path=path, h2d_bytes=len(data), preload_bytes=base if path=="A" else len(data),
                            extra_dram_if_staged_bytes=2*len(data) if path=="A" else 0,
                            staging_overlap_input_bytes=base+len(data) if path=="A" else len(data),
                            kernel_baseline_bytes=baseline_kernel, kernel_bytes=kernel,
                            kernel_gain_bytes=baseline_kernel-kernel if kernel is not None else None,
                            kernel_x_payload=x, kernel_x_pointer=pointer, kernel_schedule_control=sched,
                            optional_map_read_bytes=mapped,
                            kernel_with_sorted_map_reads=kernel+mapped if mapped is not None else None,
                            d2h_bytes=old["pcie_d2h"] if old else None,
                            readback_bytes=old["dma_dma_readback"] if old else None,
                            accumulator_peak_bytes=int(ref["peak_accumulator"]) if ref else None,
                            evidence=("packet_backed_access_replay" if representative and path=="B" else
                                      old["source"] if old else "F23_input_only")))
                print(f"{label}: {len(data):,} B, bit-exact input and size pass", flush=True)
                del data, restored, raw
        del oracle
    for filename, rows in (("packets.csv", packet_rows), ("boundaries.csv", boundary_rows)):
        with (output/filename).open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    for name, data in (("run.json", dict(provenance=metadata, inputs=inputs, profile=profile.rows,
                                        warmups=WARMUPS, repeats=REPEATS, file_io_measured=False,
                                        command=["-B", "-m", "experiments.exp014.phase3", "--data-root",
                                                 "<human_colorectal>", "--output", "<new-directory>"])),
                       ("validation.json", dict(csr=validation, packet_access=access))):
        with (output/name).open("x", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        run(args.data_root, args.output)


if __name__ == "__main__":
    main()
