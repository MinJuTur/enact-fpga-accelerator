"""Run patch_3_2 scenarios with fresh model state and shared input."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from threading import Event, Thread
from time import perf_counter

import numpy as np
import psutil
from threadpoolctl import threadpool_limits

from .formats import Capacity, Layout
from .key_slot import KeySlots, SlotScenario, build_key_plan
from .run import provenance
from .validation import compare_exp011, independent_csr, input_signatures, patch_inputs, validate_csr
from .whole_cell import Scenario, simulate
from .workload import load_assignment_c, schedule

PATCH = "patch_3_2"


@dataclass(frozen=True)
class Case:
    group: str
    model: str
    order: str = "row"
    budget: int = 64
    scope: str = "all"
    arithmetic: str = "support"
    mode: str = "F18"
    finish: bool = True
    cache: str | None = None
    aligned: bool = False
    linked: bool = True
    staging: int | None = None
    fifo: int | None = None
    ablation: str | None = None
    reason: str = ""


def scenarios():
    yield Case("4A", "temp", scope="reference")
    yield Case("4A", "fifo", scope="reference")
    yield Case("4A", "direct", order="cell")
    yield Case("4A", "fifo")
    for model in ("temp", "fifo"):
        yield Case("4A", model, scope="reference", arithmetic="value", reason="Actual patch numerical smoke")
    for group, budgets, orders in (
        ("4B-core", (64, 512), ("row", "tile32", "cell", "cell_cached")),
        ("4B-extension", (64, 128, 256, 512), ("row", "tile16", "tile32", "tile64", "cell", "cell_cached")),
    ):
        for budget in budgets:
            for order in orders:
                if group == "4B-extension" and budget in (64, 512) and order in ("row", "tile32", "cell", "cell_cached"):
                    continue
                for model in (("temp", "direct", "fifo") if order.startswith("cell") else ("temp", "fifo")):
                    yield Case(group, model, order, budget)
    for ablation in ("B1", "B2a", "B2b", "B2c", "B3a", "B3b"):
        yield Case("sensitivity", "temp", finish=ablation == "B3b", ablation=ablation,
                   reason="Format, metadata, reserve, drain and early release on row/64")
    for ratio in ("0", "1/8", "1/4", "1/2"):
        yield Case("sensitivity", "direct", "cell", cache=ratio, reason="Cache ratio at fixed cell order and budget")
    yield Case("sensitivity", "temp", cache="1/4", reason="Row and cell at the same cache share")
    yield Case("sensitivity", "lru", reason="Replacement only, compared with FIFO row/64")
    yield Case("sensitivity", "fifo", finish=False, reason="Key-last early release")
    for mode in ("F23", "FP32"):
        yield Case("sensitivity", "direct", "cell", mode=mode, reason="Storage format at fixed support")
        yield Case("sensitivity", "direct", "cell", scope="reference", mode=mode, arithmetic="value",
                   reason="Quantized support and value")
    yield Case("sensitivity", "direct", "cell", aligned=True, reason="Aligned X and edge strides")
    yield Case("sensitivity", "direct", "cell", staging=512, reason="Input staging reserve")
    yield Case("sensitivity", "direct", "cell", fifo=128, reason="Output FIFO reserve")
    yield Case("sensitivity", "direct", "cell", linked=False, reason="Full X preload")


def write_json(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


class Profile:
    def __init__(self):
        self.process = psutil.Process()
        self.rows = []

    @contextmanager
    def stage(self, case, phase):
        initial = peak = self.process.memory_info().rss
        stopped = Event()

        def sample():
            nonlocal peak
            while not stopped.wait(0.05):
                peak = max(peak, self.process.memory_info().rss)

        thread = Thread(target=sample, daemon=True)
        start = perf_counter()
        thread.start()
        try:
            yield
        finally:
            seconds = perf_counter() - start
            stopped.set()
            thread.join()
            self.rows.append(dict(case=case, phase=phase, seconds=seconds, rss_start_bytes=initial,
                                  sampled_peak_rss_bytes=max(peak, self.process.memory_info().rss)))


def settings(case):
    ablation = case.ablation
    stage = "B1" if ablation == "B1" else ("B2" if ablation in {"B2a", "B2b", "B2c"} else "B3")
    physical = stage == "B3" or ablation == "B2c"
    fraction = case.cache or ("1/4" if case.order == "cell_cached" else "0")
    cap = Capacity.partition(case.budget*1024, fraction, metadata=physical, staging=case.staging, fifo=case.fifo)
    layout = Layout(case.mode, case.aligned, case.aligned)
    if case.model in {"fifo", "lru"}:
        return SlotScenario(cap, layout, case.model, case.finish, case.arithmetic, case.linked)
    return Scenario(stage, cap, layout, case.finish, case.linked, case.arithmetic,
                    ablation=ablation if stage == "B2" else None,
                    finalization="ordered_direct_csr" if case.model == "direct" else "temp_rows_then_csr")


def run(args, *, manifest=None, command=None, input_audit=None, output_audit=None):
    rows = (manifest if manifest is not None else
            [{"id": f"{i:03}", **asdict(case)} for i, case in enumerate(scenarios(), 1)])
    selected = {row["id"] for row in rows if row["group"] in args.groups}
    if args.case_ids is not None:
        if not set(args.case_ids) <= selected:
            raise ValueError("Selected cases must belong to the requested groups")
        selected = set(args.case_ids)
    smoke_ids = {row["id"] for row in rows if row["group"] == "4A"}
    if selected - smoke_ids and not smoke_ids <= selected:
        if args.smoke_evidence is None:
            raise ValueError("Phase 4B requires completed Phase 4A evidence")
        for case_id in smoke_ids:
            smoke = json.loads((args.smoke_evidence/f"case-{case_id}.json").read_text(encoding="utf-8"))
            if smoke["status"] != "ok" or not smoke["validation"]["passed"]:
                raise ValueError("Phase 4A evidence contains an unvalidated case")
    output = args.output
    output.mkdir(parents=True, exist_ok=False)
    write_json(output/"scenario-manifest.json", rows)
    write_json(output/"metadata.json", provenance() | {
        "command": command or (["python", "-B", "-m", "experiments.exp012.phase4", "--data-root", "<human_colorectal>",
                    "--output", "<fresh-directory>", "--groups", *args.groups] +
                   (["--case-ids", *args.case_ids] if args.case_ids is not None else []) +
                   (["--smoke-evidence", "<phase4a-directory>"] if args.smoke_evidence is not None else [])),
        "patch": args.patch, "groups": args.groups, "rss_interval_seconds": 0.05,
        "time_scope": "Host Python wall-clock; RSS is stage peak sampled every 50 ms",
    })
    profile = Profile()
    try:
        with profile.stage("patch", "fingerprint"):
            files = patch_inputs(args.data_root, args.patch)
        with profile.stage("patch", "load_assignment_c"):
            works, xy = load_assignment_c(args)
        with profile.stage("patch", "input_audit"):
            weights = works["all"].weights
            audit = {scope: compare_exp011(work, args.patch, scope, input_signatures(work, schedule(work)))
                     for scope, work in works.items()}
            weights = dict(minimum=float(weights.min()), maximum=float(weights.max()),
                           above_one=int(np.count_nonzero(weights > 1)))
            extra = input_audit(works) if input_audit is not None else {}
            write_json(output/"input-audit.json", dict(files=files, exp011=audit, weights=weights, **extra))
        print(f"Input audit passed; weights={weights}", flush=True)
        orders, inputs = {}, {}
        reference_key = plan_key = None
        reference = plan = None
        smoke_failed = False
        for row in rows:
            identity = row["id"]
            case = Case(**{key: value for key, value in row.items() if key != "id"})
            if identity not in selected:
                continue
            if case.group != "4A" and smoke_failed:
                print("Phase 4A failed; later groups held", flush=True)
                break
            config = settings(case)
            work = works[case.scope]
            order_key = (case.scope, case.order.removesuffix("_cached"))
            event_start = len(profile.rows)
            result = {"case": row, "configuration": asdict(config)}
            try:
                with profile.stage(identity, "schedule"):
                    order_hit = order_key in orders
                    if not order_hit:
                        orders[order_key] = schedule(work, xy=xy, mode=case.order)
                        inputs[order_key] = input_signatures(work, orders[order_key])
                    order = orders[order_key]
                    result["input"] = inputs[order_key]
                    result["schedule_reused"] = order_hit
                numeric_key = (*order_key, config.layout, case.arithmetic)
                if isinstance(config, SlotScenario):
                    with profile.stage(identity, "symbolic_plan"):
                        result["symbolic_plan_reused"] = plan_key == numeric_key
                        if plan_key != numeric_key:
                            plan = None
                            plan_key = None
                            plan = build_key_plan(work, order, config)
                            plan_key = numeric_key
                with profile.stage(identity, "simulate"):
                    sim = (KeySlots(work, order, config, plan).run() if isinstance(config, SlotScenario)
                           else simulate(work, order, config, capture_csr=True))
                with profile.stage(identity, "independent_csr"):
                    if "csr" in sim:
                        result["oracle_reused"] = reference_key == numeric_key
                        if reference_key != numeric_key:
                            reference = None
                            reference_key = None
                            reference = independent_csr(work, order, case.mode, case.arithmetic)
                            reference_key = numeric_key
                        csr = sim.pop("csr")
                        verified = validate_csr(work, order, config, csr, reference=reference)
                        verified["statistics_match"] = sim["arithmetic_statistics"] == verified["reference_statistics"]
                        verified["passed"] &= verified["statistics_match"]
                        if case.arithmetic == "support":
                            verified["matches_exp011_float64_nnz"] = (
                                verified["output_nnz"] == audit[case.scope]["expected_float64_output_nnz"])
                            verified["passed"] &= verified["matches_exp011_float64_nnz"]
                        result["validation"] = verified
                        if output_audit is not None:
                            result["output_audit"] = output_audit(case, work, order, csr)
                        del csr
                        if not verified["passed"]:
                            sim["status"] = "validation_failed"
                    result["result"] = sim
                    result["status"] = sim["status"]
            except (ValueError, AssertionError, MemoryError, OverflowError) as exc:
                result.update(status="failed", error_type=type(exc).__name__, reason=str(exc))
            with profile.stage(identity, "save"):
                write_json(output/f"case-{identity}.json", result)
            with (output/"execution-profile.jsonl").open("a", encoding="utf-8") as stream:
                for event in profile.rows[event_start:]:
                    stream.write(json.dumps(event)+"\n")
            print(f"{identity} {case.group} {case.scope} {case.model}/{case.order}/{case.budget}: "
                  f"{result['status']} {result.get('reason', '')}", flush=True)
            if case.group == "4A" and result["status"] != "ok":
                smoke_failed = True
        return 1 if smoke_failed else 0
    finally:
        write_json(output/"execution-profile.json", profile.rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--groups", nargs="+", choices=("4A", "4B-core", "4B-extension", "sensitivity"),
                        default=["4A", "4B-core", "4B-extension", "sensitivity"])
    parser.add_argument("--case-ids", nargs="+")
    parser.add_argument("--smoke-evidence", type=Path)
    parser.set_defaults(patch=PATCH)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
