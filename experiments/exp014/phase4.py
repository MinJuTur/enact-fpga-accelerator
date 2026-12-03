"""Development comparison with actual packets, value baselines and trace repricing."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Profile
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, independent_csr, input_signatures, patch_inputs, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from . import compressed as codec, wire
from .phase3 import PHASE2_NAMES, ROOT, equal_packet
from .phase4_models import IO_LIVE_BOUND, ledger_and_trace, partition, priced_x

FORMATS = ("B0", "C1", "C3", "C7")
PATCHES = ("patch_3_2", "patch_3_5", "patch_5_5", "patch_1_2")
BUDGETS = (64, 512)
REPEATS = 3
HISTORY = ROOT/"results/exp013/reproducibility"
PREVIOUS = ROOT/"results/exp014"


def json_read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def csv_read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_output(out, filename, data):
    with (out/filename).open("x", newline="", encoding="utf-8") as f:
        if filename.endswith(".csv"):
            writer = csv.DictWriter(f, fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
        else:
            json.dump(data, f, indent=2)
            f.write("\n")


def archived_condition(row, signatures, validation):
    path = ROOT/row["source"]
    if path.is_file():
        contents = path.read_bytes()
    else:
        evidence = json_read(HISTORY/"evidence-manifest.json")
        item = evidence["files"][row["source"]]
        with ZipFile(HISTORY/"evidence.zip") as z:
            contents = z.read(item["member"])
    if sha256(contents).hexdigest() != row["sha256"]:
        raise ValueError("Archived value result has changed")
    archive = json.loads(contents)
    observed = archive["result"]["input"]
    for key, value in signatures.items():
        matched = (all(observed[key][k] == v for k,v in value.items()) if key == "schedule_sha256"
                   else observed[key] == value)
        if not matched:
            raise ValueError(f"Archived value input drift: {key}")
    if archive["validation"] != validation:
        raise ValueError("Archived CSR validation differs from fresh oracle")
    if archive["result"]["kernel_dram_total_bytes"] != int(row["kernel_dram_b"]):
        raise ValueError("Archived ledger differs from manifest")
    return archive


def timed(profile, label, packet, name, count):
    request = codec.FORMATS[name]
    for i in range(count+1):
        number = i or "warmup"
        with profile.stage(label, f"choose_{number}"):
            selected = codec.choose(packet, request)
        with profile.stage(label, f"sections_{number}"):
            parts, sizes = codec.packet_parts(packet, selected)
        with profile.stage(label, f"join_{number}"):
            data = b"".join(parts)
        del parts
        with profile.stage(label, f"decode_{number}"):
            restored = codec.decode(data)
        if i < count:
            del data, restored
    return data, selected, sizes, restored


def boundary(patch, name, budget, memory, sizes, actual, packet_bytes, model, paired):
    result = model["result"]
    parts = result["breakdown"]
    kernel = result["kernel_dram_total_bytes"]
    base_h2d = sum(result["pcie"][k] for k in ("h2d_x", "h2d_schedule"))
    sched = sizes["header"]+sizes["edges"]+sizes["run_headers"]
    priced = parts | dict(x_payload=actual["x_payload"], x_pointer=actual["x_pointer"], schedule_control=sched)
    if name == "B0" and priced != parts:
        raise ValueError("Reference packet access repricing differs from original model")
    for route in ("A1", "A2", "B"):
        same = parts if route != "B" else priced
        total = sum(same.values())
        a2 = route == "A2"
        yield dict(patch=patch, budget_kib=budget, memory=memory, format=name, route=route,
                   evidence=model["evidence"] if route != "B" else "actual_packet_and_observed_trace_repriced",
                   h2d_bytes=packet_bytes, preload_bytes=packet_bytes if route=="B" else base_h2d,
                   staging_write_bytes=packet_bytes if a2 else 0, staging_read_bytes=packet_bytes if a2 else 0,
                   ingress_dram_bytes=(packet_bytes if route=="B" else base_h2d)+2*packet_bytes*a2,
                   staged_input_peak_bytes=packet_bytes+base_h2d if a2 else packet_bytes if route=="B" else base_h2d,
                   d2h_bytes=result["pcie"]["d2h"], readback_bytes=result["dma_dram"]["dma_readback"],
                   baseline_M0_kernel=paired, same_partition_B0_kernel=kernel,
                   kernel_bytes=total, partition_gain_bytes=paired-kernel, format_gain_bytes=kernel-total,
                   total_gain_bytes=paired-total, kernel_gain_pct=100*(paired-total)/paired,
                   **same, map_lookup_bytes=actual["map_bytes"], kernel_including_map_sensitivity=total+actual["map_bytes"],
                   cache_bytes=result["capacity"]["cache"], accumulator_bytes=result["capacity"]["accumulator"],
                   control_bytes=result["capacity"]["control"], reserve_bytes=budget*1024-result["capacity"]["cache"]-result["capacity"]["accumulator"],
                   peak_accumulator=result["peak"]["accumulator"], peak_total_baseline=result["peak"]["total"],
                   capacity_checks=result["capacity_checks"], cache_trace_sha256=model["trace_sha256"])


def run_patch(data_root, out, patch, profile, metadata):
    out.mkdir(parents=True, exist_ok=False)
    prior = json_read(PREVIOUS/"phase2/workload-details.json")["patches"][patch]
    phase3 = {(r["patch"],r["precision"],r["format"]):r for r in csv_read(PREVIOUS/"phase3/packets.csv")}
    estimated = json_read(PREVIOUS/"phase2/cache-replay.json")["patches"][patch]
    predictions = {(r["precision"],r["format"]):int(r["candidate_bytes"])
                   for r in csv_read(PREVIOUS/"phase2/candidates.csv") if r["patch"]==patch and r["alignment"]=="packed"}
    archives = {int(r["budget_kib"]):r for r in csv_read(ROOT/"results/exp013/final/condition-manifest.csv")
                if r["patch"]==patch and r["policy"]=="cell_cached" and r["arithmetic"]=="value"}
    row = {}
    with profile.stage(patch, "input_fingerprint"):
        fingerprints = patch_inputs(data_root, patch)
    with profile.stage(patch, "load_assignment_c"):
        scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root, patch=patch))
        work = scopes["all"]
    with profile.stage(patch, "schedule"):
        order = schedule(work, xy=xy, mode="cell_cached")
    with profile.stage(patch, "source_audit"):
        signatures = input_signatures(work, order)
        exp011 = compare_exp011(work, patch, "all", signatures)
        row = dict(fingerprints=fingerprints, signatures=signatures, exp011=exp011)
        if any(prior[k] != v for k,v in row.items()):
            raise ValueError("EXP-011 or Phase 2 input evidence differs")
        if work.counts.shape[1] != 18085:
            raise ValueError("Full feature dimension changed")
    with profile.stage(patch, "linked_x"):
        x = wire.prepare_x(work)
    with profile.stage(patch, "independent_F18_oracle"):
        reference = independent_csr(work, order, "F18", "value")
    cfg = baseline_config(partition(64, "M0"), "value")
    checks, packets, stored = {}, [], {}
    for f in (18, 23):
        key = f"{patch}/F{f}"
        with profile.stage(key, "quantization"):
            edges = wire.prepare_edges(work, order, f)
        packet = wire.Packet(f, work.counts.shape[0], work.cell_count, work.counts.shape[1], *x, edges)
        with profile.stage(key, "common_validation"):
            wire.validate(packet)
        for name in codec.FORMATS:
            label = f"{key}/{name}"
            count = REPEATS if f==18 and name in FORMATS else 0
            data, selected, sizes, decoded = timed(profile, label, packet, name, count)
            with profile.stage(label, "source_audit_hash"):
                if not equal_packet(packet, decoded):
                    raise ValueError(f"Decoded content changed: {label}")
                active = wire.audit(work, order, decoded)
                h = sha256(data).hexdigest()
                previous = phase3.get((patch, f"F{f}", name))
                if previous and (h != previous["packet_sha256"] or active != int(previous["active_contributions"])):
                    raise ValueError("Phase 3 packet changed")
                oracle_active = prior["modes"][str(f)]["measured"]["active"]
                expected = predictions[f"F{f}", PHASE2_NAMES[name]]
                if active != oracle_active or len(data) != sum(sizes.values()) or len(data) != expected:
                    raise ValueError("Packet bytes or contribution count disagrees with Phase 2")
            if f == 18 and name in ("B0", "C7"):
                with profile.stage(label, "decoded_csr"):
                    actual = wire.decoded_csr(decoded)
                    check = validate_csr(work, order, cfg, actual, reference=reference)
                    del actual
                if not check["passed"] or active != check["reference_statistics"]["active_contributions"]:
                    raise ValueError("Decoded CSR differs from independent oracle")
                checks[name] = check
            raw = codec.storage(data)
            sections = tuple(b-a for a,b in zip(raw.section_offsets, raw.section_offsets[1:]))
            if f == 18 and name in FORMATS:
                stored[name] = (raw, sizes, len(data))
            packets.append(dict(patch=patch, precision=f"F{f}", format=name, identifier=selected.identifier,
                                gene_bits=(raw.entries.dtype.itemsize-2)*8, pointer_bits=raw.pointers.dtype.itemsize*8,
                                fallback=selected!=codec.FORMATS[name], run_count=raw.run_count,
                                round_trip="executed_bit_exact", prior_packet_sha_matched=bool(previous),
                                csr_evidence=("executed_decoded_oracle" if f==18 and name in checks else
                                              "identical_F18_input" if f==18 else "input_only"),
                                raw_contributions=signatures["raw_contributions"], active_contributions=active,
                                packet_bytes=len(data), expected_bytes=expected, delta_bytes=len(data)-expected,
                                **sizes, packet16_padding=(-len(data))%16, packet64_padding=(-len(data))%64,
                                section16_padding=sum((-s)%16 for s in sections),
                                section64_padding=sum((-s)%64 for s in sections),
                                dma4096_storage64_padding=(-len(data))%64,
                                dma4096_blocks=(len(data)+4095)//4096,
                                section_offsets=":".join(map(str,raw.section_offsets)), sha256=h))
            print(label, len(data), "bytes, audit passed", flush=True)
            del data, raw, decoded
    ledgers, validation, traffic, alignment = {}, {}, [], []
    for budget in BUDGETS:
        record = archives.get(budget)
        archived = archived_condition(record, signatures, checks["B0"]) if record else None
        for memory in ("M0", "M1"):
            label = f"{patch}/{budget}/{memory}"
            with profile.stage(label, "value_and_access_trace"):
                model = ledger_and_trace(work, order, reference, budget, memory, archived if memory=="M0" else None)
            if model["validation"] != checks["B0"] or checks["B0"] != checks["C7"]:
                raise ValueError("Decoded and model F18 CSR differ")
            result = model["result"]
            if memory=="M0":
                paired = result["kernel_dram_total_bytes"]
                projection_difference = paired-int(estimated[str(budget)]["kernel_dram_b"])
            with profile.stage(label, "packet_access_reprice"):
                # All four formats share the original linked map; only storage widths change.
                raw_b0 = stored["B0"][0]
                base_price = priced_x(raw_b0, model["misses"])
                for name, (raw, sizes, size) in stored.items():
                    actual = base_price if name=="B0" else priced_x(raw, model["misses"], common=base_price)
                    traffic.extend(boundary(patch,name,budget,memory,sizes,actual,size,model,paired))
                    alignment.append(dict(patch=patch, budget_kib=budget, memory=memory, format=name, **actual))
            key_ = f"{budget}/{memory}"
            validation[key_] = dict(evidence=model["evidence"], trace_sha256=model["trace_sha256"],
                                    projection_difference_bytes=projection_difference if memory=="M0" else None,
                                    archive_sha256=record["sha256"] if record and memory=="M0" else None,
                                    archive_path=record["source"] if record and memory=="M0" else None,
                                    io_live_bound=IO_LIVE_BOUND, io_limit=result["capacity"]["io"],
                                    status="pass")
            ledgers[key_] = result
            print(label, model["evidence"], result["kernel_dram_total_bytes"], "bytes", flush=True)
    write_output(out,"packets.csv",packets)
    write_output(out,"traffic.csv",traffic)
    write_output(out,"alignment.csv",alignment)
    write_output(out,"validation.json",dict(inputs=row, csr=checks, model_validation=validation, ledgers=ledgers))
    write_output(out,"run.json",dict(provenance=metadata, profile=profile.rows, timing_repeats=REPEATS,
                                    timing_warmups=1, io_measured=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--patch", nargs="+", choices=PATCHES, default=PATCHES)
    args = parser.parse_args()
    if len(set(args.patch)) != len(args.patch):
        parser.error("Each patch must be unique")
    source = provenance()
    source["phase4_source_sha256"] = {p.relative_to(ROOT).as_posix():digest(p) for p in (
        *sorted(Path(__file__).parent.glob("*.py")), ROOT/"experiments/exp013/model.py",
        ROOT/"experiments/exp013/evaluation-protocol.json", ROOT/"experiments/exp013/selection.json")}
    source["command"] = ["-B", "-m", "experiments.exp014.phase4", "--data-root", "<human_colorectal>",
                         "--output", "<new-directory>", "--patch", *args.patch]
    with threadpool_limits(limits=1):
        for patch in args.patch:
            run_patch(args.data_root, args.output/patch, patch, Profile(), source)


if __name__ == "__main__":
    main()
