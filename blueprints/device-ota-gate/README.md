# Blueprint: `device-ota-gate`

Production-pattern policy microservice isolating firmware-over-the-air (OTA) gating invariants inside a static, SHA-256-verified MiraPGL policy: SHA-256 staging gate, battery-energy minimum (`Wh`), charger/load power envelope (`W`), sensor voltage uncertainty bounds (`V`), thermal envelope (`degC`), and a bounded compute budget.

## Architecture Boundaries

- **MiraPGL owns:** static policy rules (`policy.mj`), SHA-256 manifest/staging verification via `sha256_hash`, dimensional checks (`Wh`, `W`, `V`, `degC`), worst-case `+-` voltage interval bounds, temperature min/max envelope, and non-catchable `budget` caps.
- **Host stack owns:** HTTP routing, strict JSON schema validation, firmware artifact storage/CDN, device registry and fleet rollout orchestration, telemetry ingestion, auth.
- **No dynamic policy code generation:** `server.py` loads `policy.mj` once, verifies its SHA-256 pin, runs static safety analysis, and invokes the static `evaluate(req)` function in-process through the reference interpreter or bytecode VM. Request values are passed as data arguments; no temp `.mj` is generated per request.

See [ARCHITECTURE.md](ARCHITECTURE.md) for flow, schema, and boundaries.

## Verify

    python mirapgl.py check blueprints/device-ota-gate/policy.mj
    python mirapgl.py test blueprints/device-ota-gate/policy.mj
    python -m unittest blueprints/device-ota-gate/tests/test_policy.py -v
    python blueprints/device-ota-gate/bench.py 50

## Run Locally

    python blueprints/device-ota-gate/server.py

- Health check: `GET http://127.0.0.1:8080/health`
- Evaluate OTA candidate: `POST http://127.0.0.1:8080/v1/devices/ota/evaluate`

Container (build context is the repository root):

    docker build -f blueprints/device-ota-gate/Dockerfile -t mirapgl-device-ota-gate .
    docker run --rm -p 8080:8080 mirapgl-device-ota-gate

## One-Command Verification

    python blueprints/verify_all.py device-ota-gate

## Benchmark Scope

`bench.py` measures in-process interpreter and bytecode-VM policy call latency (`p50`/`p95`/`p99`, throughput, `tracemalloc` peak). Native Rust numbers are reported only when `rustc`/`cargo` or a prebuilt native runtime is available; otherwise the line is marked `UNAVAILABLE`. Native numbers are subprocess end-to-end wall time, not resident-call latency.

## Unit Note

Voltage uses `uncertain(quantity(..., "V"), quantity(..., "V"))` for worst-case interval bounds. Temperature is expressed in `degC` using explicit lower/upper bounds (`temperature_c +- temperature_uncertainty_c`) rather than `uncertain`, because offset temperature units are not interval-linear. Both bounds are checked dimensionally in `degC` before approval.
