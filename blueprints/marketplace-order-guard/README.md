# Blueprint: `marketplace-order-guard`

Production-pattern policy microservice isolating high-stakes checkout invariants inside a static, SHA-256-verified MiraPGL policy: subtotal/discount/refund contracts, net-total floor, `kg` parcel mass limits, `hr` ETA uncertainty intervals, and a bounded compute budget.

## Architecture Boundaries

- **MiraPGL owns:** static policy rules (`policy.mj`), dimensional unit checks (`kg`, `hr`), worst-case `+-` interval bounds, `require` / `ensure` contracts, and non-catchable `budget` caps.
- **Host stack owns:** HTTP routing, strict JSON schema validation, authentication, PostgreSQL/Redis persistence, payment gateways (Stripe/Razorpay), queues, and frontend UI.
- **No dynamic policy code generation:** `server.py` loads `policy.mj` once, verifies its SHA-256 pin, runs static safety analysis, and invokes the static `evaluate(req)` function in-process through the reference interpreter or bytecode VM. Request values are passed as data arguments; no request value is ever interpolated into `.mj` source and no temp `.mj` is created per request.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the request flow, invariants, error model, and scope boundaries.

## Verify

    python mirapgl.py check blueprints/marketplace-order-guard/policy.mj
    python mirapgl.py test blueprints/marketplace-order-guard/policy.mj
    python -m unittest blueprints/marketplace-order-guard/tests/test_policy.py -v
    python blueprints/marketplace-order-guard/bench.py 50

## Run Locally

    python blueprints/marketplace-order-guard/server.py

- Health check: `GET http://127.0.0.1:8080/health`
- Validate order: `POST http://127.0.0.1:8080/v1/orders/validate`

Container (build context is the repository root):

    docker build -f blueprints/marketplace-order-guard/Dockerfile -t mirapgl-marketplace-order-guard .
    docker run --rm -p 8080:8080 mirapgl-marketplace-order-guard
    curl http://127.0.0.1:8080/health

## One-Command Verification

    python blueprints/verify_all.py marketplace-order-guard

## Benchmark Scope

`bench.py` measures in-process interpreter and bytecode-VM policy call latency (`p50`/`p95`/`p99`, throughput, `tracemalloc` peak) on the exact static policy. Native Rust numbers are reported only when `rustc`/`cargo` or a prebuilt `native/mirapgl-rs` binary is available; otherwise the line is explicitly marked `UNAVAILABLE`. Native numbers are subprocess end-to-end wall time, not resident-call latency.

## Known Scope Note

This reference service evaluates policies in-process behind per-engine locks and is intended for a single-process policy sidecar/reference deployment. For high-RPS multi-worker production traffic, use the compiled Rust backend / native runtime behind the same static policy API rather than interpreting Python per request. Host persistence and payment effects are intentionally out of scope and must only be committed after a `200` approved response.
