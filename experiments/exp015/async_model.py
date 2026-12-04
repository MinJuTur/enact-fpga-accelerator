"""Deterministic patch-level events with finite buffers and conservative resource locks."""

from dataclasses import dataclass
from math import isclose, isfinite

from .model import require

STAGES = ("prep", "ingress_stage", "ingress", "kernel", "egress_stage", "egress", "post")
POOLS = ("host_input", "host_output", "dram_input", "dram_output", "sram")
ACQUIRE = {"prep": ("host_input",), "ingress": ("dram_input",),
           "kernel": ("dram_output", "sram"), "egress": ("host_output",)}
RELEASE = {"ingress": ("host_input",), "kernel": ("dram_input", "sram"),
           "egress": ("dram_output",), "post": ("host_output",)}
FAMILIES = {"host": ("host_input", "host_output"), "dram": ("dram_input", "dram_output")}


class Infeasible(ValueError):
    """An explicit capacity or scheduling failure."""


@dataclass(frozen=True)
class Job:
    patch: str
    durations: tuple
    input_bytes: int
    output_bytes: int
    sram_peak: int
    sram_partition: int
    active: int = 0
    nnz: int = 0
    ingress_link_ns: float = 0
    egress_link_ns: float = 0
    ingress_dram_ns: float = 0
    kernel_dram_ns: float = 0
    egress_dram_ns: float = 0
    contract: str = "F18/I11 canonical ordered direct CSR"

    def size(self, pool):
        return self.sram_peak if pool == "sram" else (
            self.input_bytes if pool.endswith("_input") else self.output_bytes)


@dataclass(frozen=True)
class Policy:
    mode: str
    slots: int
    host_bytes: int
    dram_bytes: int
    sram_bytes: int
    duplex: bool
    shared_dram: bool


def resources(stage, policy):
    if stage in ("prep", "ingress_stage", "egress_stage", "post"):
        return ("host_worker",)
    if stage == "kernel":
        return ("kernel", "dram" if policy.shared_dram else "dram_kernel")
    direction = "h2d" if stage == "ingress" else "d2h"
    link = f"link_{direction}" if policy.duplex else "link_shared"
    dma = f"dma_{direction}" if policy.duplex else "dma_shared"
    return (link, dma, "dram" if policy.shared_dram else f"dram_{stage}")


class Buffers:
    def __init__(self, jobs, policy):
        self.jobs, self.policy = jobs, policy
        self.owners = {p: set() for p in POOLS}
        self.bytes = dict.fromkeys(POOLS, 0)
        self.peak = dict.fromkeys((*POOLS, *FAMILIES), 0)
        self.trace = []

    def family(self, name):
        return sum(self.bytes[p] for p in FAMILIES[name])

    def feasible(self, index, stage):
        job = self.jobs[index]
        acquire = ACQUIRE.get(stage, ())
        for pool in acquire:
            if len(self.owners[pool]) >= (1 if pool == "sram" else self.policy.slots):
                return False
        for name, pools in FAMILIES.items():
            limit = getattr(self.policy, f"{name}_bytes")
            extra = sum(job.size(p) for p in acquire if p in pools)
            if self.family(name) + extra > limit:
                return False
        if stage == "ingress":
            # Preserve headroom for the oldest resident input to start its kernel.
            # An output already being drained can release its space independently.
            resident = self.owners["dram_input"] | {index}
            pending = resident - self.owners["dram_output"]
            headroom = self.jobs[min(pending)].output_bytes if pending else 0
            if self.bytes["dram_input"] + job.input_bytes + headroom > self.policy.dram_bytes:
                return False
        return True

    def update(self, index, stage, now, *, release=False):
        job = self.jobs[index]
        for pool in (RELEASE if release else ACQUIRE).get(stage, ()):
            if release:
                require(index in self.owners[pool], f"Release of unowned {pool}")
                self.owners[pool].remove(index)
                self.bytes[pool] -= job.size(pool)
            else:
                require(index not in self.owners[pool], f"Overwrite of live {pool}")
                self.owners[pool].add(index)
                self.bytes[pool] += job.size(pool)
            levels = self.bytes | {name: self.family(name) for name in FAMILIES}
            for key, value in levels.items():
                self.peak[key] = max(self.peak[key], value)
            self.trace.append(dict(time_ns=now, patch=job.patch, stage=stage, pool=pool,
                                   action="release" if release else "allocate", bytes=job.size(pool),
                                   slots_used=len(self.owners[pool]), **levels))


def check_jobs(jobs, policy):
    require(jobs and len({j.patch for j in jobs}) == len(jobs), "Empty or duplicate workload")
    require(policy.mode in ("sync", "independent", "shared") and policy.slots > 0, "Invalid event policy")
    require(len({j.contract for j in jobs}) == 1, "Mixed numeric/output contracts")
    for j in jobs:
        require(len(j.durations) == len(STAGES) and all(isfinite(x) and x >= 0 for x in j.durations),
                "Invalid service duration")
        require(min(j.input_bytes, j.output_bytes, j.sram_peak, j.active, j.nnz) >= 0, "Negative workload demand")
        if (max(j.input_bytes, j.output_bytes) > policy.host_bytes
                or j.input_bytes + j.output_bytes > policy.dram_bytes
                or j.sram_peak > j.sram_partition or j.sram_partition > policy.sram_bytes):
            raise Infeasible(f"Single-patch buffer capacity exceeded: {j.patch}")
        for stage, demand in (("ingress", j.ingress_link_ns), ("egress", j.egress_link_ns),
                              ("ingress", j.ingress_dram_ns), ("kernel", j.kernel_dram_ns),
                              ("egress", j.egress_dram_ns)):
            require(0 <= demand <= j.durations[STAGES.index(stage)] + 1e-6,
                    f"Intrinsic service exceeds reserved stage: {stage}")


