"""Phase 7-A static audit: which functional costs of A, B and C already have a ledger entry.

Every row points to the source lines found by pattern search at run time, so the inventory cannot silently
drift from the code. Status classes: 1 fully counted, 2 partly counted, 3 logical capacity missing,
4 access volume missing, 5 operation/service demand missing, 6 implementation method undefined.
"""
import argparse
import csv
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]


def locate(path, pattern, nth=1):
    hits = [i for i, line in enumerate((SRC / path).read_text(encoding="utf-8").splitlines(), 1) if pattern in line]
    if len(hits) < nth:
        raise ValueError(f"Pattern not found: {path}: {pattern}")
    return f"experiments/{path}:{hits[nth - 1]}"


def inventory():
    wc, ik, kern = "exp012/whole_cell.py", "exp019/interface_kernel.py", "exp019/integrated_kernel.py"
    rows = [
        dict(id="M01", component="Gene ordinal to accumulated entry (search / insert)", applies="A",
             code=";".join((locate(wc, "if gene not in row:"), locate(wc, "row[gene] = self.layout.accumulate"))),
             status=6, counted="Entry capacity only (gene 32 b + state bits per entry in Layout.accumulator)",
             missing="Search method, probes, insert work and its SRAM reads. A uses an unbounded Python dict",
             treatment="Finite open-addressing table inside the accumulator region; probes and writes counted"),
        dict(id="M02", component="Gene lookup", applies="B,C", code=locate(ik, 's["lookup_reads"]+=1'), status=1,
             counted="Direct u16 lookup read per contribution, lookup write per allocation and completion, dirty-32 bitmap",
             missing="Nothing beyond the shared items M09 and M10", treatment="Unchanged; not double counted"),
        dict(id="M03", component="SRAM read/write of the accumulated state per contribution", applies="A",
             code=locate("exp019/summarize_heldout.py", '["known_sram_data_access_bytes"] = None'), status=4,
             counted="None. A has no internal SRAM access ledger (known_sram_data_access_bytes is None for A)",
             missing="One state read and one state write per contribution", treatment="Entry read per probe and entry write per update"),
        dict(id="M04", component="Slot state read/write per contribution", applies="B,C",
             code=locate(ik, 's["slot_state_reads"]+=1'), status=1,
             counted="slot_state_reads and slot_state_writes (8 B each)", missing="-", treatment="Unchanged"),
        dict(id="M05", component="Index capacity and structure space", applies="A", code=locate("exp012/formats.py", "def accumulator"),
             status=3, counted="Bit-packed entries and a 16 B row descriptor",
             missing="Hash slack, presence bitmap and index control are not reserved",
             treatment="Table 4,096 slots, bitmap 2,264 B and 32 B control reserved explicitly"),
        dict(id="M06", component="Index space of B/C", applies="B,C", code=locate(ik, "self.lookup.fill(EMPTY)"), status=1,
             counted="36,170 B lookup plus 80 B bitmap plus 64 B control reserved; per-cell reset bytes counted",
             missing="-", treatment="Unchanged"),
        dict(id="M07", component="Cell reset / stale-state clearing", applies="A", code=locate(wc, "del self.resident[cell]"),
             status=4, counted="None (a dict entry is discarded)", missing="Clearing of entries and presence state",
             treatment="Entries and bitmap cleared while draining; clear writes counted; stale-state assertion"),
        dict(id="M08", component="Cell reset of B/C", applies="B,C", code=locate(ik, 's["lookup_reset_bytes"]+=self.partition["lookup"]'),
             status=1, counted="lookup_reset_bytes", missing="-", treatment="Unchanged"),
        dict(id="M09", component="Drain ordering (canonical gene order)", applies="A", code=locate(wc, "(gene, row[gene]) for gene in sorted(row)"),
             status=5, counted="DRAM output writes only", missing="Any sorting or scanning work and SRAM reads",
             treatment="Presence-bitmap scan in gene order; scan words, probes and clears counted"),
        dict(id="M10", component="Drain ordering of C", applies="C", code=locate(ik, 's["sort_work"]+=n*max(0,n-1).bit_length()'),
             status=1, counted="sort_work comparisons for on-chip rows; fallback rows use the dense scan", missing="-", treatment="Unchanged"),
        dict(id="M11", component="Drain ordering of B", applies="B", code=locate("exp019/architecture_variants.py", "def canonical_packed_order"),
             status=1, counted="Host sort is part of the measured Host post time", missing="-", treatment="Unchanged"),
        dict(id="M12", component="External dense-row fallback", applies="A,C", code=locate(kern, "def spill_current"), status=1,
             counted="Init write, RMW per update and drain scan in the DRAM ledger", missing="-", treatment="Unchanged; index flush cost added"),
        dict(id="M13", component="Input cache tag lookup and LRU order maintenance", applies="A,B,C", code=locate(wc, "self.cache.move_to_end(bin_id)"),
             status=2, counted="Row descriptor bytes in the cache capacity", missing="Tag search and LRU list operations",
             treatment="Common to all interfaces; not changed, listed as a limitation"),
        dict(id="M14", component="Packet map probes", applies="A,B,C", code=locate(kern, "map_lookup(self.raw.linked,bin_id)"), status=1,
             counted="map_probes and map_lookup_bytes (DRAM sensitivity ledger)", missing="-", treatment="Unchanged"),
        dict(id="M15", component="PE accumulate service time", applies="A,B,C", code=locate("exp019/cost_model.py", "device_service(row, p, \"map\")"),
             status=1, counted="EXP-015 accumulate and unity rates in kernel service time", missing="-", treatment="Unchanged; no double counting")]
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = inventory()
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), "rows")


if __name__ == "__main__":
    main()
