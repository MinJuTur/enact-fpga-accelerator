"""Feed actual Route-B demands to the existing shared one-slot event engine."""
from pathlib import Path
import json

from experiments.exp015.async_model import Job, Policy, simulate
from experiments.exp015.model import device_service, validate_ledger


CONFIG=Path(__file__).resolve().parents[1]/"exp015/phase3_assumptions.json"


def system(demands, fraction, width, peak, host_ns, post_ns):
    validate_ledger(demands)
    params={k:v["value"] for k,v in json.loads(CONFIG.read_text(encoding="utf-8"))["scenarios"]["nominal"].items()}
    # F23 borrows the rates solely to test the event plumbing.
    service=device_service(demands,params)
    ingress,egress=service["ingress"],service["egress"]
    durations=(host_ns,ingress["staging_ns"],ingress["total_ns"]-ingress["staging_ns"],
               service["kernel_ns"],egress["staging_ns"],egress["total_ns"]-egress["staging_ns"],post_ns)
    jobs=[Job(f"patch_3_2-{i}",durations,demands["h2d_bytes"],demands["d2h_bytes"],peak,
              65536,demands["active_contributions"],demands["output_nnz"],
              ingress["link_ns"],egress["link_ns"],ingress["dram_ns"],service["services_ns"]["dram"],
              egress["dram_ns"],f"F{fraction}/I11/{width}B A canonical CSR") for i in range(2)]
    cap=demands["h2d_bytes"]+demands["d2h_bytes"]
    events=simulate(jobs,Policy("shared",1,cap,cap,65536,False,True))
    return {"service":service,"events":events,
            "rate_evidence":"EXP-015 nominal assumptions" if fraction==18 else
            "EXP-015 borrowed rates for topology diagnostic; F23 rates unknown",
            "host_prepared_ns":host_ns,"host_post_ns":post_ns,
            "buffer_capacity_bytes":cap,"copies":2}
