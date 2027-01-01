# Blueprint: `marketplace-order-guard`

Production-pattern policy microservice isolating high-stakes e-commerce checkout invariants (pricing floor, discount cap, `kg` parcel mass limit, `hr` ETA uncertainty intervals, and bounded compute budget) inside a SHA-256-verified MiraPGL policy.

## Architecture Boundaries

- **What MiraPGL owns:** static policy rules (`policy.mj`), dimensional unit checks (`kg`, `hr`), worst-case `+-` interval bounds, `require` / `ensure` contracts, and non-catchable `budget` caps.
- **What the host stack owns:** HTTP routing, authentication, PostgreSQL/Redis persistence, payment gateways (Stripe/Razorpay), queues, and frontend UI.

## Verify

    python mirapgl.py check blueprints/marketplace-order-guard/policy.mj
    python -m unittest blueprints/marketplace-order-guard/tests/test_policy.py -v
    python blueprints/marketplace-order-guard/bench.py 10

## Run Locally

    python blueprints/marketplace-order-guard/server.py

- Health check: `GET http://127.0.0.1:8080/health`
- Validate order: `POST http://127.0.0.1:8080/v1/orders/validate`

## Known Scope Note

This Python reference service spawns `mirapgl.py` as a subprocess per request to keep isolation simple and honest. For high-RPS production traffic, compile `policy.mj` into a resident Rust binary via `mirapgl-rs` / C-ABI FFI rather than spawning Python per request.