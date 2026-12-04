"""Single-patch synchronous service model. All public durations are nanoseconds."""

from math import isfinite
from statistics import median, pstdev

KERNEL_PARTS = ("x_payload", "x_pointer", "partial_read", "partial_write", "schedule_control",
                "address_index", "output", "output_reorder")
RATE_AXES = ("link", "dram", "issue")
CHOICES = {"dma_merge": {"streaming", "serial"}, "kernel_merge": {"overlap", "serial"},
           "unity_issue": {"shared", "independent"}}
POSITIVE = (
    "h2d_gbs", "d2h_gbs", "dram_gbs", "descriptor_bytes", "pe_lanes", "clock_mhz", "ii",
    "unity_rate_mops", "accumulate_mops", "retire_mops", "spill_mops", "emit_mops",
    "decode_edges_mops", "decode_b0_x_mops", "decode_c3_x_mops", "decode_pointer_mops",
    "decode_miss_mops", "decode_map_mops", "decode_oversize_mops", "issue_utilization",
)
NONNEGATIVE = ("dma_startup_ns", "descriptor_ns", "host_staging_ns", "fill_drain_ns")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def validate_assumptions(p):
    keys = {*POSITIVE, *NONNEGATIVE, *CHOICES, "extra_sram_bytes"}
    require(p.keys() == keys, "Missing or unexpected device parameter")
    for name in POSITIVE:
        require(positive(p[name]), f"Invalid device rate or size: {name}")
    for name in NONNEGATIVE:
        require(type(p[name]) in (int, float) and isfinite(p[name]) and p[name] >= 0,
                f"Invalid fixed device cost: {name}")
    for name in ("descriptor_bytes", "pe_lanes", "ii"):
        require(type(p[name]) is int, f"Expected integer parameter: {name}")
    for name, values in CHOICES.items():
        require(p[name] in values, f"Invalid resource policy: {name}")
    require(p["issue_utilization"] <= 1, "Issue utilization exceeds one")
    extra = p["extra_sram_bytes"]
    require(extra is None or (type(extra) is int and extra >= 0), "Invalid extra SRAM requirement")


def validate_ledger(row):
    keys = (*KERNEL_PARTS, "kernel_bytes", "raw_contributions", "active_contributions",
            "active_unity_contributions", "active_nonunity_contributions", "inactive_contributions",
            "ingress_dram_bytes", "preload_bytes", "staging_write_bytes", "staging_read_bytes",
            "h2d_bytes", "d2h_bytes", "readback_bytes")
    require(all(k in row and type(row[k]) is int and row[k] >= 0 for k in keys),
            "Missing or invalid workload ledger entry")
    require(row["kernel_bytes"] == sum(row[k] for k in KERNEL_PARTS), "Kernel breakdown mismatch")
    require(row["ingress_dram_bytes"] == sum(row[k] for k in (
        "preload_bytes", "staging_write_bytes", "staging_read_bytes")), "Ingress breakdown mismatch")
    require(row["raw_contributions"] == row["active_contributions"] + row["inactive_contributions"]
            and row["active_contributions"] == row["active_unity_contributions"]
            + row["active_nonunity_contributions"], "Contribution count mismatch")


