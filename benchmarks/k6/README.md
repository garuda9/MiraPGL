# k6 Load Tests — MiraPGL Policy Services (Stage 3)

Reproducible load profile for the blueprint policy services and the
safe-checkout storefront. `k6` is **not bundled** with MiraPGL; install it
from <https://k6.io> to reproduce these numbers.

## Targets (published acceptance thresholds)

| Metric | Target | Enforced by |
|---|---|---|
| Throughput | > 200 requests/sec | `http_reqs` threshold |
| p95 latency | < 20 ms | `http_req_duration` threshold |
| p99 tail latency | < 50 ms | `http_req_duration` threshold |
| Correctness under load | > 99% approved on canonical request | `mirapgl_approved_rate` threshold |
| Error rate | < 0.1% | `http_req_failed` threshold |
| Memory curve (soak) | flat after warm-up — no unbounded growth | manual read of `/metrics` + RSS at 2m intervals during soak |

## Smoke profile (default, ~3 minutes)

```bash
python blueprints/marketplace-order-guard/server.py &   # service on 8080
k6 run benchmarks/k6/storefront_load.js
```

## Soak profile (30 minutes, memory-curve observation)

```bash
# sample RSS + /metrics every 120s while the soak runs:
k6 run -e PROFILE=soak benchmarks/k6/storefront_load.js
```

During the soak, record `policy_evaluation_latency_seconds_count`,
`policy_evaluations_total`, and process RSS every 2 minutes. The memory
target is a curve that flattens after warm-up (no monotonic growth);
budget-cap enforcement in the policy engine bounds per-request memory by
construction.

The script targets the Python policy services. The native daemon uses a
different request (`POST /v1/evaluate` with a `source` field), so it needs its
own script; `benchmarks/head_to_head.py` measures it today.

Build status: the k6 script ships complete but was **not executed** in the
V19 environment (k6 not installed); latency/throughput numbers from the
harness that *was* executed are in `benchmarks/head_to_head.py` output and
the V19 ledger rows in `docs/instructions.md`.
