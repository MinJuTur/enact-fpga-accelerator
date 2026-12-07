"""SVG figures with explicit measurement and model boundaries."""
import argparse
from pathlib import Path

from .plot_development import bars, rank_chart, read_rows


def render(out):
    primary = read_rows(out, "primary-results")
    sensitivity = read_rows(out, "bandwidth-sensitivity")
    aggregates = read_rows(out, "case-aggregates")
    raw_cpu = [r for r in read_rows(out, "cpu-baseline") if r["stage"] == "cpu_raw"]
    dev = read_rows(out, "development-vs-heldout")

    bars(out / "logical-sram.svg", "Peak logical SRAM, 12 primary conditions", "KiB; maximum across six holdouts",
         ("Conservative live peak", "Fixed reservation"),
         [(r["candidate"], (int(r["peak_sram"]) / 1024, int(r["reserved_sram"]) / 1024)) for r in primary])
    bars(out / "expanded-dram.svg", "Expanded logical kernel DRAM", "Decimal MB; sum across six holdouts",
         ("Logical bytes including map",),
         [(r["candidate"], (int(r["dram"]) / 1e6,)) for r in primary])
    bars(out / "pcie.svg", "Actual input and output wire payloads", "Decimal MB; sum across six holdouts",
         ("H2D", "D2H"), [(r["candidate"], (int(r["h2d"]) / 1e6, int(r["d2h"]) / 1e6)) for r in primary])
    bars(out / "early-release.svg", "B/C key release before final cell edge", "Percentage of completed keys",
         ("Early key release",),
         [(r["candidate"], (100 * float(r["early_fraction"]),)) for r in primary
          if r["interface"] in "BC" and r.get("early_fraction")])
    bars(out / "lookup-cost.svg", "B/C lookup and row data movement", "Decimal MB of logical on-chip accesses over six holdouts",
         ("Lookup and bitmap accesses", "Row buffer reads and writes"),
         [(r["candidate"], (int(r["lookup_sram"]) / 1e6, int(r["row_sram"]) / 1e6))
          for r in primary if r["interface"] in "BC"])
    bars(out / "host-measured.svg", "Serial Host measurement", "Seconds; sum of six per-patch medians, prepared boundary",
         ("Prepare and encode", "Output decode and restore"), [(r["candidate"],
         (float(r["prepared_prep_ns"]) / 1e9, float(r["prepared_post_ns"]) / 1e9))
         for r in primary if r.get("prepared_prep_ns")])
    bars(out / "prepared-nominal.svg", "Conditional prepared nominal makespan", "Seconds, six-patch shared 1-slot simulation",
         ("Modeled makespan",), [(r["candidate"], (float(r["prepared_makespan_ns"]) / 1e9,))
                                  for r in primary if r.get("prepared_makespan_ns")])
    if raw_cpu:
        rows = [("Measured CPU FP64 (median sum)", (sum(float(r["median_ns"]) for r in raw_cpu) / 1e9,))]
        rows.extend((r["candidate"], (float(r["raw_makespan_ns"]) / 1e9,)) for r in primary if r.get("raw_makespan_ns"))
        bars(out / "raw-and-cpu.svg", "Raw conditional model and measured CPU baseline",
             "Seconds; CPU is a sum of serial medians, candidate bars are modeled makespans", ("Duration",), rows)
    rank_chart(out, [r | {"baseline_rank": r["rank"]} for r in sensitivity if r.get("rank")])
    by = {r["candidate"]: r for r in aggregates}
    bars(out / "f23-width.svg", "F23 storage-width sensitivity", "D2H decimal MB; sum across six holdouts",
         ("5B packed", "8B aligned"),
         [(r["candidate"].removesuffix("-8B"), (int(by[other]["d2h"]) / 1e6, int(r["d2h"]) / 1e6))
          for r in primary if r["state_width"] == "8"
          for other in (r["candidate"].removesuffix("8B") + "5B",) if other in by])
    bars(out / "development-vs-heldout.svg", "Development and holdout expanded logical kernel DRAM",
         "Decimal MB; cohort totals, four development and six holdout patches",
         ("Phase 5 baseline", "Frozen Phase 6-B implementation"),
         [(r["candidate"], (int(r["development_dram"]) / 1e6, int(r["holdout_dram"]) / 1e6))
          for r in dev if r["development_cohort"] == "Phase 5 baseline" and not "-B0-M1-" in r["candidate"]
          and not r["candidate"].endswith("5B")])
    bars(out / "host-envelope.svg", "Prepared nominal model with Host repeat envelope",
         "Seconds; independent observed stage endpoints, no confidence interval",
         ("Minimum-stage estimate", "Central estimate", "Maximum-stage estimate"),
         [(r["candidate"], tuple(float(r[k]) / 1e9 for k in ("host_min_ns", "prepared_makespan_ns", "host_max_ns")))
          for r in primary if r.get("host_min_ns")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    render(parser.parse_args().results)
