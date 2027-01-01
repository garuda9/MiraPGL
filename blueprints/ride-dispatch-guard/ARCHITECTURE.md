# Architecture: `ride-dispatch-guard`

## Responsibility Split

| Concern | Owner | Notes |
|---|---|---|
| Pickup ETA uncertainty interval | **MiraPGL** (`policy.mj`) | `uncertain(base min, tol min)` with `.min` / `.max` |
| Hard surge cap | **MiraPGL** | `require surge_multiplier >= 1.0` and `<= 2.0` |
| Driver battery floor | **MiraPGL** | `quantity(..., "pct")`, `require >= 20 pct` |
| Cancellation fee contract | **MiraPGL** | Non-negative and `<= fare_cents` |
| Pickup distance and dispatch score | **MiraPGL** | `quantity(..., "km")`; deterministic scoring formula |
| Compute budget | **MiraPGL** | `budget steps=300, energy=5000 J` |
| Policy integrity | **Shared runtime** | SHA-256 pin checked at startup and `/health` |
| HTTP, JSON schema validation, body cap | Host | Schema types/finite/integrality/presence only; 64 KiB cap, structured JSON errors |
| Dispatch DB, maps, driver matching, payments | **Host stack only** | Commit assignment only after `200` approved |

## Request Flow

```mermaid
flowchart TD
    A["POST /v1/rides/dispatch"] --> B{"Valid JSON <= 64 KiB?"}
    B -- No --> E1["400 / 413 structured error"]
    B -- Yes --> C["Host schema validation"]
    C -- "Error" --> E2["422 schema_contract error"]
    C -- "Normalized request dict" --> D["Static policy.mj evaluate(req) in-process"]
    D -- "require / ensure / budget failure" --> E3["422 mirapgl_policy error"]
    D -- "Approved" --> F["200 approved + dispatch_score + result"]
    F --> G["Host assigns driver in DB / notifies rider"]
```

## Required Input Schema

All fields required, numeric, finite, no unknown fields. The host checks JSON types and integrality; every range contract below is enforced only in `policy.mj`:

| Field | Type | Policy contract |
|---|---|---|
| `pickup_eta_min` | number | `eta_min >= 0 min` |
| `pickup_eta_uncertainty_min` | number | `>= 0`, `eta_max <= 30 min` |
| `surge_multiplier` | number | `[1.0, 2.0]` |
| `driver_battery_pct` | number | `[20, 100]` |
| `fare_cents` | integer | `> 0` |
| `cancellation_fee_cents` | integer | `0 <= fee <= fare_cents` |
| `pickup_distance_km` | number | `[0, 30]` |

## Error Contract

Schema errors return `stage: "schema_contract"` with codes `INVALID_SCHEMA`, `UNKNOWN_FIELD`, `MISSING_FIELD`, `INVALID_TYPE`, or `NON_FINITE`.

Policy engine failures return `stage: "mirapgl_policy"` with mapped `error_code` such as `CONTRACT_VIOLATION` (for require/ensure), `BUDGET_EXCEEDED`, `UNIT_MISMATCH`, `BOUNDS_ERROR`, `MATH_ERROR`, or `TYPE_ERROR`, plus `engine_code`, `category`, and `message`.

## Honest Boundaries

- This service owns dispatch policy checks and deterministic scoring, not route optimization, live GPS ingestion, or payment capture.
- Interpreter and VM run in one process behind per-engine locks in this reference wrapper.
- Native Rust benchmark numbers are emitted only when the native runtime/toolchain is actually present.
