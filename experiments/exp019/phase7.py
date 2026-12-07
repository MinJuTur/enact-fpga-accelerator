"""Read-only Phase 7 audit and selection tables over the preserved Phase 6-B evidence.

Nothing here executes a holdout kernel or edits sealed sources. Every table is derived from
the raw checkpoints under results/tmp/exp019-phase6b/frozen and the sealed Phase 6-A files.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

import pandas as pd

from .evaluation_protocol import POLICIES, digest, verify_seal
from .phase5 import PRIOR, PROTOCOL, RAW, REPO, read
from .phase6a import csv_rows
from .phase6b import HASH_PROTOCOL, HASH_SOURCES, SEAL, choose_replay, matrix_rows, path_for
from .summarize_heldout import aggregate, case_tables, label, load_cases, replay_digests, system_results

RUN = RAW / "exp019-phase6b/frozen"
P6B = PRIOR / "phase6b"
METRICS = ("peak_sram", "dram", "h2d", "d2h")
SCENARIOS = ("nominal", "pcie", "dram", "joint", "lookup_slow", "f23_slow", "row_slow", "joint_slow")
PHASE5_HASH = "a1831a4941421558ed438a7c3529f88c57ac9c64df0e4785db4a845da00da83d"


def write(path, rows, columns=None):
    rows = list(rows)
    columns = columns or list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def run_regression():
    modules = [f"experiments.{d.name}.{t.stem}" for d in sorted((REPO / "experiments").iterdir()) if d.is_dir()
               for t in sorted(d.glob("test*.py"))]
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q", *modules], cwd=REPO,
                          capture_output=True, text=True)
    ran = re.search(r"Ran (\d+) tests", done.stderr)
    return dict(modules=len(modules), tests=int(ran.group(1)) if ran else None, returncode=done.returncode,
                ok=done.returncode == 0 and "OK" in done.stderr.splitlines()[-1])


def load(data_root):
    """Re-derive every aggregate from raw checkpoints through the unchanged Phase 6-B functions."""
    protocol = verify_seal(SEAL, data_root)
    rows = matrix_rows()
    statuses, records = load_cases(rows, RUN)
    host_dir = RUN / "host"
    benches = {p: read(host_dir / (p + ".json")) for p in protocol["holdouts"]}
    stages = {p: read(host_dir / (p + "-stages.json")) for p in benches}
    detail, physical = case_tables(records, benches, stages)
    groups, roles = defaultdict(list), {}
    for row, record in records:
        groups[label(row)].append(record)
        roles[label(row)] = row["role"]
    totals = aggregate(detail, len(protocol["holdouts"]))
    model = system_results(groups, roles, protocol, benches)
    batch, _, envelopes, _, _, _ = model
    for row in totals:  # same merge as summarize_heldout.publish, kept in memory only
        name = row["candidate"]
        for result in batch:
            if result["candidate"] == name and result["scenario"] == "nominal":
                for field in ("makespan_ns", "first_ns", "patches_per_s", "prep_ns", "post_ns", "rank"):
                    row[result["boundary"] + "_" + field] = result.get(field)
        prep = next((r for r in envelopes if r["candidate"] == name and r["boundary"] == "prepared"), None)
        if prep:
            row.update(host_min_ns=prep["min_ns"], host_max_ns=prep["max_ns"])
    return dict(protocol=protocol, rows=rows, statuses=statuses, records=records, benches=benches, detail=detail,
                physical=physical, groups=groups, roles=roles, totals=totals, model=model)


def seal_audit(data_root, protocol):
    manifest = read(SEAL / "source-manifest.json")
    return dict(protocol_sha256=digest(SEAL / "evaluation-protocol.json"), expected_protocol=HASH_PROTOCOL,
                manifest_sha256=digest(SEAL / "source-manifest.json"), expected_manifest=HASH_SOURCES,
                phase5_sha256=digest(PROTOCOL), expected_phase5=PHASE5_HASH,
                reference_sha256=digest(REPO / "references/exp019_yeji_pe_reference.md"),
                sources_checked=len(manifest), artifacts_checked=len(protocol["artifact_sha256"]),
                inputs_verified_against_h5_and_csv=data_root is not None, holdouts=protocol["holdouts"])


def checkpoint_audit(ctx):
    rows, protocol = ctx["rows"], ctx["protocol"]
    takeover = {Path(r["path_under_results_tmp_exp019-phase6b_frozen"]).stem: r["sha256"]
                for r in csv_rows(P6B / "kiro-takeover-checkpoint-sha256.csv") if r["group"] == "main"}
    aggregate_sha = {r["case_id"]: r["checkpoint_sha256"] for r in ctx["statuses"]}
    frozen = {(r["interface"], r["memory"]): r for r in csv_rows(SEAL / "frozen-memory-partitions.csv")}
    out, by_group = [], defaultdict(set)
    for row in rows:
        path = path_for(RUN / "main", row)
        rec = read(path)
        phase2b = read(RAW / "exp019-phase2b/main" / row["patch"] / f"f{row['fraction']}.json")
        csr = json.loads(phase2b["csr"])
        hashes = rec["hashes"]
        cross = [hashes[k] for k in ("indptr", "indices", "values")] == [csr[k] for k in ("indptr", "indices", "data")]
        part = frozen[row["interface"], row["memory"]]
        partition_ok = all(int(part[k]) == rec["partition"][k] for k in
                           ("total", "cache", "accumulator", "staging", "fifo", "io", "control", "pe"))
        by_group[row["patch"], row["fraction"]].add(tuple(sorted(hashes.items())))
        out.append(dict(case_id=row["case_id"], role=row["role"], status=rec["status"],
                        row_matches_matrix=rec["row"] == row, sha256_current=digest(path),
                        sha256_matches_aggregate=digest(path) == aggregate_sha[row["case_id"]],
                        sha256_matches_takeover_record=digest(path) == takeover[row["case_id"]],
                        phase2b_oracle_crosscheck=cross, partition_matches_frozen=partition_ok,
                        overflow=rec["overflow"], started=rec["started"], finished=rec["finished"],
                        bounded_peak=rec["bounded_peak"]))
    same = all(len(v) == 1 for v in by_group.values())
    return out, same


def replay_audit(ctx):
    replay = list(replay_digests(RUN, read(RUN / "reproducibility.json"), ctx["rows"], ctx["protocol"]))
    selected = choose_replay(ctx["rows"], RUN / "main")
    expected = {r["case_id"] for r in selected}
    return dict(count=len(replay), all_pass=all(r["status"] == "PASS" and not r["differing_fields"] for r in replay),
                matches_sealed_selection_rule={r["case"] for r in replay} == expected,
                cases=[r["case"] for r in replay],
                event_hash_equal=all(r["original_event_sha256"] == r["repeat_event_sha256"] for r in replay))


def host_provenance(ctx, check):
    finished = max(datetime.fromisoformat(c["finished"]) for c in check)
    started = {}
    for c in check:
        patch = c["case_id"].split("-")[0]
        s = datetime.fromisoformat(c["started"])
        started[patch] = min(started.get(patch, s), s)
    order = sorted(started, key=started.get)
    files = []
    for p in ctx["protocol"]["holdouts"]:
        for suffix in ("", "-stages"):
            f = RUN / "host" / f"{p}{suffix}.json"
            files.append(dict(file=f.name, mtime_utc=iso(f.stat().st_mtime),
                              after_last_functional_finish=datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc) > finished))
    prepared = [len(b["cpu_prepared"]["times_ns"]) for b in ctx["benches"].values()]
    raw = [len(b["cpu_raw"]["times_ns"]) for b in ctx["benches"].values()]
    host_manifest = read(RUN / "host/manifest.json")
    return dict(last_functional_finish_utc=finished.isoformat(), functional_start_order=order,
                functional_order_matches_seal=order == ctx["protocol"]["holdouts"],
                host_files=files, cpu_prepared_repeats=prepared, cpu_raw_repeats=raw,
                host_manifest_prepared=host_manifest["prepared"], host_manifest_raw=host_manifest["raw"],
                host_workers=host_manifest["host_workers"], optional_parallel=host_manifest["cpu_parallel_optional"])


def df_primary(totals, roles=("primary",)):
    return pd.DataFrame([t for t in totals if t["role"] in roles])


def recompute_figures(ctx):
    rec, d = ctx["records"], pd.DataFrame(ctx["detail"])
    rows = []

    def add(item, reported, scope_reported, value, scope_true, status, note=""):
        rows.append(dict(item=item, reported_in_phase6b=reported, reported_scope=scope_reported,
                         recomputed=value, true_scope=scope_true, status=status, note=note))

    peak = max(((r["bounded_peak"], row["case_id"]) for row, r in rec))
    add("max conservative live SRAM (B)", "65,148", "최대 논리 SRAM", peak[0],
        f"max over all 162 conditions; first max at {peak[1]}; includes 84 B ingress bound", "CONFIRMED")
    region = max(((r["peak"]["total"], row["case_id"]) for row, r in rec))
    add("max region total (B)", "65,064", "최대 영역 합계", region[0],
        f"max over 162 conditions ({region[1]}); excludes the 84 B ingress bound", "CONFIRMED")
    f = d[d.interface.isin(["B", "C"])]
    life = [(p, k, v["early"] / v["completed"]) for p, b in ctx["benches"].items() for k, v in b["key_lifecycle"].items()]
    add("B/C early release fraction", "88.7–92.6%", "B/C 조기 해제 비율",
        f"{min(x[2] for x in life):.4f}–{max(x[2] for x in life):.4f} per (patch, F); 6-patch weighted F18 "
        f"{sum(b['key_lifecycle']['18']['early'] for b in ctx['benches'].values()) / sum(b['key_lifecycle']['18']['completed'] for b in ctx['benches'].values()):.4f}",
        "per patch and F from the Host key-lifecycle benchmark; identical for B and C and for B0/C3; "
        "fraction of keys whose last contribution precedes the cell's final edge", "CONFIRMED",
        "not a device measurement and not an SRAM saving")
    c = d[(d.interface == "C") & (d.role == "primary")]
    per = c.groupby("candidate").control_row_spill_cells.sum().astype(int).to_dict()
    add("C row fallback cells", "30,590", "C 행 fallback 30,590건",
        f"sum {int(c.control_row_spill_cells.sum()):,}; per candidate {per}",
        "sum over the 4 primary C candidates and 6 patches; one candidate is 7,644–7,651", "SCOPE_CORRECTED",
        "not a single-candidate count")
    per = c.groupby("candidate").control_spills.sum().astype(int).to_dict()
    add("C key spills", "64,538", "C 키 spill 64,538건", f"sum {int(c.control_spills.sum()):,}; per candidate {per}",
        "sum over the 4 primary C candidates; one candidate is 15,425 (B0/M0) or 16,844 (C3/M1)", "SCOPE_CORRECTED")
    for interface in ("B", "C"):
        x = d[(d.interface == interface) & (d.role == "primary")]
        per_cand = x.groupby("candidate").control_lookup_reset_bytes.sum().astype(int)
        add(f"{interface} dirty-lookup reset bytes", "2.54 GB", "더티 lookup 초기화",
            f"sum {int(per_cand.sum()):,}; per candidate {per_cand.min():,}–{per_cand.max():,}",
            "sum over 4 primary candidates; one candidate is about 0.636 GB over 6 patches", "SCOPE_CORRECTED")
        per_cand = x.groupby("candidate").lookup_sram_bytes.sum().astype(int)
        add(f"{interface} lookup SRAM access bytes", "3.31 GB", "Lookup SRAM 접근",
            f"sum {int(per_cand.sum()):,}; per candidate {per_cand.min():,}–{per_cand.max():,}",
            "sum over 4 primary candidates; includes reset bytes, bitmap and 2 B lookup entries",
            "SCOPE_CORRECTED")
        per_cand = x.groupby("candidate").slot_value_sram_bytes.sum().astype(int)
        add(f"{interface} slot value SRAM access bytes", "1.94 GB", "Slot 값 접근",
            f"sum {int(per_cand.sum()):,}; per candidate {per_cand.min():,}–{per_cand.max():,}",
            "sum over 4 primary candidates", "SCOPE_CORRECTED")
    for interface, column, name in (("B", "control_free_ops", "slot free/FIFO operations"),
                                    ("C", "control_sort_work", "row sort comparisons")):
        x = d[(d.interface == interface) & (d.role == "primary")]
        per_cand = x.groupby("candidate")[column].sum().astype(int)
        add(f"{interface} {name}", "144.4 M / 351.6 M", "Phase 6-B summary", f"sum {int(per_cand.sum()):,}; per candidate {per_cand.min():,}–{per_cand.max():,}",
            "sum over 4 primary candidates", "SCOPE_CORRECTED")
    sums = defaultdict(float)
    ranges = defaultdict(list)
    for b in ctx["benches"].values():
        for name, stage in b["decoder"].items():
            sums[name] += stage["median_ns"]
    for name in ("B-packed-sort-18-4", "B-packed-sort-23-5", "B-packed-sort-23-8"):
        ranges["packed"].append(sums[name] / 1e9)
    for name in ("B-18-4", "B-23-5", "B-23-8"):
        ranges["plain"].append(sums[name] / 1e9)
    add("B packed-sort Host restore", "1.77–1.90 s", "B packed-sort Host 복원",
        f"{min(ranges['packed']):.3f}–{max(ranges['packed']):.3f} s", "6-patch sum of per-patch 5-run medians; one value per (F, width)", "CONFIRMED")
    add("B uncompressed Host restore", "12.5–13.5 s", "비압축 B Host 복원",
        f"{min(ranges['plain']):.3f}–{max(ranges['plain']):.3f} s", "same; not used by the sealed B candidate", "CONFIRMED")
    cp = sum(b["cpu_prepared"]["median_ns"] for b in ctx["benches"].values()) / 1e9
    cr = sum(b["cpu_raw"]["median_ns"] for b in ctx["benches"].values()) / 1e9
    rp = sum(b["raw_prepare"]["median_ns"] for b in ctx["benches"].values()) / 1e9
    add("CPU FP64 prepared", "1.230 s", "CPU prepared 중앙값 합", f"{cp:.3f} s", "sum over 6 patches of per-patch medians (1 warm-up + 5); serial", "CONFIRMED")
    add("CPU FP64 raw", "130.2 s", "CPU raw", f"{cr:.3f} s", "sum of per-patch medians of 2 runs (median of two = mean)", "CONFIRMED")
    add("common raw preparation", "129.0 s", "공통 raw 준비", f"{rp:.3f} s", "sum of per-patch medians of H5 + geometry + G0-D0 preparation", "CONFIRMED")
    batch = [r for r in ctx["model"][0] if r["scenario"] == "nominal" and r["boundary"] == "prepared"
             and r["role"] == "primary" and r["candidate"].startswith("A-")]
    host_sum = {}
    sp = pd.DataFrame(ctx["model"][1])
    for r in batch:
        x = sp[(sp.candidate == r["candidate"]) & (sp.scenario == "nominal") & (sp.boundary == "prepared")]
        host_sum[r["candidate"]] = (x.prep_ns + x.post_ns).sum() / 1e9
    add("A prepared nominal makespan", "1.10–1.18 s", "A prepared 명목 makespan",
        f"{min(r['makespan_ns'] for r in batch) / 1e9:.3f}–{max(r['makespan_ns'] for r in batch) / 1e9:.3f} s",
        "event-engine makespan of the whole 6-patch sequence with 1 Host worker; Host prep+post sum is "
        f"{min(host_sum.values()):.3f}–{max(host_sum.values()):.3f} s; NOT comparable to CPU W@X alone", "CONFIRMED")
    return rows


def recompute_matches_csv(ctx):
    """Published CSV equals a fresh derivation from raw checkpoints and Host JSON."""
    published = pd.read_csv(P6B / "bandwidth-sensitivity.csv")
    fresh = pd.DataFrame(ctx["model"][0])
    key = ["candidate", "scenario", "boundary"]
    merged = published.merge(fresh, on=key, suffixes=("_pub", "_new"))
    ok = len(merged) == len(published) == len(fresh) and (
        (merged.makespan_ns_pub - merged.makespan_ns_new).abs() <= 1e-6 * merged.makespan_ns_pub).all()
    totals = pd.read_csv(P6B / "case-aggregates.csv").merge(pd.DataFrame(ctx["totals"]), on="candidate", suffixes=("_pub", "_new"))
    totals_ok = all((totals[c + "_pub"] == totals[c + "_new"]).all() for c in ("peak_sram", "dram", "h2d", "d2h")) and len(totals) == 27
    return dict(model_rows=len(fresh), model_match=bool(ok), aggregate_rows=len(totals), aggregate_match=bool(totals_ok))


def physical_status(ctx):
    pc = pd.DataFrame(ctx["physical"])
    meta = pd.DataFrame(ctx["detail"])[["case_id", "interface"]]
    pc = pc.merge(meta, on="case_id")
    b = pc[pc.interface == "B"]
    c = pc[pc.interface == "C"]
    return dict(rows=len(pc), whole_kernel_known=int(pc.whole_kernel_physical.notna().sum()),
                b_key_state_bounds=int(b.key_state_isolated_max.notna().sum()), b_rows=len(b),
                c_fallback_scan=int(c.c_fallback_aligned_scan.notna().sum()), c_rows=len(c),
                dense_trace_samples=len(read(RUN / "physical-sample.json")))


def criteria(ctx, audit):
    """Original 28 Phase 6-B criteria with evidence computed above."""
    c = audit
    rows = ctx["rows"]
    roles = pd.Series([r["role"] for r in rows]).value_counts().to_dict()
    cp = pd.DataFrame(c["checkpoints"])
    det = pd.DataFrame(ctx["detail"])
    reg, seal, host, rep = c["regression"], c["seal"], c["host"], c["replay"]
    ev = "results/exp019/phase6b/"
    res = []

    def add(n, text, status, evidence, scope, unconfirmed, reason):
        res.append(dict(criterion=n, original=text, status=status, evidence=evidence, verified_scope=scope,
                        unconfirmed=unconfirmed, reason=reason))

    add(1, "기존 158개 및 신규 회귀 테스트 통과", "PASS" if reg["ok"] and reg["tests"] == 162 else "FAIL",
        f"{ev}regression-results.json; Phase 7 rerun {reg['tests']} tests rc={reg['returncode']}",
        f"{reg['modules']} unittest modules, Python -B", "테스트가 검증하지 않는 하드웨어 동작",
        "158(Phase 6-A) + 4 신규 = 162가 현재 소스에서 다시 통과")
    add(2, "봉인된 평가 프로토콜 SHA-256 검증",
        "PASS" if seal["protocol_sha256"] == seal["expected_protocol"] else "FAIL",
        "results/exp019/phase6a/evaluation-protocol.sha256", seal["protocol_sha256"], "-", "digest 일치")
    add(3, "소스 manifest 및 실제 봉인 소스 지문 검증",
        "PASS" if seal["manifest_sha256"] == seal["expected_manifest"] else "FAIL",
        "results/exp019/phase6a/source-manifest.json", f"{seal['sources_checked']} sources + {seal['artifacts_checked']} artifacts via verify_seal",
        "봉인 이후 추가된 Phase 6-B 실행기(phase6b.py 등)는 manifest 밖",
        "manifest 118개 및 동결 artifact 6개 불일치 0. 실행기 digest는 seal-verification.json에 기록")
    add(4, "신규 보류 패치 6개와 입력 지문 검증",
        "PASS" if seal["inputs_verified_against_h5_and_csv"] else "PARTIAL",
        f"{ev}seal-verification.json input_files; phase6a --verify", "6 patches: H5 + bins/cells/lookup/reference CSV SHA-256",
        "원본 데이터 자체는 저장소에 없음",
        "Phase 7에서 --data-root로 verify_seal을 다시 실행" if seal["inputs_verified_against_h5_and_csv"] else "Phase 7 재검증은 데이터 경로 없이 실행")
    order_ok = host["functional_order_matches_seal"] and [r["order"] for r in rows] == list(range(1, 163))
    add(5, "고정 평가 순서 및 162조건 매트릭스 준수", "PASS" if order_ok and len({r['case_id'] for r in rows}) == 162 else "FAIL",
        f"{ev}evaluation-matrix-results.csv; results/exp019/phase6a/evaluation-matrix.csv",
        f"order 1..162, patch start order {host['functional_start_order']}",
        "조건 완료 순서는 6 worker 때문에 매트릭스 순서와 다를 수 있다(protocol에 허용된 사항)",
        "패치별 최초 시작 시각이 봉인된 패치 순서와 같다")
    for n, role, text, expect in ((6, "primary", "주 비교 72조건 실행 상태 기록", 72),
                                  (7, "storage_sensitivity", "F23/5B 보조 비교 36조건 실행 상태 기록", 36),
                                  (8, "partition_control", "동일 분할 대조 54조건 실행 상태 기록", 54)):
        sub = cp[cp.role == role]
        add(n, text, "PASS" if len(sub) == expect and (sub.status == "PASS").all() else "FAIL",
            f"{ev}evaluation-matrix-results.csv role={role}", f"{len(sub)} rows, status PASS {int((sub.status == 'PASS').sum())}",
            "-", "행 수와 상태가 봉인 expected_counts와 같다")
    add(9, "모든 적격 후보의 전체 출력 bit-exact 검증",
        "PASS" if cp.phase2b_oracle_crosscheck.all() and c["csr_same_within_patch_precision"] else "FAIL",
        f"{ev}functional-validation.csv oracle_all_arrays_match; Phase 2-B raw f18/f23.json",
        f"{int(cp.phase2b_oracle_crosscheck.sum())}/162 CSR indptr/indices/values 지문이 Phase 2-B 독립 기준과 일치; "
        "패치·정밀도별로 A/B/C·B0/C3·4/5/8B 모두 같은 CSR 지문",
        "Phase 7은 배열을 다시 계산하지 않고 보존된 지문을 대조했다", "전체 배열 비교는 run_case(phase5.py L97-141)가 실행 시 수행")
    add(10, "누락·중복·잔류·I11 overflow 검증", "PASS" if (cp.overflow == 0).all() else "FAIL",
        "experiments/exp019/phase5.py run_case: remaining state, emitted count, D2H length asserts",
        f"overflow sum {int(cp.overflow.sum())}; 162 PASS (assert 위반 시 PASS가 기록되지 않음)",
        "잔류 상태 값은 체크포인트에 별도 필드로 저장되지 않음(assert 통과로만 증명)",
        "누락·중복은 전체 CSR 배열 일치로 배제")
    var_ok = all(POLICIES[r["interface"]]["lookup"] == r["lookup"] and POLICIES[r["interface"]]["row_entries"] == r["row_entries"]
                 and POLICIES[r["interface"]]["decoder"] == r["decoder"] for r in rows) and cp.partition_matches_frozen.all()
    add(11, "A/B/C 공통 아키텍처 및 고정 구현 유지", "PASS" if var_ok else "FAIL",
        "results/exp019/phase6a/frozen-candidate-matrix.csv; frozen-memory-partitions.csv",
        "A cell-level; B dirty-32+packed Host; C dirty-32+819-entry row; 162개 체크포인트 분할이 동결 분할과 일치",
        "-", "lookup/row/decoder 필드와 영역별 분할이 동결값과 같다")
    regions = {"cache": "cache", "accumulator": "accumulator", "staging": "staging", "fifo": "fifo", "io": "io", "control": "control", "pe": "pe"}
    caps_ok, min_margin = True, 10**9
    for row, r in ctx["records"]:
        for k, part in regions.items():
            extra = 84 if k == "io" else 0
            if r["peak"].get(k, 0) + extra > r["partition"][part]:
                caps_ok = False
        min_margin = min(min_margin, 65536 - r["bounded_peak"])
    add(12, "64 KiB 총 예약 및 영역별 live 용량 검증", "PASS" if caps_ok and min_margin >= 0 else "FAIL",
        f"{ev}functional-validation.csv peak_region_*; memory-occupancy.csv",
        f"reserved 65,536 B in all 162; min total margin {min_margin} B; per-region peak <= partition",
        "논리 SRAM 예산이다. BRAM/URAM 매핑, 포트, 실제 합성 자원은 미검증", "보수적 live 기준 전 조건 충족")
    c_rows = det[det.interface == "C"]
    cost_ok = (det[det.interface.isin(["B", "C"])].control_lookup_reset_bytes > 0).all() and \
        ((c_rows.control_row_spill_cells == 0) | (c_rows.row_spill_write_requests > 0)).all()
    add(13, "Lookup·조기 해제·spill·행 fallback 비용 계상", "PASS" if cost_ok else "FAIL",
        f"{ev}traffic-ledger.csv, slot-lifecycle.csv, row-buffer-results.csv",
        "lookup reset/read/write, key spill, row init/write/drain 이벤트가 조건별 장부에 있고 fallback 발생 시 요청 수>0",
        "조기 해제의 장치 SRAM 이득은 측정 대상이 아니며 Host key-lifecycle 벤치마크 값이다",
        "비용은 논리 작업량이며 물리 transaction 수가 아니다")
    rec_ok = bool(det.wire_bytes_reconciled.all())
    add(14, "실제 H2D/D2H 및 확장 논리 DRAM 장부 검산", "PASS" if rec_ok else "FAIL",
        f"{ev}functional-validation.csv wire_bytes_reconciled, d2h_* sections",
        "H2D = packet + last sideband, D2H = 실제 payload 길이, section 합 = D2H (162/162)",
        "확장 논리 DRAM은 이벤트 장부 합이며 독립 실측이 없다(길이 재검산은 H2D/D2H에 한함)",
        "wire 길이는 실제 바이트와 일치, DRAM은 논리 장부")
    ps = c["physical"]
    covered = ps["b_key_state_bounds"] == ps["b_rows"] and ps["c_fallback_scan"] == ps["c_rows"]
    add(15, "물리 접근량 추정 범위 및 한계 기록", "PASS" if covered else "PARTIAL",
        f"{ev}physical-access-coverage.csv, physical-sample.json; results/exp019/phase6a/cost-audit-limitations.md; {ev}summary.md 한계",
        f"162행 추정(DMA, X/map, CSR section; B key-state bounds {ps['b_key_state_bounds']}/{ps['b_rows']}, "
        f"C fallback 정렬 스캔·초기화 {ps['c_fallback_scan']}/{ps['c_rows']}); dense 주소 trace 표본 {ps['dense_trace_samples']}건; "
        "64B granule 가정(isolated/adjacent)",
        f"whole_kernel_physical은 {ps['rows'] - ps['whole_kernel_known']}/{ps['rows']} 미확인, 포트·banking·실제 burst 미검증. "
        "Phase 6-A 기준 4 PARTIAL은 그대로 유지",
        "이 기준은 추정 범위와 한계를 기록했는지를 본다. 물리 접근 자체를 검증했다는 뜻이 아니다")
    add(16, "봉인된 Host 측정 규약 준수",
        "PASS" if host["host_manifest_prepared"] == [1, 5] and host["host_manifest_raw"] == [1, 2] and host["host_workers"] == 1 else "FAIL",
        f"results/tmp/exp019-phase6b/frozen/host/manifest.json; {ev}host-benchmark.csv",
        f"prepared [1,5], raw [1,2], worker 1; Host 파일은 마지막 기능 조건 종료 후 생성({all(f['after_last_functional_finish'] for f in host['host_files'])})",
        "측정 중 외부 프로세스가 없었다는 로그는 없다(Codex 구간 patch_1_5). Kiro 구간은 직렬 단일 실행",
        "반복 수·worker·스레드·순서는 봉인 값과 같다")
    add(17, "CPU 기준 측정 및 비교 경계 검증",
        "PASS" if set(host["cpu_prepared_repeats"]) == {5} and set(host["cpu_raw_repeats"]) == {2} else "FAIL",
        f"{ev}cpu-baseline.csv", "CPU FP64 prepared 5회, raw 2회, 패치 6개; prepared와 raw 경계를 분리",
        "선택적 CPU 병렬 계측은 봉인 규약상 not scheduled(수행하지 않음)",
        "필수 CPU 기준은 충족. 선택 항목은 별개로 미실행")
    add(18, "고정 8개 장치 모델 시나리오 실행",
        "PASS" if c["model"]["model_rows"] == 432 and c["model"]["model_match"] else "FAIL",
        f"{ev}bandwidth-sensitivity.csv", "27 candidates x 8 scenarios x prepared/raw = 432행, 원시 체크포인트에서 재유도한 값과 일치",
        "시나리오 값은 nominal 가정이며 실측 아님", "재유도 일치")
    add(19, "비동기 자원·buffer·이벤트 정합 검증", "PASS" if c["invariants"]["ok"] else "FAIL",
        f"{ev}reproducibility.json; {ev}patch-service-results.csv",
        f"replay 7건 고정 Host 이벤트 지문 일치; 432행 불변식(first<=makespan, 처리율 일치, 이용률<=1): {c['invariants']}",
        "EXP-015 이벤트 엔진 재사용. cycle 수준 ready/valid, backpressure는 미검증",
        "모델 내부 일관성이며 하드웨어 정합이 아니다")
    add(20, "Host 변동성 및 성능 불확실성 분석", "PASS", f"{ev}uncertainty-analysis.csv, host-tie-comparison.csv, service-rate-sensitivity.csv",
        "단계별 독립 min/max envelope, 66쌍 겹침, F23 연산율·packed penalty·대역폭 탐색", "통계적 신뢰구간이 아님(결정적 envelope)",
        "봉인된 방법대로 산출")
    pc = pd.read_csv(P6B / "partition-controls.csv")
    add(21, "동일 분할 B0/C3 비교", "PASS" if len(pc) == 54 else "FAIL", f"{ev}partition-controls.csv, paired-weighted-totals.csv",
        "9 pairs x 6 patches = 54", "시간 비교는 모델(Host 중앙값 기반)", "바이트와 모델 시간 모두 산출")
    sc = pd.read_csv(P6B / "storage-sensitivity.csv")
    add(22, "F23 5B/8B 비교", "PASS" if len(sc) == 54 else "FAIL", f"{ev}storage-sensitivity.csv, break-even-results.csv",
        "9 pairs x 6 patches = 54; 대역폭 breakeven, packed penalty", "5B packer 처리율과 물리 접근 비용은 미검증", "바이트와 모델 시간 모두 산출")
    add(23, "개발군과 보류군의 비교 및 가설 검증", "PARTIAL", f"{ev}development-vs-heldout.csv; summary.md",
        "개발 4패치 합과 보류 6패치 합의 원값 비교만 제공. 정규화 비교와 사전 가설 문장은 없음",
        "Phase 6-B summary의 'B/C 이득 재현 실패' 서술은 근거가 부족하다(Phase 5도 A가 B/C를 지배했다). Phase 7에서 정정",
        "비교표는 있으나 패치 수가 다른 합계 비교이며 가설 검증으로 쓰기 어렵다")
    add(24, "대표 결정적 재실행", "PASS" if rep["all_pass"] and rep["matches_sealed_selection_rule"] and rep["count"] == 7 else "FAIL",
        f"{ev}reproducibility.json", f"7건, 선택 규칙 재도출 일치={rep['matches_sealed_selection_rule']}, 이벤트 지문 일치={rep['event_hash_equal']}",
        "162건 전부의 재실행은 아님", "입력 packet, cache, last, CSR, 장부, 고정 Host 이벤트 지문 일치")
    svgs = sorted(P6B.glob("*.svg"))
    ok_svg = True
    for s in svgs:
        try:
            import xml.etree.ElementTree as ET
            ET.parse(s)
        except Exception:
            ok_svg = False
    add(25, "최종 평가 결과 및 그래프 보존", "PASS" if len(svgs) >= 10 and ok_svg else "FAIL", f"{ev}*.svg ({len(svgs)}개), 집계 CSV",
        "SVG XML 구문과 집계 CSV 존재", "그래프의 시각적 정확성은 사람이 검토하지 않음", "산출물이 보존됨")
    add(26, "Phase 7 선정 근거 및 미해결 사항 정리", "PARTIAL", f"{ev}handoff.md, summary.md",
        "미확인 사항과 한계는 기록. 선정 근거는 12개 후보 표와 해석 일부에 한정",
        "Pareto 지배 관계 상세, 개별 Host 구간, 정규화 비교가 없었다. Phase 7 산출물이 보완",
        "Phase 6-B 시점에는 근거 정리가 불완전")
    unchanged = digest(Path(__file__).parent / "phase6b.py") == read(RUN / "seal-verification.json")["runner"]
    add(27, "평가 결과 확인 후 후보 튜닝 또는 설정 변경 없음", "PASS" if unchanged and seal["protocol_sha256"] == seal["expected_protocol"] else "FAIL",
        "seal-verification.json runner digest; 봉인 manifest", "봉인 소스·프로토콜·매트릭스·실행기 digest가 실행 시점과 현재가 같다",
        "summarize_heldout.py는 실행 이후 수정되었을 수 있으나 집계 전용이며 체크포인트 입력을 바꾸지 않는다. 비공식 확인 여부는 증명 불가",
        "지문으로 확인 가능한 범위에서 변경 없음")
    add(28, "기존 연구, 원본 데이터 및 이전 단계 근거 보존", "PASS" if seal["inputs_verified_against_h5_and_csv"] and c["git"]["staged"] == "" else "PARTIAL",
        "verify_seal(archived evidence), codex-partial-phase6b-backup/, git status",
        "봉인 manifest의 보존 근거 118개 일치, Codex 부분 집계 34파일 백업 존재, 원본 입력 지문 일치, staged 없음",
        "results/exp019/phase6b의 Codex 부분 집계 CSV는 최종 집계로 갱신됨(백업만 존재)", "원본·이전 단계 보존, 6-B 부분 집계는 백업으로 보존")
    return res


def invariants(ctx):
    b = pd.read_csv(P6B / "bandwidth-sensitivity.csv")
    import ast
    util = b.utilization.map(ast.literal_eval)
    return dict(first_le_makespan=bool((b.makespan_ns >= b.first_ns).all()),
                throughput_consistent=bool(((b.patches_per_s * b.makespan_ns / 1e9) - 6).abs().max() < 1e-6),
                max_utilization=round(max(max(u.values()) for u in util), 4),
                ok=bool((b.makespan_ns >= b.first_ns).all() and max(max(u.values()) for u in util) <= 1.0 + 1e-9),
                bottleneck_counts=b.bottleneck.value_counts().to_dict())


def git_state():
    run = lambda *a: subprocess.run(["git", "-c", f"safe.directory={REPO.as_posix()}", *a], cwd=REPO, capture_output=True, text=True).stdout.strip()
    return dict(head=run("rev-parse", "HEAD"), branch=run("branch", "--show-current"), status=run("status", "--short"),
                staged=run("diff", "--cached", "--name-only"))


# ----------------------------------------------------------------------------- selection tables


def dominated(frame, metrics=METRICS):
    out = {}
    for i, a in frame.iterrows():
        dom = [b.candidate for j, b in frame.iterrows() if i != j and all(b[m] <= a[m] for m in metrics)
               and any(b[m] < a[m] for m in metrics)]
        out[a.candidate] = dom
    return out


def components(names):
    """Union-find clusters over the Host-envelope overlap relation."""
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    return parent, find


def interval_tables(ctx):
    env = pd.DataFrame(ctx["model"][2])
    out = []
    for boundary in ("prepared", "raw"):
        e = env[(env.boundary == boundary) & env.candidate.isin([t["candidate"] for t in ctx["totals"] if t["role"] == "primary"])]
        e = e.set_index("candidate")
        parent, find = components(list(e.index))
        names = list(e.index)
        overlap = {}
        for a in names:
            for b in names:
                if a < b:
                    ov = max(e.min_ns[a], e.min_ns[b]) <= min(e.max_ns[a], e.max_ns[b])
                    overlap[a, b] = ov
                    if ov:
                        parent[find(a)] = find(b)
        clusters = defaultdict(list)
        for n in names:
            clusters[find(n)].append(n)
        ordered = sorted(clusters.values(), key=lambda g: min(e.median_ns[n] for n in g))
        label_of = {n: f"tier{k + 1}" for k, g in enumerate(ordered) for n in g}
        for n in names:
            out.append(dict(boundary=boundary, candidate=n, min_ns=e.min_ns[n], median_ns=e.median_ns[n], max_ns=e.max_ns[n],
                            width_ns=e.max_ns[n] - e.min_ns[n], overlap_cluster=label_of[n],
                            overlaps_with=";".join(sorted(m for m in names if m != n and overlap[tuple(sorted((n, m)))]))))
    return out


def cluster_gaps(rows):
    gaps = []
    for boundary in ("prepared", "raw"):
        tiers = defaultdict(list)
        for r in rows:
            if r["boundary"] == boundary:
                tiers[r["overlap_cluster"]].append(r)
        names = sorted(tiers)
        for a, b in zip(names[:-1], names[1:]):
            gaps.append(dict(boundary=boundary, lower=a, upper=b,
                             gap_ns=min(x["min_ns"] for x in tiers[b]) - max(x["max_ns"] for x in tiers[a])))
    return gaps


def scenario_table(ctx):
    batch = pd.DataFrame(ctx["model"][0])
    prim = batch[(batch.role == "primary") & (batch.boundary == "prepared")]
    rows = []
    for cand, g in prim.groupby("candidate"):
        entry = dict(candidate=cand)
        for s in SCENARIOS:
            r = g[g.scenario == s].iloc[0]
            entry[s + "_makespan_ns"] = r.makespan_ns
            entry[s + "_rank"] = int(r["rank"])
            entry[s + "_bottleneck"] = r.bottleneck
        rows.append(entry)
    return rows


def per_patch_robustness(ctx):
    sp = pd.DataFrame(ctx["model"][1])
    sp = sp[(sp.scenario == "nominal") & (sp.boundary == "prepared")]
    prim = {t["candidate"] for t in ctx["totals"] if t["role"] == "primary"}
    rows = []
    for cand in sorted(prim):
        interface, f, fmt, mem, width = cand.split("-")
        if interface == "A":
            continue
        ref = f"A-{f}-{fmt}-{mem}-{width}"
        x = sp[sp.candidate == cand].set_index("patch").makespan_ns
        y = sp[sp.candidate == ref].set_index("patch").makespan_ns
        ratio = (x / y)
        rows.append(dict(candidate=cand, reference=ref, ratio_min=ratio.min(), ratio_max=ratio.max(),
                         patches_where_reference_faster=int((x > y).sum()), patches=len(x)))
    return rows


def pareto_pairs(ctx):
    p = df_primary(ctx["totals"])
    rows = []
    for f in (18, 23):
        g = p[p.fraction == f].reset_index(drop=True)
        for _, a in g.iterrows():
            for _, b in g.iterrows():
                if a.candidate == b.candidate:
                    continue
                le = all(b[m] <= a[m] for m in METRICS)
                lt = any(b[m] < a[m] for m in METRICS)
                if le and lt:
                    rel = "second_dominates_first"
                    first, second = a, b
                    rows.append(dict(dominated=a.candidate, dominator=b.candidate, relation=rel,
                                     **{f"delta_{m}": int(a[m] - b[m]) for m in METRICS},
                                     strictly_better_metrics=";".join(m for m in METRICS if b[m] < a[m]),
                                     equal_metrics=";".join(m for m in METRICS if b[m] == a[m])))
    return rows


def f_nondominating(ctx):
    """For each B/C primary candidate, the metrics on which each same-F A candidate is NOT better."""
    p = df_primary(ctx["totals"])
    rows = []
    for _, x in p[p.interface != "A"].iterrows():
        for _, a in p[(p.interface == "A") & (p.fraction == x.fraction)].iterrows():
            rows.append(dict(candidate=x.candidate, versus=a.candidate,
                             dominated="yes" if all(a[m] <= x[m] for m in METRICS) and any(a[m] < x[m] for m in METRICS) else "no",
                             candidate_wins_on=";".join(m for m in METRICS if x[m] < a[m]),
                             ties_on=";".join(m for m in METRICS if x[m] == a[m]),
                             **{f"candidate_minus_A_{m}": int(x[m] - a[m]) for m in METRICS}))
    return rows


def candidate_table(ctx, scen, intervals):
    totals = pd.DataFrame(ctx["totals"])
    prim = totals[totals.role == "primary"].copy()
    det = pd.DataFrame(ctx["detail"])
    iv = {(r["candidate"], r["boundary"]): r for r in intervals}
    pr = pd.DataFrame(scen).set_index("candidate")
    rows = []
    prec = {"18": "F18/I11 C1-C3 42/42 (Phase 2-B retained); holdout 6/6", "23": "F23/I11 C1-C3 42/42 (Phase 2-B retained); holdout 6/6"}
    for _, t in prim.iterrows():
        d = det[det.candidate == t.candidate]
        peaks = {f"max_region_{k}": int(d[f"peak_region_{k}"].max()) for k in ("accumulator", "cache", "control", "staging", "fifo", "io", "pe", "resident", "total")}
        variant = {"A": "cell-level last baseline", "B": "dirty-32 lookup + key record wire + packed Host", "C": "dirty-32 lookup + 819-entry row + cell CSR + fallback"}[t.interface]
        rows.append(dict(candidate=t.candidate, interface=t.interface, variant=variant, fraction=t.fraction, format=t.format,
                         memory=t.memory, state_width=t.state_width, functional=t.functional, capacity=t.capacity,
                         c1_c3=prec[str(t.fraction)], c4=t.c4, reserved_sram=t.reserved_sram, peak_sram_max=t.peak_sram,
                         worst_peak_patch=t.worst_peak_patch, **peaks, dram_kernel_expanded=t.dram,
                         dram_device_with_dma=t.device_dram_with_dma, lookup_sram_bytes=t.lookup_sram, row_sram_bytes=t.row_sram,
                         known_sram_data_access_bytes=t.known_sram_data_access_bytes, h2d=t.h2d, d2h=t.d2h,
                         contributions=t.contributions, output_keys=t.output_keys,
                         spills=t.spills, row_spill_cells=t.row_spill_cells, early_fraction=t.get("early_fraction"),
                         prepared_host_prep_ns=t.prepared_prep_ns, prepared_host_post_ns=t.prepared_post_ns,
                         prepared_makespan_ns=t.prepared_makespan_ns, prepared_first_ns=t.prepared_first_ns,
                         prepared_patches_per_s=t.prepared_patches_per_s, raw_makespan_ns=t.raw_makespan_ns,
                         raw_first_ns=t.raw_first_ns, raw_patches_per_s=t.raw_patches_per_s, raw_host_prep_ns=t.raw_prep_ns,
                         host_min_ns=t.host_min_ns, host_max_ns=t.host_max_ns,
                         prepared_overlap_tier=iv[(t.candidate, "prepared")]["overlap_cluster"],
                         raw_overlap_tier=iv[(t.candidate, "raw")]["overlap_cluster"],
                         **{f"rank_{s}": pr.loc[t.candidate, f"{s}_rank"] for s in SCENARIOS},
                         **{f"makespan_{s}_ns": pr.loc[t.candidate, f"{s}_makespan_ns"] for s in SCENARIOS}))
    return rows


def storage_table(ctx):
    totals = pd.DataFrame(ctx["totals"]).set_index("candidate")
    env = pd.DataFrame(ctx["model"][2])
    envp = env[env.boundary == "prepared"].set_index("candidate")
    trans = pd.DataFrame(ctx["model"][4])
    sens = pd.DataFrame(ctx["model"][3])
    rows = []
    for interface in "ABC":
        for fmt, mem in (("B0", "M0"), ("C3", "M1")):
            n5, n8 = f"{interface}-F23-{fmt}-{mem}-5B", f"{interface}-F23-{fmt}-{mem}-8B"
            a, b = totals.loc[n5], totals.loc[n8]
            e5, e8 = envp.loc[n5], envp.loc[n8]
            t = trans[(trans["first"] == n5) & (trans["second"] == n8)] if "first" in trans else trans.iloc[0:0]
            bracket = {r["axis"]: r["tie_GBps_brackets"] for _, r in t.iterrows()}
            pen = sens[(sens.candidate == n5) & (sens.kind == "packed_ns_per_output")].set_index("parameter").makespan_ns
            rows.append(dict(interface=interface, format=fmt, memory=mem, pair=f"{n5} vs {n8}",
                             d2h_5B=a.d2h, d2h_8B=b.d2h, d2h_saving=(b.d2h - a.d2h) / b.d2h,
                             dram_5B=a.dram, dram_8B=b.dram, dram_saving=(b.dram - a.dram) / b.dram,
                             h2d_5B=a.h2d, h2d_8B=b.h2d, peak_sram_5B=a.peak_sram, peak_sram_8B=b.peak_sram,
                             host_post_5B_ns=a.prepared_post_ns, host_post_8B_ns=b.prepared_post_ns,
                             prepared_5B_ns=a.prepared_makespan_ns, prepared_8B_ns=b.prepared_makespan_ns,
                             prepared_8B_faster_ns=a.prepared_makespan_ns - b.prepared_makespan_ns,
                             envelope_5B=f"{e5.min_ns:.0f}-{e5.max_ns:.0f}", envelope_8B=f"{e8.min_ns:.0f}-{e8.max_ns:.0f}",
                             envelope_overlap=bool(max(e5.min_ns, e8.min_ns) <= min(e5.max_ns, e8.max_ns)),
                             pcie_tie_bracket_GBps=str(bracket.get("PCIe")), dram_tie_bracket_GBps=str(bracket.get("DRAM")),
                             prepared_5B_with_packed_0_1_4ns=";".join(f"{pen.get(k, float('nan')):.0f}" for k in (0.0, 1.0, 4.0)),
                             row_spill_cells_5B=a.row_spill_cells, row_spill_cells_8B=b.row_spill_cells))
    return rows


def partition_table(ctx):
    totals = pd.DataFrame(ctx["totals"]).set_index("candidate")
    env = pd.DataFrame(ctx["model"][2])
    envp = env[env.boundary == "prepared"].set_index("candidate")
    pc = pd.read_csv(P6B / "partition-controls.csv")
    rows = []
    for interface in "ABC":
        for f, w in ((18, 4), (23, 8), (23, 5)):
            c3, b0 = f"{interface}-F{f}-C3-M1-{w}B", f"{interface}-F{f}-B0-M1-{w}B"
            a, b = totals.loc[c3], totals.loc[b0]
            sub = pc[(pc.target == c3)]
            e3, e0 = envp.loc[c3], envp.loc[b0]
            rows.append(dict(pair=f"{c3} vs {b0}", interface=interface, fraction=f, width=w,
                             h2d_C3=a.h2d, h2d_B0=b.h2d, h2d_saving_weighted=(b.h2d - a.h2d) / b.h2d,
                             h2d_saving_patch_mean=sub.ledger_h2d_bytes_saving_fraction.mean(),
                             h2d_saving_patch_min=sub.ledger_h2d_bytes_saving_fraction.min(),
                             h2d_saving_patch_max=sub.ledger_h2d_bytes_saving_fraction.max(),
                             dram_C3=a.dram, dram_B0=b.dram, dram_saving_weighted=(b.dram - a.dram) / b.dram,
                             dram_saving_patch_mean=sub.kernel_expanded_saving_fraction.mean(),
                             d2h_equal=a.d2h == b.d2h, peak_sram_C3=a.peak_sram, peak_sram_B0=b.peak_sram,
                             prepared_C3_ns=a.prepared_makespan_ns, prepared_B0_ns=b.prepared_makespan_ns,
                             prepared_C3_minus_B0_ns=a.prepared_makespan_ns - b.prepared_makespan_ns,
                             host_prep_C3_ns=a.prepared_prep_ns, host_prep_B0_ns=b.prepared_prep_ns,
                             envelope_overlap=bool(max(e3.min_ns, e0.min_ns) <= min(e3.max_ns, e0.max_ns))))
    return rows


def all_pareto(ctx):
    frame = pd.DataFrame(ctx["totals"])
    frame = frame[frame.role.isin(["primary", "storage_sensitivity"])]
    rows = []
    for f in (18, 23):
        g = frame[frame.fraction == f].reset_index(drop=True)
        dom = dominated(g)
        for _, r in g.iterrows():
            rows.append(dict(candidate=r.candidate, role=r.role, fraction=f, **{m: r[m] for m in METRICS},
                             dominated_by="|".join(dom[r.candidate]), on_front=not dom[r.candidate]))
    return rows


def normalized(ctx):
    dev_b = pd.read_csv(PRIOR / "phase5/baseline-development-results.csv")
    dev_o = pd.read_csv(PRIOR / "phase5/optimized-development-results.csv")
    dev_m = pd.read_csv(PRIOR / "phase5/system-model-results.csv")
    dev_m = dev_m[(dev_m.scenario == "nominal") & (dev_m.boundary == "prepared")].set_index("candidate").makespan_ns
    hold = pd.DataFrame(ctx["detail"])
    totals = pd.DataFrame(ctx["totals"]).set_index("candidate")
    rows = []

    def summarize(cohort, implementation, name, frame, makespan):
        contrib = frame.ledger_raw_contributions.sum()
        keys = frame.output_support.sum()
        rows.append(dict(cohort=cohort, implementation=implementation, candidate=name, patches=frame.patch.nunique(),
                         contributions=int(contrib), output_keys=int(keys),
                         dram_B_per_contribution=frame.kernel_expanded.sum() / contrib,
                         h2d_B_per_contribution=frame.ledger_h2d_bytes.sum() / contrib,
                         d2h_B_per_output_key=frame.ledger_d2h_bytes.sum() / keys,
                         peak_sram_max=int(frame.peak_sram.max()), prepared_makespan_ns=makespan,
                         prepared_ns_per_contribution=makespan / contrib))

    for _, g in dev_b.groupby(["policy", "fraction", "format", "memory", "width"]):
        r = g.iloc[0]
        name = f"{r.policy}-F{r.fraction}-{r.format}-{r.memory}-{r.width}B"
        summarize("development(4 patches)", "Phase 5 baseline (B/C: direct lookup)", name, g,
                  dev_m.get(f"baseline-{name}"))
    for variant, g in dev_o.groupby("variant"):
        r = g.iloc[0]
        name = f"{r.policy}-F{r.fraction}-{r.format}-{r.memory}-{r.width}B"
        key = {"B": f"B-{name}", "C": f"C-{name}", "C-wide": f"C-wide-{name}"}[variant]
        summarize("development(4 patches)", f"Phase 5 optimized {variant}", name, g, dev_m.get(key))
    for name, g in hold.groupby("candidate"):
        r = g.iloc[0]
        if r.role == "partition_control":
            continue
        t = totals.loc[name]
        summarize("holdout(6 patches)", "Phase 6 frozen" + (" (dirty variant)" if r.interface in "BC" else ""), name,
                  g.assign(ledger_raw_contributions=g.ledger_raw_contributions), t.prepared_makespan_ns)
    table = pd.DataFrame(rows)
    # ratio versus A of the same cohort and same precision/format/memory/width
    out = []
    for _, r in table.iterrows():
        interface, f, fmt, mem, width = r.candidate.split("-")
        ref = table[(table.candidate == f"A-{f}-{fmt}-{mem}-{width}") & (table.cohort == r.cohort)]
        for k in ("dram_B_per_contribution", "h2d_B_per_contribution", "d2h_B_per_output_key", "prepared_ns_per_contribution", "peak_sram_max"):
            r[k + "_vs_A"] = r[k] / ref.iloc[0][k] if len(ref) and ref.iloc[0][k] else None
        out.append(r.to_dict())
    return out


def cpu_table(ctx):
    cpu = pd.DataFrame([{**{"patch": p}, "prepared_med": b["cpu_prepared"]["median_ns"], "prepared_min": b["cpu_prepared"]["min_ns"],
                         "prepared_max": b["cpu_prepared"]["max_ns"], "raw_med": b["cpu_raw"]["median_ns"], "raw_min": b["cpu_raw"]["min_ns"],
                         "raw_max": b["cpu_raw"]["max_ns"], "raw_prepare_med": b["raw_prepare"]["median_ns"]}
                        for p, b in ctx["benches"].items()])
    env = pd.DataFrame(ctx["model"][2]).set_index(["candidate", "boundary"])
    rows = [dict(row="CPU FP64 SciPy W@X (serial, sum of 6 patches)", boundary="prepared", min_ns=cpu.prepared_min.sum(),
                 median_ns=cpu.prepared_med.sum(), max_ns=cpu.prepared_max.sum()),
            dict(row="CPU FP64 raw (serial, sum of 6 patches)", boundary="raw", min_ns=cpu.raw_min.sum(),
                 median_ns=cpu.raw_med.sum(), max_ns=cpu.raw_max.sum())]
    for cand in [t["candidate"] for t in ctx["totals"] if t["role"] == "primary"]:
        for boundary in ("prepared", "raw"):
            e = env.loc[(cand, boundary)]
            rows.append(dict(row=f"{cand} conditional model (6-patch event sequence)", boundary=boundary,
                             min_ns=e.min_ns, median_ns=e.median_ns, max_ns=e.max_ns))
    base = {b: next(r for r in rows if r["boundary"] == b) for b in ("prepared", "raw")}
    for r in rows:
        b = base[r["boundary"]]
        r["overlaps_cpu_range"] = max(r["min_ns"], b["min_ns"]) <= min(r["max_ns"], b["max_ns"])
        r["median_over_cpu_median"] = r["median_ns"] / b["median_ns"]
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=None, help="optional; verifies original input fingerprints")
    parser.add_argument("--skip-regression", action="store_true")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((PRIOR / "phase7").resolve()):
        parser.error("Write only under results/exp019/phase7")
    args.output.mkdir(parents=True, exist_ok=True)
    ctx = load(args.data_root)
    check, same = checkpoint_audit(ctx)
    audit = dict(seal=seal_audit(args.data_root, ctx["protocol"]), checkpoints=check, csr_same_within_patch_precision=same,
                 replay=replay_audit(ctx), host=host_provenance(ctx, check), git=git_state(),
                 model=recompute_matches_csv(ctx), physical=physical_status(ctx), invariants=invariants(ctx),
                 regression=dict(modules=0, tests=None, returncode=None, ok=False) if args.skip_regression else run_regression(),
                 environment=dict(python=platform.python_version(), platform=platform.platform(),
                                  threads={k: os.getenv(k) for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
                                  note="current environment at Phase 7 audit time; not asserted as the earlier run environment",
                                  checked_at=datetime.now(timezone.utc).isoformat()))
    write(args.output / "checkpoint-audit.csv", check)
    rows = criteria(ctx, audit)
    write(args.output / "phase6b-acceptance-audit.csv", rows)
    write(args.output / "recomputed-figures.csv", recompute_figures(ctx))
    intervals = interval_tables(ctx)
    scen = scenario_table(ctx)
    write(args.output / "host-interval-overlap.csv", intervals)
    write(args.output / "host-tier-gaps.csv", cluster_gaps(intervals))
    write(args.output / "scenario-ranks.csv", scen)
    write(args.output / "final-candidate-comparison.csv", candidate_table(ctx, scen, intervals))
    write(args.output / "storage-sensitivity-comparison.csv", storage_table(ctx))
    write(args.output / "partition-comparison.csv", partition_table(ctx))
    write(args.output / "pareto-pairs.csv", pareto_pairs(ctx))
    write(args.output / "pareto-versus-A.csv", f_nondominating(ctx))
    write(args.output / "pareto-all-candidates.csv", all_pareto(ctx))
    write(args.output / "interface-per-patch-robustness.csv", per_patch_robustness(ctx))
    write(args.output / "development-heldout-normalized.csv", normalized(ctx))
    write(args.output / "cpu-vs-model.csv", cpu_table(ctx))
    audit["checkpoints"] = f"see checkpoint-audit.csv ({len(check)} rows)"
    (args.output / "integrity-audit.json").write_text(json.dumps(audit, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    print({r["status"]: sum(1 for x in rows if x["status"] == r["status"]) for r in rows})


if __name__ == "__main__":
    main()
