"""Measure fixed-width packets and price candidate layouts on development patches."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from experiments.exp012.phase4 import Profile
from experiments.exp012.run import provenance
from experiments.exp012.validation import compare_exp011, digest, input_signatures, patch_inputs, validate_csr
from experiments.exp012.workload import load_assignment_c, schedule
from experiments.exp013.model import baseline_config
from experiments.exp012.formats import Capacity
from .wire import audit, decode, decoded_csr, encode, prepare

ROOT = Path(__file__).resolve().parents[2]


def describe(values):
    if not len(values):
        return dict(n=0, histogram={})
    keys, freq = np.unique(values, return_counts=True)
    return dict(n=len(values), min=int(keys[0]), max=int(keys[-1]), mean=float(np.mean(values)),
                median=float(np.median(values)), p95=float(np.percentile(values, 95)),
                p99=float(np.percentile(values, 99)),
                histogram={int(k): int(v) for k, v in zip(keys, freq)})


def runs(values):
    if not len(values):
        return np.empty(0, dtype=int)
    return np.diff(np.r_[0, np.flatnonzero(values[1:] != values[:-1])+1, len(values)])


def coverage(values):
    keys, freq = np.unique(values, return_counts=True)
    order = np.lexsort((keys, -freq))
    return {n: dict(count=int(freq[order[:n]].sum()),
                    fraction=float(freq[order[:n]].sum()/len(values)) if len(values) else 0,
                    top=[(int(keys[i]), int(freq[i])) for i in order[:n]])
            for n in (1, 4, 16, 64)}


def characteristics(work, order, packet):
    p = packet
    b, c, w = (p.edges[k] for k in ("bin", "cell", "word"))
    q, flags = w & 0xffffff, w >> 24
    unity = (flags & 3) != 0
    numeric = np.where(unity, 1 << p.fraction, q)
    linked_ids = np.searchsorted(p.linked, b)
    row_sizes = np.diff(p.pointers)
    contributions = row_sizes[linked_ids]
    category = dict(original_zero=work.weights[order.order] == 0, exact=(flags & 1) != 0,
                    rounded=(flags & 2) != 0, quantized_zero=(numeric == 0) & (work.weights[order.order] != 0),
                    nonunity=(numeric > 0) & ~unity)
    kinds = {}
    for name, mask in category.items():
        edges, contrib = int(mask.sum()), int(contributions[mask].sum())
        kinds[name] = dict(edges=edges, edge_fraction=edges/len(b), contributions=contrib,
                           contribution_fraction=contrib/int(contributions.sum()))
    same_cell = c[1:] == c[:-1]
    bin_delta = np.diff(b.astype(np.int64))[same_cell]
    linked_delta = np.diff(linked_ids)[same_cell]
    first = p.pointers[:-1][row_sizes > 0].astype(np.intp)
    gene = p.entries["gene"]
    delta = np.diff(gene.astype(np.int64))
    interior = np.ones(len(delta), bool)
    interior[first[1:]-1] = False
    within = delta[interior]
    # RLE may not cross unity records or cell boundaries.
    same_q = (~unity[1:] & ~unity[:-1] & (q[1:] == q[:-1]))
    nonunity_run_offsets = np.flatnonzero(np.r_[True, ~(same_q & same_cell), True])
    nonunity_run_lengths = np.diff(nonunity_run_offsets)[~unity[nonunity_run_offsets[:-1]]]
    return dict(edges=len(b), cells=p.cells, cell_runs=describe(runs(c)),
                nonempty_cells=int(np.count_nonzero(flags & 4)), raw_contributions=int(contributions.sum()),
                weights=kinds, unique_weights=len(np.unique(numeric)), unique_after_unity=len(np.unique(q[~unity])),
                coverage=coverage(numeric), coverage_after_unity=coverage(q[~unity]),
                q_runs=describe(runs(numeric)), nonunity_runs=describe(nonunity_run_lengths),
                min_bin=int(b.min()), max_bin=int(b.max()), bin_bits=int(b.max()).bit_length(),
                linked_bits=(len(p.linked)-1).bit_length(), linked_rows=len(p.linked),
                bin_delta=describe(bin_delta), linked_delta=describe(linked_delta),
                full_nnz=int(work.counts.nnz), linked_nnz=len(gene),
                max_gene=int(gene.max()), gene_bits=int(gene.max()).bit_length(),
                full_max_gene=int(work.counts.indices.max()), full_max_count=int(work.counts.data.max()),
                full_row_nnz=describe(np.diff(work.counts.indptr)), row_nnz=describe(row_sizes),
                first_gene=describe(gene[first]), gene_delta=describe(within), counts=describe(p.entries["count"]),
                pointer_max=int(p.pointers[-1]), packed_entry_end_bytes=len(gene)*6,
                u16_feature_positions=p.features <= 1 << 16,
                active_contributions=int(contributions[numeric > 0].sum()))


def rows_for(patch, p, stats):
    s = p.sizes
    base = sum(s.values())
    edges = s["edges"]//12
    cell_runs = stats["nonempty_cells"]
    unity = stats["weights"]["exact"]["edges"] + stats["weights"]["rounded"]["edges"]
    link_bytes = (stats["linked_bits"]+7)//8
    deltas = stats["linked_delta"]["histogram"]
    small = sum(n for v, n in deltas.items() if -127 <= v <= 127)
    gene_small = sum(n for v, n in stats["gene_delta"]["histogram"].items() if 1 <= v <= 255)
    gene_large = stats["gene_delta"]["n"]-gene_small
    a = s["entries"]
    # u8 symbol or escape + u24 linked ID; first bin absolute per cell.
    # Gene row starts with u16 absolute, then u8 delta or zero escape + u16 delta.
    x2 = 2*stats["linked_nnz"] + 2*stats["first_gene"]["n"] + gene_small + 3*gene_large
    # X2 uses byte offsets and self-delimiting entries within each row.
    xmeta = s["linked_map"] + s["pointers"]
    x3meta = len(p.pointers)*4 + s["linked_map"]  # map ordinals retained as u32
    sbase = s["edges"]
    x1 = 4*stats["linked_nnz"]
    coverage_16 = stats["coverage_after_unity"][16]["count"]
    nonunity = edges-unity
    cases = {
        "S0/X0": (sbase, a, xmeta, 0),
        "S1": (sbase-3*unity, a, xmeta, 0),
        "S2": (sbase-4*edges, a, xmeta, 8*cell_runs),
        "S3": (sbase-4*edges-3*unity, a, xmeta, 8*cell_runs),
        "S4-linked": (sbase-(4-link_bytes)*edges, a, xmeta, 0),
        "S2+S4-linked": (sbase-(8-link_bytes)*edges, a, xmeta, 8*cell_runs),
        "S4-delta": (sbase-8*edges+link_bytes*cell_runs+small+(1+link_bytes)*(edges-cell_runs-small), a, xmeta, 8*cell_runs),
        "X1": (sbase, x1, xmeta, 0),
        "X2": (sbase, x2, x3meta, 0),
        "X3": (sbase, a, x3meta, 0),
        "X3-map-u24": (sbase, a, len(p.pointers)*4+3*len(p.linked), 0),
        "X1+X3": (sbase, x1, x3meta, 0),
        "S3+X1+X3": (sbase-4*edges-3*unity, x1, x3meta, 8*cell_runs),
        "S1+dictionary16": (sbase-3*unity+nonunity-3*coverage_16, a, xmeta, 3*min(16, stats["unique_after_unity"])),
        # After S1, each nonunity run uses a 3 B q and a u32 run count.
        "S1+RLE": (sbase-3*unity-3*nonunity, a, xmeta, 7*sum(stats["nonunity_runs"]["histogram"].values())),
    }
    for name, (edge, x, meta, smeta) in cases.items():
        if ("X1" in name or "X2" in name) and not stats["u16_feature_positions"]:
            continue
        if "X3" in name and stats["pointer_max"] > (1 << 32)-1:
            continue
        if "X2" in name and x > (1 << 32)-1:
            continue
        if name == "X3-map-u24" and stats["bin_bits"] > 24:
            continue
        candidate = edge+x+meta+smeta+s["header"]
        # Align the aggregate directory, entry and schedule sections to 64 B.
        pad = sum((-size)%64 for size in (meta, x, edge+smeta))
        for alignment, padding in (("packed", 0), ("section64", pad)):
            measured = name == "S0/X0" and alignment == "packed"
            yield dict(patch=patch, precision=f"F{p.fraction}", format=name, alignment=alignment,
                       baseline_bytes=base, candidate_bytes=candidate+padding, payload_bytes=edge+x,
                       metadata_bytes=meta+smeta+s["header"], padding_bytes=padding,
                       gain_bytes=base-candidate-padding, gain_percentage=100*(base-candidate-padding)/base,
                       x_entry_bytes=x, x_directory_bytes=meta, schedule_bytes=edge+smeta+s["header"],
                       evidence_type="measured" if measured else "modeled",
                       validation_status="round_trip_passed" if measured else "size_model_only")


def measure(data_root, output):
    selection = json.loads((ROOT/"experiments/exp013/selection.json").read_text())
    output.mkdir(parents=True, exist_ok=False)
    with (ROOT/"results/exp013/final/condition-manifest.csv").open(newline="", encoding="utf-8") as f:
        ledger = [r for r in csv.DictReader(f) if r["policy"] == "cell_cached" and r["dataset"] == "development"]
    profile = Profile()
    metadata = provenance()
    metadata["phase2_source_sha256"] = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    metadata.update(patches=selection["development"], argv=["--data-root", "<human_colorectal>", "--output", "<new-directory>"])
    evidence, candidates, flat = {}, [], []
    for patch in selection["development"]:
        with profile.stage(patch, "fingerprint_and_load"):
            fingerprints = patch_inputs(data_root, patch)
            scopes, xy = load_assignment_c(SimpleNamespace(data_root=data_root, patch=patch))
            work = scopes["all"]
        order = schedule(work, xy=xy, mode="cell_cached")
        signatures = input_signatures(work, order)
        exp011 = compare_exp011(work, patch, "all", signatures)
        if signatures["shape"][1] != selection["features"]:
            raise ValueError("Unexpected feature scope")
        evidence[patch] = dict(fingerprints=fingerprints, signatures=signatures, exp011=exp011, modes={})
        for fraction in (18, 23):
            label = f"{patch}/F{fraction}"
            with profile.stage(label, "prepare_packet"):
                p = prepare(work, order, fraction)
            for repeat in range(3):
                with profile.stage(label, f"encode_{repeat+1}"):
                    data = encode(p)
                with profile.stage(label, f"decode_{repeat+1}"):
                    restored = decode(data)
                if repeat < 2:
                    del data, restored
            active = audit(work, order, restored)
            stats = characteristics(work, order, restored)
            if len(data) != sum(p.sizes.values()) or active != stats["active_contributions"]:
                raise ValueError("Byte or contribution ledger mismatch")
            reference_rows = [r for r in ledger if r["patch"] == patch]
            x = len(data)-p.sizes["edges"]-p.sizes["header"]
            if not reference_rows or any(
                x != int(r["pcie_h2d_x"]) or len(data)-x != int(r["pcie_h2d_schedule"])
                for r in reference_rows
            ):
                raise ValueError("EXP-013 H2D ledger mismatch")
            measured = dict(total_bytes=len(data), x_bytes=x, schedule_bytes=len(data)-x,
                            sha256=sha256(data).hexdigest(),
                            breakdown=p.sizes, active=active, round_trip_passed=True, exp013_h2d_match=True)
            if patch == "patch_3_2" and fraction == 18:
                cfg = baseline_config(Capacity.partition(65536, "1/4", metadata=True), "value")
                csr = decoded_csr(restored)
                checked = validate_csr(work, order, cfg, csr)
                phase1 = json.loads((ROOT/"results/exp014/b3-value-64.json").read_text())
                if not checked["passed"] or checked["sha256"] != phase1["results"][0]["validation"]["sha256"]:
                    raise ValueError("Decoded CSR differs from independent oracle or Phase 1")
                measured["decoded_csr"] = checked
                del csr
            candidates.extend(rows_for(patch, p, stats))
            flat.append(dict(patch=patch, precision=fraction, edges=stats["edges"], cells=stats["cells"],
                             nonempty_cells=stats["nonempty_cells"], linked_rows=stats["linked_rows"],
                             full_nnz=stats["full_nnz"], linked_nnz=stats["linked_nnz"],
                             max_gene=stats["max_gene"], max_count=stats["full_max_count"],
                             bin_bits=stats["bin_bits"], linked_bits=stats["linked_bits"],
                             active_contributions=active, **{k+"_edges":v["edges"] for k,v in stats["weights"].items()}))
            evidence[patch]["modes"][str(fraction)] = dict(measured=measured, statistics=stats)
            print(f"{label}: {len(data):,} B, round trip and H2D ledger pass", flush=True)
            del data, p, restored
    for filename, rows in (("workload.csv", flat), ("candidates.csv", candidates)):
        with (output/filename).open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    for filename, data in (("workload-details.json", evidence), ("run.json", dict(provenance=metadata, profile=profile.rows))):
        with (output/filename).open("x", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
            f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        measure(args.data_root, args.output)


if __name__ == "__main__":
    main()
