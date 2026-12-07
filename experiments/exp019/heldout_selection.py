"""Select from archived workload data alone, before any holdout execution."""
from .phase5 import PRIOR, REPO, PROTOCOL, read


RULE = {
    "sharing": "eligible ranks sorted by (shared_bin_fraction_linked, patch), split into low/middle/high with remainder in earlier thirds",
    "size": "within a sharing band, sort by (full contributions, patch), split at floor(n/2), select the lower median of each half",
    "order": "low/small, low/large, middle/small, middle/large, high/small, high/large",
    "too_few": "retain one member from a singleton in its small half; fill vacancies outside used patches by nearest sharing-band then smallest absolute contribution-rank distance to the missing half median, then patch id; return fewer only if eligible pool exhausted",
    "seed": None,
}


def split(rows, count):
    base, extra = divmod(len(rows), count)
    start = 0
    for i in range(count):
        end = start + base + (i < extra)
        yield rows[start:end]
        start = end


def choose(rows):
    sharing = sorted(rows, key=lambda r: (float(r["shared_bin_fraction_linked"]), r["patch"]))
    all_sizes = sorted(rows, key=lambda r: (int(r["contributions"]), r["patch"]))
    ranks = {r["patch"]: i for i, r in enumerate(all_sizes)}
    by_band, chosen, vacant = {}, [], []
    for i, group in enumerate(split(sharing, 3)):
        band = ("low", "middle", "high")[i]
        sizes = sorted(group, key=lambda r: (int(r["contributions"]), r["patch"]))
        by_band.update({r["patch"]: i for r in group})
        cut = max(1, len(sizes) // 2)
        for j, half in enumerate((sizes[:cut], sizes[cut:])):
            tag = ("small", "large")[j]
            if half:
                chosen.append(half[(len(half) - 1) // 2] | {"stratum": f"{band}/{tag}", "fallback": False})
            else:
                target = ranks[sizes[0]["patch"]] if sizes else (0 if j == 0 else len(rows) - 1)
                vacant.append((i, target, f"{band}/{tag}"))
    for band, target, label in vacant:
        used = {x["patch"] for x in chosen}
        candidate = min((r for r in rows if r["patch"] not in used),
                        key=lambda r: (abs(by_band[r["patch"]] - band), abs(ranks[r["patch"]] - target), r["patch"]),
                        default=None)
        if candidate:
            chosen.append(candidate | {"stratum": label, "fallback": True})
    order = [f"{b}/{s}" for b in ("low", "middle", "high") for s in ("small", "large")]
    return sorted(chosen, key=lambda r: order.index(r["stratum"]))


def usage(rows):
    exp13 = read(REPO / "experiments/exp013/selection.json")
    exp15 = read(REPO / "results/exp015/final/frozen-evaluation.json")
    exp11 = read(REPO / "results/exp011/all/selection.json")
    pe = read(REPO / "experiments/exp019/phase2a_protocol.json")
    dev = set(read(PROTOCOL)["patches"])
    if dev != set(exp15["development"]) or dev != set(exp13["development"]):
        raise ValueError("Historical architecture development lists differ")
    historical = set(exp13["evaluation"])
    if historical != set(exp15["held_out"]):
        raise ValueError("Historical architecture evaluation lists differ")
    early = set(exp11["known_patches"]) - dev
    controls = set(pe["patches"]) - dev
    if len(rows) != 42 or len({r["patch"] for r in rows}) != 42:
        raise ValueError("Incomplete EXP-011 workload manifest")
    output = []
    for r in sorted(rows, key=lambda r: r["patch"]):
        patch = r["patch"]
        groups = [(dev, "architecture development (EXP-013/015 and EXP-019)"),
                  (historical, "historical evaluation (EXP-013/015)"),
                  (early, "initial end-to-end accuracy (EXP-010)"),
                  (controls, "representative PE development (EXP-019 Phase 1-A/2-A)")]
        reasons = [label for group, label in groups if patch in group]
        output.append(dict(patch=patch, cells=int(r["cells"]), contributions=int(r["contributions"]),
                           shared_bin_fraction_linked=float(r["shared_bin_fraction_linked"]),
                           output_nnz=int(r["output_nnz"]), output_nnz_per_cell=int(r["output_nnz"]) / int(r["cells"]),
                           common_history="EXP-011 workload and Phase 2-B precision", eligible=not reasons,
                           exclusion="; ".join(reasons)))
    return output
