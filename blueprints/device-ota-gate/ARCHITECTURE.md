# Architecture: `device-ota-gate`

## Responsibility Split

| Concern | Owner | Notes |
|---|---|---|
| Manifest/staged SHA-256 equality | **MiraPGL** (`policy.mj`) | `sha256_hash(firmware_manifest)` compared with `lower(staged_sha256)` |
| Battery-energy minimum | **MiraPGL** | `quantity(..., "Wh")`, `require >= 20 Wh` |
| Charger/load power envelope | **MiraPGL** | `quantity(..., "W")`, `0 < ota_load_w <= charger_power_w <= 15 W` |
| Sensor voltage uncertainty interval | **MiraPGL** | `uncertain(base V, tol V)`, worst-case `[3.0, 4.35] V` |
| Thermal envelope | **MiraPGL** | `degC` lower/upper bounds within `[-10, 45] degC` |
| Compute budget | **MiraPGL** | `budget steps=350, energy=5000 J` |
| Policy integrity | **Shared runtime** | SHA-256 pin checked at startup and `/health` |
| HTTP, JSON schema validation, body cap | Host | Schema types/finite/presence only; 64 KiB cap, structured JSON errors |
| Firmware storage/CDN, rollout, telemetry | **Host stack only** | Stage/serve/apply only after `200` approved |

## Request Flow

```mermaid
flowchart TD
    A["POST /v1/devices/ota/evaluate"] --> B{"Valid JSON <= 64 KiB?"}
    B -- No --> E1["400 / 413 structured error"]
    B -- Yes --> C["Host schema validation"]
    C -- "Error" --> E2["422 schema_contract error"]
    C -- "Normalized request dict" --> D["Static policy.mj evaluate(req) in-process"]
    D -- "require / ensure / budget failure" --> E3["422 mirapgl_policy error"]
    D -- "Approved" --> F["200 approved + staged hash + margins"]
    F --> G["Host records gate approval / schedules rollout"]
```

## Required Input Schema

All fields required; no unknown fields. The host checks JSON types and finiteness; every length, hash, and envelope contract below is enforced only in `policy.mj`:

| Field | Type | Policy contract |
|---|---|---|
| `firmware_manifest` | string | length `[1, 512]` |
| `staged_sha256` | string | 64 hex chars; must equal `sha256_hash(firmware_manifest)` |
| `battery_energy_wh` | number | `>= 20 Wh` |
| `charger_power_w` | number | `(0, 15] W` |
| `ota_load_w` | number | `(0, charger_power_w] W` |
| `voltage_v` | number | base voltage; interval within `[3.0, 4.35] V` |
| `voltage_uncertainty_v` | number | `>= 0` |
| `temperature_c` | number | base temperature; interval within `[-10, 45] degC` |
| `temperature_uncertainty_c` | number | `>= 0` |

## Error Contract

Schema errors return `stage: "schema_contract"` with codes `INVALID_SCHEMA`, `UNKNOWN_FIELD`, `MISSING_FIELD`, `INVALID_TYPE`, or `NON_FINITE`.

Manifest/hash, length, and envelope failures are enforced inside the policy engine and return `422` with `stage: "mirapgl_policy"`, mapped `error_code` such as `CONTRACT_VIOLATION` (for require/ensure), `BUDGET_EXCEEDED`, `UNIT_MISMATCH`, or `TYPE_ERROR`, plus `engine_code`, `category`, and `message`.

## Honest Boundaries

- This policy is an OTA pre-authorization gate, not a firmware signer or device transport. It verifies a staged digest and operating envelope; code signing and device attestation stay in the host/PKI stack.
- Temperature intervals are computed as explicit `degC` lower/upper bounds because offset temperature units are not linear under `uncertain`.
- Interpreter and VM share one process behind per-engine locks in this reference wrapper.
- Native Rust benchmark numbers are emitted only when the native runtime/toolchain is actually present.
