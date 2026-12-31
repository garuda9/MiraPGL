# COOKBOOK.md — MiraPGL v1.0.0 Production Engineering Recipes

Practical, copy-ready recipes for aerospace, robotics, embedded control, edge AI, and autonomous safety pipelines.

---

## Recipe 1: 5D Physics & Electrical Power Grid Verification

MiraPGL tracks 5 SI dimensions `(L, T, M, K, I)` so mechanical, thermal, pressure, and electrical calculations stay dimensionally sound:

```python
fn compute_bus_telemetry(voltage: V, current: A, duration: hr) -> Wh:
    require voltage > 0 V, "bus voltage must be positive"
    require current >= 0 A, "current cannot be negative"
    let power = voltage * current
    let energy = power * duration
    ensure energy >= 0 Wh, "non-negative energy"
    return energy.to("Wh")

let bus_v = 28.0 V
let draw_a = 4.5 A
let used = compute_bus_telemetry(bus_v, draw_a, 2 hr)
print(f"Bus draw: {used:.2f} (resistance={(bus_v / draw_a).to('ohm'):.2f})")
```

---

## Recipe 2: Radiation-Hardened TMR Memory & Fault Recovery

```python
let nav_heading = tmr(142.5 deg, "imu_heading")
inject_fault(nav_heading, 2, -999.0 deg)   # simulate single-event upset in slot 2
let corrected = read(nav_heading)
require nav_heading.healed == 1, "TMR should auto-heal single-bit upset"
print(f"Corrected heading: {corrected}, healed={nav_heading.healed}")

# Catch unrecoverable double-faults safely
let fragile = tmr(100, "fragile")
inject_fault(fragile, 0, 111)
inject_fault(fragile, 1, 222)
try:
    let _v = read(fragile)
catch err:
    print(f"Fault isolated [{err.code}]: {err.message}")
```

---

## Recipe 3: Sensor Fusion with Interval Uncertainty Propagation

```python
let lidar_a = 24.5 m +- 0.4 m
let lidar_b = 25.1 m +- 0.3 m
let delta = lidar_b - lidar_a
let avg = (lidar_a + lidar_b) / 2.0

print(f"Fused range: {avg} (bounds {avg.min} .. {avg.max})")
require avg.within(24.0 m, 26.0 m), "fused range out of safety corridor"
```

---

## Recipe 4: NASA-Style Delay-Tolerant Networking (DTN)

```python
use dtn-bpv7 as dtn

link_delay("earth_dsn", 14 min)
let envelope = dtn.create_bundle("WATER_ICE_CONFIRMED", "earth_dsn", priority=10, ttl_s=1 sol)
require dtn.validate_bundle(envelope), "invalid BPv7 bundle"

send "LOW_PRIORITY_HEARTBEAT" -> "earth_dsn" priority=1, ttl=1 hr
send json_encode(envelope) -> "earth_dsn" priority=10, ttl=1 sol

advance_clock(14 min)
let first = receive "earth_dsn"
print(f"Delivered first (prio 10): {first}")
```

---

## Recipe 5: Hard Energy & Compute Budgets + Safe Recovery

```python
fn thruster_pulse(impulse: Wh):
    spend(impulse)
    print(f"Fired pulse consuming {impulse}")

budget energy=50 Wh, steps=500:
    thruster_pulse(15 Wh)
    thruster_pulse(20 Wh)
    print("Nominal burn complete")
```

Note: `try/catch` catches `ContractError`, `UnitError`, `MathError`, `BoundsError`, and `RadiationError`, but **never suppresses `BudgetError`** so resource limits cannot be bypassed.

---

## Recipe 6: Typed Structs, Pattern Matching & Data Pipelines

```python
use crypto

struct TelemetryFrame:
    rover_id: str
    pressure: kPa = 0.61 kPa
    temp: degC = -63 degC

let raw_csv = "sol,temp_c,press_kpa\n142,-61.5,0.62\n143,-58.0,0.64"
let rows = csv_parse(raw_csv)
let frame = TelemetryFrame(rover_id="ARES-7", temp=-61.5 degC, pressure=0.62 kPa)

let signed = crypto.sign_envelope(
    {"rover": frame.rover_id, "rows": len(rows) - 1, "temp": str(frame.temp)},
    "mission-key-2026"
)
require crypto.verify_envelope(signed, "mission-key-2026"), "HMAC verification failed"
print(json_encode(signed))
```

---

## Recipe 7: Hohmann Orbital Transfer (`use astro`)

```python
use astro

let r_leo = 6778 km
let r_geo = 42164 km
let dv = astro.hohmann_delta_v(r_leo, r_geo, astro.MU_EARTH)
print(f"LEO->GEO Hohmann delta-v: {dv.to('kmh'):.1f} ({dv:.1f})")
```

---

## Recipe 8: Edge AI Vector Inference (`use tensor`) & Deterministic Replay

```python
use tensor

set_seed(42)
let weights = [[0.8, -0.2, 0.4], [-0.3, 0.9, 0.1]]
let sensor_vec = [[0.92], [0.15], [0.60]]
let logits = tensor.matmul(weights, sensor_vec)
let flat = [logits[0][0], logits[1][0]]
let probs = tensor.softmax(flat)
let cls = tensor.argmax(probs)
print(f"Predicted class={cls}, probs={probs}, roll={rand():.4f}")
```

---

## Recipe 9: Built-in Unit Testing (`mirapgl test`)

```python
fn clamp_thrust(v: N) -> N:
    require v >= 0 N, "thrust cannot be negative"
    if v > 5000 N:
        return 5000 N
    return v

test "clamps over-limit thrust":
    require clamp_thrust(7200 N) == 5000 N, "expected 5000 N ceiling"

test "preserves nominal thrust":
    require clamp_thrust(1200 N) == 1200 N, "expected 1200 N"
```

Run tests from the CLI:
```powershell
python mirapgl.py test mission.mj
```

---

## Recipe 10: Sandbox -> SHA-256 Transport Gate -> Live + Zero-GC Rust Export

```powershell
# 1. Static safety + lint + auto-fix check
python mirapgl.py check mission.mj --json
python mirapgl.py lint mission.mj

# 2. Step-bounded sandbox verification
python mirapgl.py sandbox mission.mj --steps 10000

# 3. Submit to SHA-256 Transport Gate & promote to Live
python mirapgl.py transport submit mission.mj --author flight-eng --notes "v1.0 release"
python mirapgl.py transport promote
python mirapgl.py live run

# 4. Export zero-GC standalone Rust crate
python mirapgl.py build mission.mj --target rust --out build/mission_rs
```
