"""Project Phase 2 candidate bytes onto archived F18 B3 transfer boundaries."""
import argparse
import csv
import json
from pathlib import Path

def project(directory):
    baseline = json.loads((directory/"cache-replay.json").read_text())["patches"]
    details = json.loads((directory/"workload-details.json").read_text())
    with (directory/"candidates.csv").open(newline="", encoding="utf-8") as stream:
        candidates = list(csv.DictReader(stream))
    rows = []
    for c in candidates:
        patch = c["patch"]
        name = c["format"]
        packed = c["alignment"] == "packed"
        h2d, baseline_h2d, pad = (int(c[key]) for key in ("candidate_bytes", "baseline_bytes", "padding_bytes"))
        for budget in (64, 512):
            ref = baseline[patch][str(budget)] if c["precision"] == "F18" else None
            for path in ("A_restore_before_preload", "B_store_encoded"):
                restore = path.startswith("A")
                total = int(ref["kernel_dram_b"]) if ref else None
                candidate = total if restore else None
                pointer, x, sched = (None, None, None)
                if ref:
                    pointer = int(ref["x_pointer_b"])
                    x = int(ref["x_payload_b"])
                    sched = int(ref["schedule_control_b"])
                    if not restore:
                        sched = int(c["schedule_bytes"])
                        if "X3" in name or name == "X2":
                            pointer //= 2
                        if "X1" in name:
                            x = x//6*4
                        if name == "X2":
                            x = int(ref["x2_payload_b"])
                        if packed:
                            candidate = (total-int(ref["x_pointer_b"])-int(ref["x_payload_b"])
                                         -int(ref["schedule_control_b"])+pointer+x+sched)
                # If compressed bytes are staged in DRAM before expansion, count a
                # write and a read of the compressed packet in addition to preload.
                note = ("stream_restore_extra_dram_zero_if_direct; staged_extra_equals_2x_h2d"
                        if restore else "unchanged_decoded_cache; map_lookup_unpriced; logical_only")
                if not ref:
                    note += "; F23_value_baseline_unavailable"
                elif not packed and not restore:
                    note += "; no_transaction_model_for_padding"
                rows.append(dict(patch=patch, precision=c["precision"], format=name, alignment=c["alignment"],
                                 budget_kib=budget, path=path, baseline_h2d_bytes=baseline_h2d, h2d_bytes=h2d,
                                 preload_bytes=baseline_h2d if restore else h2d, padding_bytes=pad,
                                 extra_dram_if_staged_bytes=2*h2d if restore else 0,
                                 baseline_kernel_bytes=total, kernel_bytes=candidate,
                                 kernel_gain_bytes=total-candidate if candidate is not None else None,
                                 kernel_gain_percentage=100*(total-candidate)/total if candidate is not None else None,
                                 kernel_x_payload_bytes=x, kernel_x_pointer_bytes=pointer,
                                 kernel_schedule_bytes=sched, d2h_bytes=int(ref["pcie_d2h"]) if ref else None,
                                 readback_bytes=int(ref["dma_dma_readback"]) if ref else None,
                                 baseline_evidence=ref["source"] if ref else None,
                                 evidence_type="projection", validation_status="not_executed", note=note))
    write(directory/"boundaries.csv", rows)
    rows = []
    for patch, data in details.items():
        for fraction, record in data["modes"].items():
            stats = record["statistics"]
            edges = stats["edges"]
            active = stats["active_contributions"]
            # Explicit standalone candidate: cell u32, gene u16, count u16,
            # q u24, flags u8; separate u32 cell completion markers.
            stream = 64 + 12*active + 4*stats["nonempty_cells"]
            # Optimistic bin-run form excludes any reorder cost; u32 ID +
            # fanout + per edge cell/q/flags. Include u32 order ordinal separately.
            bin_run = 64 + 8*stats["linked_rows"] + 8*edges
            rows.append(dict(patch=patch, precision=f"F{fraction}", active_contributions=active,
                             contribution_stream_bytes=stream, baseline_h2d_bytes=record["measured"]["total_bytes"],
                             bin_run_schedule_bytes_before_order=bin_run,
                             bin_run_order_bytes=4*edges, baseline_schedule_bytes=record["measured"]["schedule_bytes"]))
    write(directory/"alternate-streams.csv", rows)


def write(path, rows):
    with path.open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    project(parser.parse_args().directory)


if __name__ == "__main__":
    main()
