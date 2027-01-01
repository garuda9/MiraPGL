# Architecture: `inventory-allocation-guard`

## Responsibility Split

| Concern | Owner | Notes |
|---|---|---|
| Zero-oversell invariant | **MiraPGL** (`policy.mj`) | `require requested_units <= on_hand_units - reserved_units`; `ensure remaining_units >= 0` |
| Markdown margin floor | **MiraPGL** | `net = price * (1 - markdown_pct/100)`, `require net >= cost` |
| Warehouse lead-time uncertainty | **MiraPGL** | `uncertain(base hr, tol hr)`, worst-case bounds in `[0, 168]` |
| Restock trigger | **MiraPGL** | `remaining_units <= reorder_point_units` |
| Compute budget | **MiraPGL** | `budget steps=300, energy=5000 J` |
| Policy integrity | **Shared runtime** | SHA-256 pin checked at startup and `/health` |
| HTTP, JSON schema validation, body cap | Host | Schema types/finite/integrality/presence only; 64 KiB cap, structured JSON errors |
| Atomic DB reservation, warehouse sync | **Host stack only** | Reserve only after `200` approved |

## Request Flow

```mermaid
flowchart TD
    A["POST /v1/inventory/allocate"] --> B{"Valid JSON <= 64 KiB?"}
    B -- No --> E1["400 / 413 structured error"]
    B -- Yes --> C["Host schema validation"]
    C -- "Error" --> E2["422 schema_contract error"]
    C -- "Normalized request dict" --> D["Static policy.mj evaluate(req) in-process"]
    D -- "require / ensure / budget failure" --> E3["422 mirapgl_policy error"]
    D -- "Approved" --> F["200 approved + allocation + restock decision"]
    F --> G["Host performs atomic DB stock reservation"]
```

## Required Input Schema

All fields required, numeric, finite, no unknown fields. The host checks JSON types and integrality; every range contract below is enforced only in `policy.mj`:

| Field | Type | Policy contract |
|---|---|---|
| `requested_units` | integer | `> 0`, `<= available_units` |
| `on_hand_units` | integer | `>= 0` |
| `reserved_units` | integer | `0 <= reserved <= on_hand` |
| `reorder_point_units` | integer | `>= 0` |
| `unit_price_cents` | integer | `> 0` |
| `unit_cost_cents` | integer | `> 0` |
| `markdown_pct` | number | `[0, 90]`, net price `>= unit_cost_cents` |
| `warehouse_lead_time_hr` | number | base lead time in hours |
| `lead_time_uncertainty_hr` | number | `>= 0`, lead interval in `[0, 168] hr` |

## Error Contract

Schema errors return `stage: "schema_contract"` with codes `INVALID_SCHEMA`, `UNKNOWN_FIELD`, `MISSING_FIELD`, `INVALID_TYPE`, or `NON_FINITE`.

Policy engine failures return `stage: "mirapgl_policy"` with mapped `error_code` such as `CONTRACT_VIOLATION` (for require/ensure), `BUDGET_EXCEEDED`, `UNIT_MISMATCH`, `BOUNDS_ERROR`, `MATH_ERROR`, or `TYPE_ERROR`, plus `engine_code`, `category`, and `message`.

## Honest Boundaries

- The policy is a pre-commit guard, not a database transaction. The host must serialize reservations atomically in the storage layer.
- Interpreter and VM share one process behind per-engine locks in this reference wrapper.
- Native Rust benchmark numbers are emitted only when the native runtime/toolchain is actually present.
