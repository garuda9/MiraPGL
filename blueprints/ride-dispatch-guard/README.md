# Blueprint: `ride-dispatch-guard`

Production-pattern policy microservice isolating ride-dispatch invariants inside a static, SHA-256-verified MiraPGL policy: pickup ETA uncertainty intervals (`min +- tol`), hard surge-multiplier cap (`[1.0, 2.0]`), driver battery floor (`>= 20 pct`), cancellation-fee contracts, pickup distance bounds (`km`), deterministic dispatch scoring, and a bounded compute budget.

## Architecture Boundaries

- **MiraPGL owns:** static policy rules (`policy.mj`), dimensional checks (`min`, `km`, `pct`), worst-case `+-` ETA bounds, `require` / `ensure` contracts, deterministic dispatch score, and non-catchable `budget` caps.
- **Host stack owns:** HTTP routing, strict JSON schema validation, driver/rider persistence, maps and routing, payments, queues, auth, and mobile UI.
- **No dynamic policy code generation:** `server.py` loads `policy.mj` once, verifies its SHA-256 pin, runs static safety analysis, and invokes the static `evaluate(req)` function in-process through the reference interpreter or bytecode VM. Request values are passed as data arguments; no temp `.mj` is generated per request.

See [ARCHITECTURE.md](ARCHITECTURE.md) for request flow, schema, scoring formula, and boundaries.

## Verify

    python mirapgl.py check blueprints/ride-dispatch-guard/policy.mj
    python mirapgl.py test blueprints/ride-dispatch-guard/policy.mj
    python -m unittest blueprints/ride-dispatch-guard/tests/test_policy.py -v
    python blueprints/ride-dispatch-guard/bench.py 50

## Run Locally

    python blueprints/ride-dispatch-guard/server.py

- Health check: `GET http://127.0.0.1:8080/health`
- Dispatch guard: `POST http://127.0.0.1:8080/v1/rides/dispatch`

Container (build context is the repository root):

    docker build -f blueprints/ride-dispatch-guard/Dockerfile -t mirapgl-ride-dispatch-guard .
    docker run --rm -p 8080:8080 mirapgl-ride-dispatch-guard

## One-Command Verification

    python blueprints/verify_all.py ride-dispatch-guard

## Benchmark Scope

`bench.py` measures in-process interpreter and bytecode-VM policy call latency (`p50`/`p95`/`p99`, throughput, `tracemalloc` peak). Native Rust numbers are reported only when `rustc`/`cargo` or a prebuilt native runtime is available; otherwise the line is marked `UNAVAILABLE`. Native numbers are subprocess end-to-end wall time, not resident-call latency.

## Deterministic Dispatch Score

    score = eta.max(min) * 2.0
          + surge_multiplier * 15.0
          + pickup_distance_km * 1.5
          + (100.0 - driver_battery_pct) * 0.2

The score is computed by MiraPGL inside the static policy, so identical request fields produce identical scores on interpreter and VM.