def check_trace(jobs, events, policy, makespan):
    expected = {(job.patch, stage) for job in jobs for stage in STAGES}
    require(len(events) == len(expected) and { (e["patch"], e["stage"]) for e in events } == expected,
            "Missing or duplicate patch stages")
    use = {}
    ordering = {(e["patch"], e["stage"]): e for e in events}
    for job in jobs:
        sequence = [ordering[job.patch, stage] for stage in STAGES]
        require(sequence[0]["ready_ns"] == 0
                and all(a["end_ns"] == b["ready_ns"] for a,b in zip(sequence, sequence[1:])),
                "Broken per-patch predecessor chain")
    for e in events:
        require(0 <= e["ready_ns"] <= e["start_ns"] <= e["end_ns"] <= makespan, "Broken event dependency")
        require(isclose(e["start_ns"]-e["ready_ns"], e["resource_wait_ns"]+e["buffer_wait_ns"],
                        abs_tol=1e-5), "Unaccounted ready wait")
        for r in resources(e["stage"], policy):
            use.setdefault(r, []).append((e["start_ns"], e["end_ns"]))
    for resource, intervals in use.items():
        live = sorted((a, b) for a, b in intervals if b > a)
        require(all(prev[1] <= cur[0] + 1e-6 for prev, cur in zip(live, live[1:])),
                f"Resource overlap: {resource}")
    locks = {k: sum(b-a for a,b in v) for k,v in use.items()}
    lower = max(max(locks.values(), default=0), max(sum(j.durations) for j in jobs))
    require(makespan + 1e-5 >= lower, "Resource service lower bound violated")
    return locks, lower


def simulate(jobs, policy, *, post_first=False):
    check_jobs(jobs, policy)
    count = len(jobs)
    step = [0]*count
    ready = [0.0]*count
    waits = [[0.0, 0.0] for _ in jobs]
    running = {}
    occupied = set()
    buffers = Buffers(jobs, policy)
    events = []
    now = starvation = 0.0
    while any(k < len(STAGES) for k in step):
        for i, event in tuple(running.items()):
            if event["end_ns"] <= now:
                buffers.update(i, event["stage"], now, release=True)
                occupied.difference_update(resources(event["stage"], policy))
                step[i] += 1
                ready[i] = now
                waits[i] = [0.0, 0.0]
                del running[i]
        pending = [i for i, k in enumerate(step) if k < len(STAGES)]
        if not pending:
            break
        for i in sorted(pending, key=lambda index: (
                not (post_first and step[index] == STAGES.index("post")), -step[index], index)):
            if i in running or (policy.mode == "sync" and i != min(pending)):
                continue
            stage = STAGES[step[i]]
            needed = resources(stage, policy)
            if occupied.intersection(needed) or not buffers.feasible(i, stage):
                continue
            buffers.update(i, stage, now)
            event = dict(patch=jobs[i].patch, index=i, stage=stage, ready_ns=ready[i], start_ns=now,
                         end_ns=now+jobs[i].durations[step[i]],
                         dependency_wait_ns=ready[i], resource_wait_ns=waits[i][0], buffer_wait_ns=waits[i][1],
                         resources="|".join(needed))
            events.append(event)
            running[i] = event
            occupied.update(needed)
        if not running:
            raise Infeasible("Deadlock: no ready event can acquire its resources and buffers")
        nxt = min(e["end_ns"] for e in running.values())
        gap = nxt-now
        for i in pending:
            if i not in running:
                waits[i][int(not buffers.feasible(i, STAGES[step[i]]))] += gap
        if ("kernel" not in occupied and any(step[i] <= STAGES.index("kernel") for i in pending)
                and not any(step[i] == STAGES.index("kernel") and i not in running for i in pending)):
            starvation += gap
        now = nxt
    require(not any(buffers.owners.values()), "Live buffer after all completions")
    locks, lower = check_trace(jobs, events, policy, now)
    completion = sorted(e["end_ns"] for e in events if e["stage"] == "post")
    intrinsic = dict(h2d_payload=sum(j.ingress_link_ns for j in jobs),
                     d2h_payload=sum(j.egress_link_ns for j in jobs),
                     dram_ingress=sum(j.ingress_dram_ns for j in jobs),
                     dram_kernel=sum(j.kernel_dram_ns for j in jobs),
                     dram_egress=sum(j.egress_dram_ns for j in jobs))
    if policy.shared_dram:
        require(sum(v for k, v in intrinsic.items() if k.startswith("dram_")) <= now + 1e-5,
                "Shared DRAM service capacity violated")
    return dict(makespan_ns=now, first_ns=completion[0], completion_intervals_ns=[
        b-a for a,b in zip(completion, completion[1:])], lower_bound_ns=lower,
        active=sum(j.active for j in jobs), nnz=sum(j.nnz for j in jobs), events=events,
        buffer_trace=buffers.trace, peak=buffers.peak, locks_ns=locks, intrinsic_ns=intrinsic,
        kernel_input_starved_ns=starvation)