def kernel_bytes(row, mode):
    if mode == "logical":
        return row["kernel_bytes"]
    if mode == "map":
        total = row["kernel_bytes"] + row["map_lookup_bytes"]
        require(total == row["kernel_including_map_sensitivity"], "Map ledger mismatch")
        return total
    require(mode in {"packed16", "packed64", "section16", "section64"}, "Unsupported traffic model")
    granule = int(mode[-2:])
    start, end = row["schedule_start"], row["schedule_end"]
    if mode.startswith("packed"):
        rounded = ((end + granule - 1)//granule - start//granule)*granule
    else:
        rounded = ((end-start + granule-1)//granule)*granule
    return (row["kernel_bytes"] - row["x_payload"] - row["x_pointer"]
            + row[f"x_amplified_{mode}"] + rounded - (end-start))


def dma(link_bytes, dram_bytes, link_gbs, params, scale_link=1, scale_dram=1):
    require(positive(link_gbs), "Invalid link bandwidth")
    chunk = params["descriptor_bytes"]
    n = (link_bytes + chunk - 1)//chunk
    link = link_bytes / link_gbs / scale_link
    dram = dram_bytes / params["dram_gbs"] / scale_dram
    fixed = params["dma_startup_ns"] if link_bytes or dram_bytes else 0
    staging = params["host_staging_ns"]/2 if link_bytes or dram_bytes else 0
    desc = n * params["descriptor_ns"]
    traffic = max(link, dram) if params["dma_merge"] == "streaming" else link + dram
    return dict(link_bytes=link_bytes, dram_bytes=dram_bytes, descriptors=n, link_ns=link,
                dram_ns=dram, startup_ns=fixed, descriptor_ns=desc, staging_ns=staging,
                total_ns=traffic + fixed + desc + staging)


def capacity_status(row, params):
    if row["budget_kib"] not in (64, 512):
        return "unsupported_capacity"
    limit = row["budget_kib"] * 1024
    if (row["peak_total_baseline_bytes"] + 84 > limit
            or row["peak_accumulator"] > row["accumulator_bytes"]
            or row["peak_io_bytes"] + 84 > 128):
        return "logical_capacity_exceeded"
    extra = params["extra_sram_bytes"]
    if extra is not None and row["cache_bytes"] + row["accumulator_bytes"] + row["reserve_bytes"] + extra > limit:
        return "additional_capacity_exceeded"
    # Existing allocations fill the budget; physical mapping/banking remains unknown.
    return "logical_fits_additional_resources_unverified"


def device_service(row, p, traffic="logical", scales=None):
    scales = {} if scales is None else scales
    l, d, i = (scales.get(k, 1) for k in RATE_AXES)
    ingress = dma(row["h2d_bytes"], row["ingress_dram_bytes"], p["h2d_gbs"], p, l, d)
    egress = dma(row["d2h_bytes"], row["readback_bytes"], p["d2h_gbs"], p, l, d)
    entry, pointer = (4, 4) if row["format"] == "C3" else (6, 8)
    work = dict(edges=row["edges"], x_entries=row["x_payload"]//entry,
                x_pointers=row["x_pointer"]//pointer, misses=row["cache_misses"],
                map_probes=row["map_probes"] if traffic == "map" else 0,
                oversized_edges=row["oversized_streamed_edges"],
                nonunity=row["active_nonunity_contributions"], unity=row["active_unity_contributions"],
                active=row["active_contributions"], row_retire=row["row_retire"],
                spill_reload=row["spill_events"] + row["reload_events"],
                output_entries=row["output_nnz"], output_pointers=row["cells"]+1 if row["output"] else 0)
    decoded = {k: 1000 * work[k]/p[rate] for k, rate in (
        ("edges", "decode_edges_mops"), ("x_entries", f"decode_{row['format'].lower()}_x_mops"),
        ("x_pointers", "decode_pointer_mops"), ("misses", "decode_miss_mops"),
        ("map_probes", "decode_map_mops"), ("oversized_edges", "decode_oversize_mops"))}
    pe_mops = p["pe_lanes"] * p["clock_mhz"] / p["ii"] * p["issue_utilization"]
    mult = 1000 * work["nonunity"] / pe_mops / i
    unity_rate = pe_mops if p["unity_issue"] == "shared" else p["unity_rate_mops"]
    bypass = 1000 * work["unity"] / unity_rate / i
    accumulator = 1000 * (work["active"]/p["accumulate_mops"] + work["row_retire"]/p["retire_mops"]
                          + work["spill_reload"]/p["spill_mops"])
    emit = 1000 * (work["output_entries"] + work["output_pointers"] + int(row["output"] > 0))/p["emit_mops"]
    size = kernel_bytes(row, traffic)
    services = dict(dram=size/p["dram_gbs"]/d, decode=sum(decoded.values()),
                    issue=mult + bypass if p["unity_issue"] == "shared" else max(mult, bypass),
                    accumulate=accumulator, emit=emit)
    fill = p["fill_drain_ns"] if any(services.values()) else 0
    kernel = (max(services.values()) if p["kernel_merge"] == "overlap" else sum(services.values())) + fill
    device_stages = dict(ingress=ingress["total_ns"], kernel=kernel, egress=egress["total_ns"])
    return dict(ingress=ingress, egress=egress, kernel_bytes=size, kernel_ns=kernel,
                device_ns=sum(device_stages.values()), device_stage=max(device_stages, key=device_stages.get),
                kernel_bottleneck=max(services, key=services.get), services_ns=services,
                decode_detail_ns=decoded, fill_drain_ns=fill, work=work, pe_effective_mops=pe_mops,
                multiplier_ns=mult, bypass_ns=bypass)


def conditional_threshold(row, p, budget, axis):
    require(axis in RATE_AXES, "Unknown threshold axis")
    floor = device_service(row, p, scales={axis: float("inf")})["device_ns"]
    if budget <= 0 or floor >= budget:
        return dict(scale=None, infinite_rate_floor_ns=floor,
                    status="nonpositive_host_budget" if budget <= 0 else "fixed_service_floor")
    high = 1.0
    while device_service(row, p, scales={axis: high})["device_ns"] > budget:
        high *= 2
    low = 0.0
    for _ in range(56):
        mid = (low+high)/2
        if device_service(row, p, scales={axis: mid})["device_ns"] <= budget:
            high = mid
        else:
            low = mid
    return dict(scale=high, infinite_rate_floor_ns=floor, status="conditional_tie_rate")


def statistics(values):
    return dict(n=len(values), median=median(values), min=min(values), max=max(values),
                population_sd=pstdev(values))
