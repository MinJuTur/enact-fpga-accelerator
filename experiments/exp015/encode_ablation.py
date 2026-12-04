"""Compare B0 and C3 encoding on one prepared F18 input, independently of Host timings."""
import argparse
from hashlib import sha256
from pathlib import Path
from statistics import median, pstdev
from time import perf_counter_ns

from threadpoolctl import threadpool_limits

from experiments.exp010.run import write_csv
from experiments.exp012.run import provenance
from experiments.exp012.validation import digest, patch_inputs
from experiments.exp012.workload import schedule
from experiments.exp014 import compressed, wire
from experiments.exp014.phase3 import equal_packet
from experiments.exp014.phase4 import csv_read
from .benchmark import DEVELOPMENT, json_file
from .host import prepare_patch
from .validate import PATCH, RESULTS, require


def run(data_root, patch, output):
    wanted = ("B0", "C3")
    reference = {row["format"]: row for row in csv_read(RESULTS / "phase4/packets.csv")
                 if row["patch"] == patch and row["precision"] == "F18" and row["format"] in wanted}
    fingerprints = patch_inputs(data_root, patch)
    prepared = prepare_patch(data_root, patch)
    work = prepared.work
    order = schedule(work, xy=prepared.xy, mode="cell_cached")
    packet = wire.prepare(work, order, 18)
    records = []
    for repeat in range(7):
        formats = wanted if repeat % 2 == 0 else wanted[::-1]
        for position, name in enumerate(formats, 1):
            start = perf_counter_ns()
            raw, selected, _ = compressed.encode(packet, compressed.FORMATS[name])
            elapsed = perf_counter_ns() - start
            fingerprint = sha256(raw).hexdigest()
            require(selected == compressed.FORMATS[name] and
                    len(raw) == int(reference[name]["packet_bytes"]) and
                    fingerprint == reference[name]["sha256"], "Archived packet differs")
            if repeat == 0:
                require(equal_packet(packet, compressed.decode(raw)), "Packet round trip differs")
            records.append(dict(format=name, repeat=repeat, position=position, warmup=repeat == 0,
                                ns=elapsed, bytes=len(raw), sha256=fingerprint))
            del raw
    write_csv(output / "encoder-timings.csv", records)
    summary = {}
    for name in wanted:
        times = [r["ns"] for r in records if r["format"] == name and not r["warmup"]]
        summary[name] = dict(n=len(times), median_ns=median(times), min_ns=min(times),
                             max_ns=max(times), population_sd_ns=pstdev(times))
    json_file(output / "encoder-summary.json", dict(
        patch=patch, scope="Same prepared Packet, encoder validation/selection/materialization",
        input=fingerprints, env=provenance(), source_sha256=digest(Path(__file__)),
        historical_packets_sha256=digest(RESULTS / "phase4/packets.csv"), stats=summary,
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--patch", choices=DEVELOPMENT, default=PATCH)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        run(args.data_root, args.patch, args.output)


if __name__ == "__main__":
    main()
