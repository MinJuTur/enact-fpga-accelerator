"""Frozen held-out correctness and Host measurements using the Phase 2C paths."""

from dataclasses import replace
from hashlib import sha256
from statistics import median
from time import perf_counter_ns

import numpy as np
import psutil
from threadpoolctl import threadpool_limits

from experiments.exp010.assignment import stage
from experiments.exp010.validation import differences
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, independent_csr, patch_inputs, validate_csr
from experiments.exp012.workload import schedule
from experiments.exp013.model import baseline_config
from experiments.exp014 import compressed, wire
from experiments.exp014.phase3 import equal_packet
from experiments.exp014.phase4_models import partition

from .benchmark import cpu_hash
from .host import prepare_patch
from .model import require
from .model_inputs import EXP14, CSR_FIELDS, digest, indexed, read_csv, read_json, typed
from .optimized_host import prepare_edges_vectorized
from .output_wire import pack_output, unpack_output
from .phase2c import CPU, FPGA, FORMATS, cpu_path, fpga_path, measure_group, packet_evidence, verify_output
from .phase2c_finalize import audit_rows
from .phase3 import write_json, write_table
from .prepared_benchmark import prepared_signature


def evidence(patch):
    published = read_json(EXP14 / "phase5/validation.json")[patch]
    packets = indexed([typed(r) for r in read_csv(EXP14 / "phase5/packets.csv")
                       if r["patch"] == patch and r["precision"] == "F18" and r["format"] in FORMATS],
                      "format")
    ledger = [typed(r) for r in read_csv(EXP14 / "final/system-inputs.csv")
              if r["patch"] == patch and r["route"] == "B" and
              (r["format"], r["memory"]) in (("B0", "M0"), ("B0", "M1"), ("C3", "M1"))]
    require(len(ledger) == 6 and all(r["split"] == "held_out" for r in ledger), "Held-out ledger missing")
    return published, packets, ledger


def validate(data_root, patch):
    previous, packets, ledger = evidence(patch)
    fingerprints = patch_inputs(data_root, patch)
    require(fingerprints["sha256"] == previous["inputs"]["fingerprints"]["sha256"], "Input bytes changed")
    prepared = prepare_patch(data_root, patch)
    work = prepared.work
    order = schedule(work, xy=prepared.xy, mode="cell_cached")
    signature = prepared_signature(prepared, order)
    require(signature["input"] == previous["inputs"]["signatures"], "Input ordinals, topology or schedule changed")
    cpu = cpu_path(prepared, CPU[0])
    proof_cpu = cpu_hash(cpu)
    require(proof_cpu == cpu_hash(cpu_path(prepared, CPU[1])), "CPU candidate differs")
    metrics = compare_exp011(work, patch, "all", signature["input"])
    require(cpu.nnz == metrics["expected_float64_output_nnz"], "CPU nnz differs from EXP-011")
    scalar = wire.prepare(work, order, 18)
    vector = replace(scalar, edges=prepare_edges_vectorized(work, order, 18))
    require(vector.edges.tobytes() == scalar.edges.tobytes(), "Scalar/vector edges differ")
    oracle = independent_csr(work, order, "F18", "value")
    packet_proofs, csr_proofs = {}, {}
    shape = cpu.shape
    for name in FORMATS:
        raw, selected, _ = compressed.encode(vector, compressed.FORMATS[name])
        require(raw == compressed.encode(scalar, compressed.FORMATS[name])[0], "Scalar/vector wire differs")
        packet_proofs[name] = packet_evidence(raw, name, selected, packets[name,])
        decoded = compressed.decode(raw)
        require(equal_packet(vector, decoded), "Packet round trip differs")
        active = wire.audit(work, order, decoded)
        result = wire.decoded_csr(decoded)
        check = validate_csr(work, order, baseline_config(partition(64, "M1"), "value"),
                             result, reference=oracle)
        hashes = check["sha256"]
        require(check["passed"] and active == check["reference_statistics"]["active_contributions"]
                and hashes == previous["csr"][name]["sha256"], "Independent F18 or archived CSR differs")
        fixture = pack_output(result, shape)
        require(all(r["packet_sha256"] == packet_proofs[name]["sha256"]
                    and r["packet_bytes"] == len(raw) and r["output_csr_bytes"] == len(fixture)
                    and r["active_contributions"] == active
                    and all(r[f"csr_{k}_sha256"] == hashes[k] for k in CSR_FIELDS)
                    for r in ledger if r["format"] == name), "Wire and system ledger differ")
        csr_proofs[name] = check
        packet_proofs[name].update(active=active, round_trip=True, scalar_byte_equal=True, independent_wire=True)
    matrix, overflow = unpack_output(fixture, shape, {})
    verify_output((matrix, overflow), csr_proofs["C3"]["sha256"])
    support = cpu.sign().multiply(matrix.sign()).nnz
    require(prepared_signature(prepared, order) == signature, "Validation mutated input")
    proof = dict(patch=patch, fingerprints=fingerprints, input_signature=signature, shape=list(shape),
                 bins=work.counts.shape[0], edges=len(work.weights), cpu_nnz=cpu.nnz, cpu_hash=proof_cpu,
                 packets=packet_proofs, csr=csr_proofs, output_fixture_bytes=len(fixture),
                 output_fixture_sha256=sha256(fixture).hexdigest(), direct_f18_oracle=True,
                 fp64_difference=differences(cpu, matrix), fp64_only_support=cpu.nnz-support,
                 f18_only_support=matrix.nnz-support)
    return prepared, order, fixture, vector, proof, packets


