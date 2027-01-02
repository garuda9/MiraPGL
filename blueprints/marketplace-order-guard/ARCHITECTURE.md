# Architecture: `marketplace-order-guard`

## Responsibility Split

| Concern | Owner | Notes |
|---|---|---|
| Cart pricing, discount, refund, net-floor invariants | **MiraPGL** (`policy.mj`) | `require` / `ensure` contracts inside `evaluate(req)` |
| Parcel mass limit in `kg` | **MiraPGL** | `quantity(..., "kg")` dimensional checks |
| ETA uncertainty interval in `hr` | **MiraPGL** | `uncertain(base, tol)` with `.min` / `.max` bounds |
| Compute budget per evaluation | **MiraPGL** | `budget steps=250, energy=5000 J` |
| Policy integrity | **Shared runtime + host** | SHA-256 pinned in `policy.sha256`, checked at startup and `/health` |
| HTTP routing and payload limits | Host (`server.py`, `http_service.py`) | 64 KiB body cap, JSON errors |
| Strict JSON schema validation | Host (`validate_payload`) | Types, finite numbers, integrality, required/optional/unknown fields only; no domain range rules |
| DB writes, payments, auth, queues, UI | **Host stack only** | Never performed by MiraPGL; approve first, then commit |

## Request Flow

```mermaid
flowchart TD
    A["POST /v1/orders/validate"] --> B{"Body <= 64 KiB and valid JSON?"}
    B -- No --> E1["400 / 413 structured JSON error"]
    B -- Yes --> C["Host schema validation"]
    C -- "Error" --> E2["422 schema_contract error"]
    C -- "Normalized request dict" --> D["Static policy.mj evaluate(req) in-process"]
    D -- "require / ensure / budget failure" --> E3["422 mirapgl_policy structured error"]
    D -- "Approved result" --> F["200 approved + result + elapsed_ms"]
    F --> G["Host commits DB write / payment"]
```

## Policy Input Schema

The service accepts two request forms. A request uses one or the other; mixing them is `UNKNOWN_FIELD`.

**Itemized form** (recommended). Required: `items` (1 to 10 entries of `sku`, `qty`, `price_cents`, `mass_g`, `len_cm`, `wid_cm`, `hei_cm`) and `carrier_limit_kg`. Optional defaults: `promo_percent` = 0, `min_net_total_cents` = 0, `orders_last_hour` = 0, `failed_payments_last_hour` = 0, `refunds_last_hour` = 0, `account_age_days` = 365, `cancel_request` = false, `minutes_since_order` = 0, `eta_hours` = 48.0, `eta_uncertainty_hours` = 6.0. The policy computes the totals and enforces the per-item bounds, promo caps, velocity limits and the 60-minute cancellation window. Prices come from the caller, so call this service from your backend, never directly from a browser.

**Summary form** (the v1.2.0 request, unchanged). It has no itemized, promo or velocity checks.

Required fields: `subtotal_cents` (int), `discount_cents` (int), `item_count` (int), `parcel_mass_kg` (number), `carrier_limit_kg` (number).

Optional defaults: `refund_cents` = 0, `refund_cap_cents` = `subtotal_cents`, `min_net_total_cents` = 0, `eta_hours` = 48.0, `eta_uncertainty_hours` = 6.0.

Domain contracts for the summary form in `policy.mj`: `item_count > 0`, `subtotal > 0`, `0 <= discount <= subtotal`, `net_total >= min_net_total >= 0`, `0 <= refund <= refund_cap <= subtotal`, `refund <= net_total`, `0 < parcel_mass_kg <= carrier_limit_kg <= 100 kg`, and `eta_uncertainty_hours >= 0` with `0 < eta.min <= eta.max <= 240 hr`.

## Structured Error Contract

Domain contract violation (HTTP 422):

```json
{
  "approved": false,
  "error_code": "CONTRACT_VIOLATION",
  "engine_code": "PYR-ERR-...",
  "category": "CONTRACT",
  "stage": "mirapgl_policy",
  "message": "..."
}
```

Schema errors return `stage: "schema_contract"` with codes `INVALID_SCHEMA`, `UNKNOWN_FIELD`, `MISSING_FIELD`, `INVALID_TYPE`, or `NON_FINITE`. Policy engine failures return `stage: "mirapgl_policy"` with mapped codes such as `CONTRACT_VIOLATION`, `BUDGET_EXCEEDED`, `UNIT_MISMATCH`, `BOUNDS_ERROR`, `MATH_ERROR`, or `TYPE_ERROR`, plus `engine_code` (`PYR-ERR-...`), `category`, and `message`.

## Honest Boundaries

- This blueprint is the safety-critical policy layer, not a replacement for PostgreSQL, Kafka, Stripe, or Kubernetes.
- Interpreter and VM share one process; each engine call is serialized by a lock in this reference wrapper.
- Native Rust benchmark output is only emitted when the native binary exists or `rustc`/`cargo` can build it; no synthetic native numbers are produced.
- The policy evaluates pure rules. It does not persist state, reserve inventory in a database, or charge cards.
