"""Phase 5 conditional service scenarios and scoped physical access estimates."""
from dataclasses import replace

from experiments.exp015.async_model import Job, Policy, simulate
from experiments.exp015.model import device_service, validate_ledger

from .integrated_system import CONFIG
from .integrated_output import pad_for
from .phase5 import read


def granules(start, length, width=64):
    """Bytes covered by a nonempty interval at its real address offset."""
    if start < 0 or length < 0 or width < 1:
        raise ValueError("Invalid address interval")
    if length == 0:
        return 0
    return ((start + length - 1) // width - start // width + 1) * width


def access_estimate(record, granule):
    """Report scoped transactions with explicit coalescing assumptions.

    Off-chip bases are assumed aligned to the selected granule. Sequential
    packet/record transfers coalesce across records. Isolated state access
    estimates bound the unknown genes, without assuming a cache-line hit rate.
    """
    _, policy, fraction, _, _, width = record["case"]
    demand = record["d"]
    stats = record.get("stats", {})
    count = demand["output_nnz"] if policy == "B" else 0
    stride = 8 + width
    # Offsets repeat every granule records, even for the non-dividing 13 B stride.
    cycle = [granules(64 + n * stride, stride, granule) for n in range(granule)]
    blocks, tail = divmod(count, granule)
    point = stats.get("spills", 0) + 2 * stats.get("reloads", 0)
    min_state = granules(0, width, granule)
    max_state = max(granules(gene * width, width, granule) for gene in range(granule))
    last_bytes = 64 + (demand["active_contributions"] + 7) // 8 if policy != "A" else 0
    fallback = stats.get("row_spill_cells", 0)
    dense_scan = fallback * granules(0, 18085 * width, granule)
    pointers = 8 * (demand["cells"] + 1)
    indices = 4 * demand["output_nnz"]
    padding = pad_for(fraction, width, demand["output_nnz"])
    csr_sections = (granules(0, 64, granule) + granules(64, pointers, granule)
                    + granules(64 + pointers, indices, granule)
                    + granules(64 + pointers + indices, padding + width * demand["output_nnz"], granule))
    return dict(assumed_granule=granule,
                contiguous_h2d=granules(0, demand["h2d_bytes"], granule),
                independent_h2d_regions=(granules(0, demand["h2d_bytes"] - last_bytes, granule)
                                         + granules(0, last_bytes, granule)),
                contiguous_d2h=granules(0, demand["d2h_bytes"], granule),
                device_output_coalesced=granules(0, demand["output"], granule),
                csr_output_sections_isolated=csr_sections if policy != "B" else None,
                sideband_coalesced=granules(0, last_bytes, granule),
                b_output_record_isolated=(
                    granules(0, 64, granule) + blocks * sum(cycle) + sum(cycle[:tail]) if policy == "B" else None),
                key_state_isolated_min=point * min_state if policy != "A" else None,
                key_state_isolated_max=point * max_state if policy != "A" else None,
                c_fallback_aligned_scan=dense_scan if policy == "C" else None,
                c_fallback_aligned_init=dense_scan if policy == "C" else None,
                whole_kernel_physical=None,
                scope="aligned contiguous DMA and B record stream; input X when replayed; key-state bounds")


def operating_host(record, benchmark, boundary):
    group, policy, f, fmt, _, width = record["case"]
    if benchmark is None:
        return record["prep_ns"], record["post_ns"], "single_checkpoint" if boundary == "prepared" else "unavailable"
    agg = benchmark["encoder"][f"{f}-{fmt}"]
    prep = agg["packet"]["median_ns"]
    if policy != "A":
        prep += agg["last"]["median_ns"]
    if boundary == "raw":
        prep += benchmark["raw_prepare"]["median_ns"]
    decoder = "B-packed-sort" if group == "B" else "B" if policy == "B" else "AC"
    return prep, benchmark["decoder"][f"{decoder}-{f}-{width}"]["median_ns"], "serial_medians"


def job(record, scenario, host, params):
    pcie, dram, lookup_rate, f23_rate, row_rate = scenario
    _, policy, fraction, _, _, width = record["case"]
    row = record["d"].copy()
    validate_ledger(row)
    row["kernel_including_map_sensitivity"] = row["kernel_bytes"] + row["map_lookup_bytes"]
    if policy == "B":
        row["cells"] = -1
    p = params | {"h2d_gbs": pcie, "d2h_gbs": pcie, "dram_gbs": dram}
    if fraction == 23:
        p["clock_mhz"] *= f23_rate
        p["accumulate_mops"] *= f23_rate
        p["unity_rate_mops"] *= f23_rate
    svc = device_service(row, p, "map")
    stats = record.get("stats", {})
    lookup_ops = sum(stats.get(k, 0) for k in ("lookup_reads", "lookup_writes", "slot_state_reads",
                                              "slot_state_writes", "free_ops", "fifo_ops"))
    lookup_bytes = sum(stats.get(k, 0) for k in ("lookup_reset_bytes", "bitmap_reads", "bitmap_writes"))
    # Match the Phase 4 nominal increment and vary the uncalibrated controls explicitly.
    last_ops = row["active_contributions"] if policy != "A" else 0
    row_work = (stats.get("row_read", 0) + stats.get("row_write", 0)) / 8 + stats.get("sort_work", 0)
    increment = last_ops + (lookup_ops + lookup_bytes / 8) / lookup_rate + row_work / row_rate
    ing, eg = svc["ingress"], svc["egress"]
    durations = (host[0], ing["staging_ns"], ing["total_ns"] - ing["staging_ns"],
                 svc["kernel_ns"] + increment, eg["staging_ns"], eg["total_ns"] - eg["staging_ns"], host[1])
    result = Job(record["patch"], durations, row["h2d_bytes"], row["d2h_bytes"],
                 record["bounded_peak"], 65536, row["active_contributions"], row["output_nnz"],
                 ing["link_ns"], eg["link_ns"], ing["dram_ns"], svc["services_ns"]["dram"],
                 eg["dram_ns"], f"{policy}/F{fraction}/{width}B")
    return result, svc


def sequence(records, scenario, benchmarks, boundary, *, extra_ns_per_output=0):
    params = {k: v["value"] for k, v in read(CONFIG)["scenarios"]["nominal"].items()}
    jobs = []
    host_sources = []
    for record in records:
        host = operating_host(record, benchmarks.get(record["patch"]), boundary)
        if host[2] == "unavailable":
            return None
        host_sources.append(host[2])
        stage = job(record, scenario, host, params)[0]
        if extra_ns_per_output:
            durations = list(stage.durations)
            durations[3] += extra_ns_per_output * stage.nnz
            stage = replace(stage, durations=tuple(durations))
        jobs.append(stage)
    combined = shared_timeline(jobs)
    names = ("prep", "ingress_stage", "h2d", "kernel", "egress_stage", "d2h", "post")
    components = {name + "_ns": sum(j.durations[i] for j in jobs) for i, name in enumerate(names)}
    util = {k: v / combined["makespan_ns"] for k, v in combined["locks_ns"].items()}
    return dict(makespan_ns=combined["makespan_ns"], first_ns=combined["first_ns"],
                patches_per_s=len(jobs) * 1e9 / combined["makespan_ns"], **components,
                utilization=util, bottleneck=max(util, key=util.get),
                host_evidence="serial_medians" if set(host_sources) == {"serial_medians"} else "checkpoint_diagnostic")


def shared_timeline(jobs):
    cap = max(j.input_bytes for j in jobs) + max(j.output_bytes for j in jobs)
    return simulate(jobs, Policy("shared", 1, cap, cap, 65536, False, True))


def deterministic_timeline(record, scenario):
    params = {k: v["value"] for k, v in read(CONFIG)["scenarios"]["nominal"].items()}
    return shared_timeline([job(record, scenario, (0, 0), params)[0]])


def bandwidth_crossings(first, second, benchmarks, nominal, axis):
    """Find sign-changing prepared-input makespan brackets on a fixed grid."""
    grid = (1, 2, 4, 8, 16, 32)
    margins = []
    for rate in grid:
        scenario = list(nominal)
        scenario[axis] = rate
        a = sequence(first, scenario, benchmarks, "prepared")["makespan_ns"]
        b = sequence(second, scenario, benchmarks, "prepared")["makespan_ns"]
        margins.append(a - b)
    result = []
    for j, (a, b) in enumerate(zip(margins[:-1], margins[1:])):
        if a * b < 0:
            result.append((grid[j], grid[j + 1]))
    result.extend((grid[j], grid[j]) for j, margin in enumerate(margins) if margin == 0)
    return dict(sampled_GBps=grid, first_minus_second_ns=margins, tie_GBps_brackets=result)


def packing_break_even(packed, aligned, benchmarks, nominal):
    """Equivalent sequential 5 B kernel penalty per output under nominal rates."""
    target = sequence(aligned, nominal, benchmarks, "prepared")["makespan_ns"]
    packed_base = sequence(packed, nominal, benchmarks, "prepared")["makespan_ns"]
    if packed_base >= target:
        return dict(status="packed_not_faster_at_zero_penalty", five_minus_eight_ns=packed_base - target,
                    tie_extra_ns_per_output=None)
    low, high = 0.0, 1.0
    while sequence(packed, nominal, benchmarks, "prepared", extra_ns_per_output=high)["makespan_ns"] < target:
        high *= 2
    for _ in range(28):
        middle = (low + high) / 2
        if sequence(packed, nominal, benchmarks, "prepared", extra_ns_per_output=middle)["makespan_ns"] < target:
            low = middle
        else:
            high = middle
    return dict(status="conditional_tie", five_minus_eight_ns=packed_base - target,
                tie_extra_ns_per_output=high)
