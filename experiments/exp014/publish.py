"""Write the bounded, data-free subset of a completed Phase 2 run."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

from experiments.exp012.validation import digest


def compact_deltas(description, cell_runs):
    histogram = {int(key): count for key, count in description.pop("histogram").items()}
    n = description["n"]
    signed8 = sum(v for k, v in histogram.items() if -127 <= k <= 127)
    counts = {
        "negative": sum(v for k, v in histogram.items() if k < 0),
        "zero": histogram.get(0, 0),
        "signed8_reserved_minus128": signed8,
        "signed16": sum(v for k, v in histogram.items() if -32768 <= k <= 32767),
        "signed24": sum(v for k, v in histogram.items() if -(1<<23) <= k < 1<<23),
        "escape_after_first_for_signed8": n-signed8,
    }
    description["coverage"] = {key: dict(count=value, fraction=value/n if n else 0)
                               for key, value in counts.items()}
    description.update(first_absolute_ids=cell_runs,
                       absolute_ids_including_escapes=cell_runs+n-signed8,
                       absolute_fraction_of_edges=(cell_runs+n-signed8)/(cell_runs+n) if cell_runs+n else 0)


def compact(source, output):
    output.mkdir(parents=True, exist_ok=False)
    path = source/"workload-details.json"
    details = json.loads(path.read_text())
    for data in details.values():
        for mode in data["modes"].values():
            stats = mode["statistics"]
            for key in ("bin_delta", "linked_delta"):
                compact_deltas(stats[key], stats["nonempty_cells"])
            for key in ("first_gene", "gene_delta"):
                item = stats[key]
                # Keep a bounded histogram for ordinal/gap data. Source exact histogram stays local.
                histogram = {int(k): n for k, n in item.pop("histogram").items()}
                bounds = (1, 16, 64, 127, 255, 511, 1023, 4095, 65535)
                item["cumulative_histogram"] = {b: sum(n for k, n in histogram.items() if k <= b)
                                                for b in bounds}
                item["coverage_u8"] = item["cumulative_histogram"][255]/item["n"] if item["n"] else 0
                item["coverage_u16"] = item["cumulative_histogram"][65535]/item["n"] if item["n"] else 0
    with (output/"workload-details.json").open("x", encoding="utf-8") as stream:
        json.dump(dict(local_details_sha256=digest(path), patches=details), stream, separators=(",", ":"))
        stream.write("\n")
    for name in ("workload.csv", "candidates.csv", "cache-replay.json", "boundaries.csv",
                 "alternate-streams.csv", "run.json"):
        copyfile(source/name, output/name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compact(args.source, args.output)


if __name__ == "__main__":
    main()
