"""Measure serial Host stages and the same-environment SciPy CPU baseline."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns

import numpy as np
import psutil

from experiments.exp012.validation import independent_csr
from experiments.exp014 import compressed, wire as wire_schema
from experiments.exp014.phase4_models import TracedB3, priced_x
from experiments.exp015.host import aggregate_cpu, prepare_patch

from .architecture_variants import canonical_packed_order
from .cost_model import granules
from .integrated_host import encode
from .integrated_kernel import CellKernel
from .integrated_output import pack, unpack
from .interface_output import HEADER, MAGIC, canonical
from .key_last import Reader, prepare
from .phase1b import THREADS
from .phase3 import validate
from .phase5 import PROTOCOL, read, save


def repetitions(call, warmups, repeats):
    for _ in range(warmups):
        call()
    times = []
    for _ in range(repeats):
        start = perf_counter_ns()
        output = call()
        times.append(perf_counter_ns() - start)
    return output, summarize_times(times)


def summarize_times(times):
    return {"times_ns": times, "median_ns": median(times), "min_ns": min(times), "max_ns": max(times)}


def raw_boundaries(root, patch, warmups, repeats):
    prepare_ns, cpu_ns = [], []
    for i in range(warmups + repeats):
        start = perf_counter_ns()
        prepared = prepare_patch(root, patch)
        loaded = perf_counter_ns()
        aggregate_cpu(prepared)
        done = perf_counter_ns()
        if i >= warmups:
            prepare_ns.append(loaded - start)
            cpu_ns.append(done - start)
    return prepared, summarize_times(prepare_ns), summarize_times(cpu_ns)


def resized_keys(data, shape, fraction, width):
    magic, previous_f, old_width, cells, genes, n = HEADER.unpack_from(data)
    if (magic, previous_f, cells, genes) != (MAGIC, fraction, *shape) or width < old_width:
        raise ValueError("Cannot widen key stream")
    old = np.frombuffer(data, dtype=np.uint8, offset=64).reshape(n, 8 + old_width)
    resized = np.zeros((n, 8 + width), np.uint8)
    resized[:, :8 + old_width] = old
    return HEADER.pack(MAGIC, fraction, width, *shape, n) + resized.tobytes()


def packet_access(wire, f, width, memory, expected=None):
    cache = CellKernel(wire, f, width, memory)
    for bin_id, word in zip(cache.work.bins, cache.work.weights, strict=True):
        bin_id = int(bin_id)
        active = cache.layout.encode(word).active
        TracedB3.input_row(cache, bin_id, int(cache.lengths[bin_id]), active)
    trace = cache.access_hash.hexdigest()
    priced = priced_x(cache.raw, cache.misses)
    if expected:
        if trace != expected["cache_sha256"]:
            raise ValueError("Physical X replay differs from baseline cache trace")
        for key in ("x_payload", "x_pointer", "map_probes"):
            if priced[key] != expected["d"][key]:
                raise ValueError(f"Physical X replay differs in {key}")
    schedule_start, schedule_end = cache.raw.section_offsets[-2:]
    return priced | {"cache_sha256": trace,
                     "schedule_packed64": granules(schedule_start, schedule_end - schedule_start),
                     "map_isolated64": priced["map_probes"] * 64}


def benchmark_key_payload(data, sideband, oracle, fraction, width):
    """Rebuild deterministic benchmark input and verify it via checkpoint SHA."""
    raw = compressed.storage(data)
    edges = np.frombuffer(raw.schedule_bytes, wire_schema.EDGE, count=raw.edge_count)
    words = edges["word"]
    active = np.flatnonzero((words & 0xffffff != 0) | (words & (3 << 24) != 0))
    mapped = np.searchsorted(raw.linked, edges["bin"][active])
    ends = np.cumsum(np.diff(raw.pointers.astype(np.int64))[mapped])
    reader = Reader(sideband)
    last = np.flatnonzero(np.unpackbits(np.frombuffer(reader.body, np.uint8),
                                       count=reader.size, bitorder="little"))
    if len(last) != reader.keys or reader.size != (int(ends[-1]) if len(ends) else 0):
        raise ValueError("Benchmark last stream disagrees with its packet")
    source_edge = np.searchsorted(ends, last, side="right")
    begin = np.r_[0, ends[:-1]]
    positions = raw.pointers[mapped[source_edge]].astype(np.int64) + last - begin[source_edge]
    cells = edges["cell"][active[source_edge]]
    genes = raw.entries["gene"][positions]
    keys = cells.astype(np.int64) * raw.features + genes
    canonical_keys = np.repeat(np.arange(raw.cells), np.diff(oracle["indptr"])) * raw.features + oracle["indices"]
    order = np.searchsorted(canonical_keys, keys)
    if len(order) != len(canonical_keys) or np.any(order >= len(canonical_keys)):
        raise ValueError("Benchmark key stream coverage mismatch")
    if not np.array_equal(canonical_keys[order], keys):
        raise ValueError("Benchmark key coordinate mismatch")
    words = (np.asarray(oracle["values"], np.uint64)[order]
             | (np.asarray(oracle["overflow"], np.uint64)[order] << (fraction + 11)))
    records = np.empty(len(last), dtype=[("cell", "<u4"), ("gene", "<u4"), ("value", "u1", (width,))])
    records["cell"] = cells
    records["gene"] = genes
    records["value"] = words.astype("<u8", copy=False).view(np.uint8).reshape(-1, 8)[:, :width]
    cell_last = np.empty(raw.cells, dtype=np.int64)
    boundaries = np.flatnonzero(edges["word"] & (4 << 24))
    cell_last[edges["cell"][boundaries]] = boundaries
    lead = cell_last[cells] - active[source_edge]
    stats = dict(early=int(np.count_nonzero(lead > 0)), lead_edges=int(lead.sum()), completed=len(last))
    return HEADER.pack(MAGIC, fraction, width, raw.cells, raw.features, len(last)) + records.tobytes(), stats


def measure_patch(root, patch, output, raw):
    cfg = read(PROTOCOL)
    raw_counts = cfg["raw_warmups"], cfg["raw_repeats"]
    prepared_counts = cfg["prepared_warmups"], cfg["prepared_repeats"]
    start = perf_counter_ns()
    data, load, cpu_raw = raw_boundaries(root, patch, *raw_counts)
    _, cpu = repetitions(lambda: aggregate_cpu(data), *prepared_counts)
    shape = data.work.cell_count, data.work.counts.shape[1]
    encoders = {}
    decoders = {}
    rows = {}
    physical = {}
    key_lifecycle = {}
    for f in (18, 23):
        for fmt, _ in cfg["baseline_formats"]:
            encoded, timing = repetitions(lambda: encode(data, f, fmt), *prepared_counts)
            wire, order, _, _ = encoded
            for _ in range(prepared_counts[0]):
                prepare(wire)
            last_times = []
            for _ in range(prepared_counts[1]):
                sideband, metadata = prepare(wire)
                last_times.append(metadata["prepare_ns"])
            last = summarize_times(last_times)
            encoders[f"{f}-{fmt}"] = {"packet": timing, "last": last}
            primary_width = 4 if f == 18 else 5
            for memory in (("M0", "M1") if fmt == "B0" else ("M1",)):
                group = "control" if (fmt, memory) == ("B0", "M1") else "baseline"
                path = raw / patch / f"{group}-A-F{f}-{fmt}-{memory}-{primary_width}B.json" if raw else None
                expected = read(path) if path and path.exists() else None
                if expected and "cache_sha256" not in expected:
                    expected = None
                physical[f"{f}-{fmt}-{memory}"] = packet_access(wire, f, primary_width, memory, expected)
            if fmt == "B0":
                base_width = 4 if f == 18 else 5
                oracle = independent_csr(data.work, order, f"F{f}", "value")[0]
                keys, key_lifecycle[f] = benchmark_key_payload(wire, sideband, oracle, f, base_width)
                sizes = np.diff(oracle["indptr"])
                rows[f] = dict(max=int(sizes.max(initial=0)),
                               p50=float(np.quantile(sizes, 0.5)), p95=float(np.quantile(sizes, 0.95)),
                               exceeds_819=int(np.count_nonzero(sizes > 819)),
                               exceeds_896=int(np.count_nonzero(sizes > 896)))
        for fraction, width in cfg["precision_width"]:
            if f != fraction:
                continue
            out_keys = keys if width == base_width else resized_keys(keys, shape, f, width)
            if raw:
                for policy, payload in (("A", pack(oracle, shape, f, width)), ("B", out_keys)):
                    path = raw / patch / f"baseline-{policy}-F{f}-B0-M0-{width}B.json"
                    if path.exists() and read(path)["output_sha256"] != sha256(payload).hexdigest():
                        raise ValueError(f"Benchmark payload differs from checkpoint {path.name}")
            csr, pack_timing = repetitions(lambda: pack(oracle, shape, f, width), *prepared_counts)
            decoders[f"AC-pack-diagnostic-{f}-{width}"] = pack_timing | {"temporary_array_bytes": None}
            for name, restore in (
                ("AC", lambda: (unpack(csr, shape, f, width), None)),
                ("B", lambda: canonical(out_keys, shape, f, width)),
                ("B-packed-sort", lambda: canonical_packed_order(out_keys, shape, f, width)),
            ):
                (result, tmp), timing = repetitions(restore, *prepared_counts)
                validate(result, oracle)
                decoders[f"{name}-{f}-{width}"] = timing | {"temporary_array_bytes": tmp}
    save(output / f"{patch}.json", dict(patch=patch, raw_prepare=load, cpu_prepared=cpu, cpu_raw=cpu_raw,
                                         encoder=encoders, decoder=decoders, row_distribution=rows,
                                         physical=physical, key_lifecycle=key_lifecycle, wall_ns=perf_counter_ns() - start,
                                         process_peak_wset=psutil.Process().memory_info().peak_wset))
    print(patch, "Host and CPU repetitions complete", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--main", type=Path)
    args = parser.parse_args()
    if platform.python_version() != "3.11.9" or any(os.getenv(k) != "1" for k in THREADS):
        parser.error("Use Python 3.11.9 and set all three BLAS variables to 1")
    args.output.mkdir(parents=True, exist_ok=True)
    for patch in read(PROTOCOL)["patches"]:
        if (args.output / f"{patch}.json").exists():
            continue
        measure_patch(args.data_root, patch, args.output, args.main)


if __name__ == "__main__":
    main()
