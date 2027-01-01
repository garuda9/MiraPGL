# MiraPGL Production Policy Blueprints

Production-pattern policy microservice blueprints. Each blueprint isolates one high-stakes decision domain inside a **static, reviewed, SHA-256-pinned MiraPGL policy** (`policy.mj`) with a strict host-side API wrapper, adversarial contract tests, honest benchmarks, and a container image definition.

| Blueprint | Analytics Analog | Endpoint | MiraPGL-Owned Invariants |
|---|---|---|---|
| [`marketplace-order-guard`](marketplace-order-guard/README.md) | Amazon / Flipkart checkout guard | `POST /v1/orders/validate` | Subtotal/discount/refund/net-floor contracts, `kg` parcel limit, `hr` ETA uncertainty, compute budget |
| [`ride-dispatch-guard`](ride-dispatch-guard/README.md) | Uber / Ola dispatch guard | `POST /v1/rides/dispatch` | Pickup ETA uncertainty, surge hard cap `[1.0, 2.0]`, battery floor `>= 20 pct`, cancel-fee cap, deterministic dispatch score |
| [`inventory-allocation-guard`](inventory-allocation-guard/README.md) | Zara / Levi's allocation guard | `POST /v1/inventory/allocate` | Zero-oversell stock invariants, markdown margin floor, `hr` lead-time uncertainty, restock trigger |
| [`device-ota-gate`](device-ota-gate/README.md) | Apple / IoT OTA gate | `POST /v1/devices/ota/evaluate` | SHA-256 staging gate, battery `Wh` minimum, charger/load `W` envelope, voltage `V` and thermal `degC` bounds |

## Shared Runtime (`_shared/`)

All four services use the same runtime and HTTP wrapper:

- [`_shared/policy_runtime.py`](_shared/policy_runtime.py): verifies `policy.sha256`, runs `StaticSafetyChecker`, parses and loads `policy.mj` once, then invokes the static `evaluate(req)` entry in-process through the reference interpreter or bytecode VM behind per-engine locks. **No request values are interpolated into MiraPGL source and no temp `.mj` file is created per request.**
- [`_shared/http_service.py`](_shared/http_service.py): stdlib HTTP server with `GET /health`, 64 KiB body cap, JSON-only errors, schema-stage and policy-stage error separation.
- [`_shared/bench_support.py`](_shared/bench_support.py): in-process interpreter/VM latency with `p50`/`p95`/`p99`, throughput, `tracemalloc` peak; native Rust numbers only when `rustc`/`cargo` or a prebuilt native binary actually exists, otherwise explicitly `UNAVAILABLE`.

## Boundaries (All Blueprints)

- **MiraPGL owns:** pure policy rules, dimensional units, uncertainty intervals, `require`/`ensure` contracts, and non-catchable `budget` caps.
- **Host stack owns:** HTTP routing, strict JSON schema validation, authentication, databases, payments, queues, maps, firmware delivery, and UI.
- **No dynamic code generation from user input:** request bodies are data arguments to a static policy function.
- Host side effects (payment, stock reservation, driver assignment, OTA rollout) must occur only after a `200` approved response.

## Verification

Verify every blueprint (policy safety check, embedded `test` blocks, contract/adversarial/HTTP tests, benchmark smoke):

    python blueprints/verify_all.py

Verify one blueprint:

    python blueprints/verify_all.py device-ota-gate

Run a full local benchmark for one service:

    python blueprints/marketplace-order-guard/bench.py 50

Container builds use the repository root as build context:

    docker build -f blueprints/<name>/Dockerfile -t mirapgl-<name> .