def measure(data_root, patch, output, frozen, historic):
    output.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        env = provenance()
        require(all(env[k] == historic[k] for k in ("python", "packages", "threads", "thread_environment")),
                "Phase 2C measurement environment differs")
        prepared, order, fixture, vector, proof, packets = validate(data_root, patch)
        write_json(output / "validation.json", proof)
        print(f"PASS held-out correctness {patch}", flush=True)
        rows, stages = [], []
        process = psutil.Process()

        def fresh(name, t):
            start = perf_counter_ns()
            data = prepare_patch(data_root, patch, t)
            common = perf_counter_ns() - start
            value = cpu_path(data, CPU[0], t) if name == CPU[0] else fpga_path(data, FPGA[1], t, name)
            return data, value, common

        def check(name, value):
            if name in CPU:
                require(cpu_hash(value) == proof["cpu_hash"], "Measured CPU CSR differs")
            elif name == "post":
                verify_output(value, proof["csr"]["C3"]["sha256"])
            else:
                packet_evidence(value.data, name, value.selected, packets[name,])

        paths = {name: lambda t, name=name: cpu_path(prepared, name, t) for name in CPU}
        paths.update({name: lambda t, name=name: fpga_path(prepared, FPGA[1], t, name) for name in FORMATS})
        paths["post"] = lambda t: unpack_output(fixture, tuple(proof["shape"]), t)
        names = (*CPU, *FORMATS)
        measure_group("prepared", 6, names, paths, check, rows, stages, process, rotate=True)
        require(prepared_signature(prepared, order) == proof["input_signature"], "Prepared input mutated")

        def encoder(name, t):
            with stage(t, "packet_encode"):
                return compressed.encode(vector, compressed.FORMATS[name])

        measure_group("encoder", 6, FORMATS, {n: lambda t, n=n: encoder(n, t) for n in FORMATS},
                      lambda n, v: packet_evidence(v[0], n, v[1], packets[n,]), rows, stages, process)
        del prepared, vector
        common_by_position = []

        def full_check(name, value):
            if name == "post":
                check(name, value)
                return
            data, result, common = value
            require(prepared_signature(data, schedule(data.work, xy=data.xy, mode="cell_cached"))
                    == proof["input_signature"], "Fresh file input signature differs")
            check(name, result)
            common_by_position.append(common)

        full = {n: lambda t, n=n: fresh(n, t) for n in (CPU[0], *FORMATS)}
        full["post"] = paths["post"]
        measure_group("original_files", 3, tuple(n for n in full if n != "post"),
                      full, full_check, rows, stages, process, rotate=True)
        common = iter(common_by_position)
        for row in rows:
            row["common_wall_ns"] = (next(common) if row["mode"] == "original_files"
                                     and row["path"] != "post" else None)
        write_table(output / "timings.csv", rows)
        write_table(output / "stages.csv", stages)
        audit_rows(output)
        write_json(output / "manifest.json", dict(patch=patch, env=env, frozen_sha256=digest(frozen),
                   cache="Unflushed OS cache, one process per patch, one warmup per mode",
                   common="Nested wall boundary, excluded from stage sum", cpu_adapter_a="unmeasured"))
        print(f"PASS held-out Host timing {patch}", flush=True)


def load_samples(folder):
    rows = [typed(r) for r in audit_rows(folder) if r["warmup"] == "False"]
    groups = indexed(rows, "mode", "block", "path")
    require(len(rows) == 54, "Unexpected Host repeat count")
    common = median(r["common_wall_ns"] for r in rows if r["mode"] == "original_files" and r["path"] == CPU[0])
    return groups, common
