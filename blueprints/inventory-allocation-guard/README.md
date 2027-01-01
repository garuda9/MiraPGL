# Blueprint: `inventory-allocation-guard`

Production-pattern policy microservice isolating inventory invariants inside a static, SHA-256-verified MiraPGL policy: zero-oversell stock reservation invariants, markdown margin floor, warehouse lead-time uncertainty intervals (`hr +- tol`), restock trigger thresholds, and a bounded compute budget.

## Architecture Boundaries

- **MiraPGL owns:** static policy rules (`policy.mj`), integer stock invariants, margin floor calculations, dimensional lead-time checks (`hr`), worst-case `+-` interval bounds, and non-catchable `budget` caps.
- **Host stack owns:** HTTP routing, strict JSON schema validation, stock/reservation persistence (PostgreSQL/Redis), warehouse systems, order queues, auth, and storefront UI.
- **No dynamic policy code generation:** `server.py` loads `policy.mj` once, verifies its SHA-256 pin, runs static safety analysis, and invokes the static `evaluate(req)` function in-process through the reference interpreter or bytecode VM. Request values are passed as data arguments; no temp `.mj` is generated per request.

See [ARCHITECTURE.md](ARCHITECTURE.md) for flow, schema, and boundaries.

## Verify

    python mirapgl.py check blueprints/inventory-allocation-guard/policy.mj
    python mirapgl.py test blueprints/inventory-allocation-guard/policy.mj
    python -m unittest blueprints/inventory-allocation-guard/tests/test_policy.py -v
    python blueprints/inventory-allocation-guard/bench.py 50

## Run Locally

    python blueprints/inventory-allocation-guard/server.py

- Health check: `GET http://127.0.0.1:8080/health`
- Allocate inventory: `POST http://127.0.0.1:8080/v1/inventory/allocate`

Container (build context is the repository root):

    docker build -f blueprints/inventory-allocation-guard/Dockerfile -t mirapgl-inventory-allocation-guard .
    docker run --rm -p 8080:8080 mirapgl-inventory-allocation-guard

## One-Command Verification

    python blueprints/verify_all.py inventory-allocation-guard

## Benchmark Scope

`bench.py` measures in-process interpreter and bytecode-VM policy call latency (`p50`/`p95`/`p99`, throughput, `tracemalloc` peak). Native Rust numbers are reported only when `rustc`/`cargo` or a prebuilt native runtime is available; otherwise the line is marked `UNAVAILABLE`. Native numbers are subprocess end-to-end wall time, not resident-call latency.

## Boundary Note

The policy asserts `requested_units <= on_hand_units - reserved_units` and returns the remaining-stock/restock decision. The host must perform the actual atomic database reservation after approval; a policy approval alone does not mutate stock.
