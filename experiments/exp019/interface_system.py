"""Conditional system plumbing for B/C with explicit interface operations."""
import json

from experiments.exp015.async_model import Job, Policy, simulate
from experiments.exp015.model import device_service, validate_ledger

from .integrated_system import CONFIG


def events(demand,policy,fraction,width,peak,stats,prep_ns,post_ns):
    validate_ledger(demand)
    params={k:v["value"] for k,v in json.loads(CONFIG.read_text(encoding="utf-8"))["scenarios"]["nominal"].items()}
    # Expanded scope is applied uniformly to A/B/C, including miss map probes.
    row=demand.copy()
    row["kernel_bytes"]+=row["map_lookup_bytes"]
    row["kernel_including_map_sensitivity"]=row["kernel_bytes"]
    row["kernel_bytes"]-=row["map_lookup_bytes"]
    if policy=="B":
        row["cells"]=-1  # No device CSR row pointers; row-retire service is separate.
    svc=device_service(row,params,traffic="map")
    work={"last_bits": demand["active_contributions"] if policy!="A" else 0,
          "lookup_and_slot":sum(stats.get(k,0) for k in ("lookup_reads","lookup_writes","slot_state_reads",
                                                        "slot_state_writes","free_ops","fifo_ops")),
          "lookup_reset_bytes":stats.get("lookup_reset_bytes",0),
          "row_traffic_bytes":stats.get("row_write",0)+stats.get("row_read",0),
          "sort_work":stats.get("sort_work",0)}
    # Diagnostic rates exercise the path, with no hardware calibration.
    ops=work["last_bits"]+work["lookup_and_slot"]+work["sort_work"]
    increment=ops+work["lookup_reset_bytes"]/8+work["row_traffic_bytes"]/8
    i,o=svc["ingress"],svc["egress"]
    times=(prep_ns,i["staging_ns"],i["total_ns"]-i["staging_ns"],svc["kernel_ns"]+increment,
           o["staging_ns"],o["total_ns"]-o["staging_ns"],post_ns)
    cap=demand["h2d_bytes"]+demand["d2h_bytes"]
    jobs=[Job(f"{policy}-{x}",times,demand["h2d_bytes"],demand["d2h_bytes"],peak,65536,
              demand["active_contributions"],demand["output_nnz"],i["link_ns"],o["link_ns"],
              i["dram_ns"],svc["services_ns"]["dram"],o["dram_ns"],f"{policy}/F{fraction}/{width}")
          for x in range(2)]
    result=simulate(jobs,Policy("shared",1,cap,cap,65536,False,True))
    return {"work":work,"diagnostic_increment_ns":increment,"simulation":result,
            "rates":"borrowed EXP-015 nominal + illustrative 1 ns/op and 8 B/ns on-chip reset/row"}
